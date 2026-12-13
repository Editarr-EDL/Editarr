"""Scene-aware visual passes for the scan orchestrator."""

import shutil
from collections.abc import Callable
from pathlib import Path

from scanner.models import FindingCreate
from scanner.pipeline.processes import ScanCancelledError
from scanner.pipeline.scenes import Scene
from scanner.settings.capabilities import DEFAULT_QWEN_MODEL

from . import pending_scenes
from .detector_memory import defer_descriptions, release_detector
from .visual_checkpoints import save_scene_checkpoint, scene_checkpoint_path

# Share of visual progress for detection when descriptions run after every scene.
_DEFERRED_DETECTION_SHARE = 0.9


def _discard_frames(directory: Path, keep: set[Path] | None = None) -> None:
    """Delete a scene's extracted frames once no later step will read them.

    Every source frame of a feature film can need several gigabytes, so frames
    are released scene by scene instead of when the attempt's workspace closes.
    ``keep`` names frames a deferred description still needs.
    """
    if not keep:
        shutil.rmtree(directory, ignore_errors=True)
        return
    for frame in directory.glob("*.jpg"):
        if frame not in keep:
            frame.unlink(missing_ok=True)


def _scan_visual_by_scene(
    video_path: str,
    video_id: str,
    work_dir: Path,
    coarse_scan_enabled: bool,
    coarse_scan_interval_seconds: float | None,
    qwen_model: str = DEFAULT_QWEN_MODEL,
    qwen_summaries_per_segment: int = 4,
    qwen_segment_join_gap_seconds: float = 3.0,
    video_duration_seconds: float | None = None,
    cached_scenes: list[Scene] | None = None,
    scene_cache_callback: Callable[[list[Scene]], None] | None = None,
    progress_callback: Callable[[float, str], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    video_model: str | None = None,
    provenance_callback: Callable[[str], None] | None = None,
    checkpoint_dir: Path | None = None,
) -> list[FindingCreate]:
    """Scan each scene, caching its findings and reporting progress to the caller."""

    from scanner.pipeline import runner as root

    if coarse_scan_enabled and (
        coarse_scan_interval_seconds is None or coarse_scan_interval_seconds <= 0
    ):
        raise ValueError("Coarse scan interval must be greater than zero")
    if qwen_summaries_per_segment < 1:
        raise ValueError("Representative frames per flagged segment must be at least one")
    if qwen_segment_join_gap_seconds < 0:
        raise ValueError("Qwen segment join gap cannot be negative")
    # A resident detector that differs from the description model is released after
    # detecting every scene, so both are never loaded together (no per-scene reloads).
    # Detection then reports the first share of all visual progress.
    deferred = defer_descriptions(video_model, qwen_model)
    report = progress_callback
    if deferred and report:
        progress_callback = lambda fraction, message: report(  # noqa: E731
            _DEFERRED_DETECTION_SHARE * fraction, message
        )
    scene_detection_weight = 0.15
    if cached_scenes is not None:
        scenes = cached_scenes
        if progress_callback:
            progress_callback(0.0, "Detecting scene boundaries")
            progress_callback(scene_detection_weight, "Loaded cached scene boundaries")
    else:
        if progress_callback:
            progress_callback(0.0, "Detecting scene boundaries")
        scenes = root.detect_scenes(
            video_path,
            duration_seconds=video_duration_seconds,
            progress_callback=(
                (
                    lambda fraction, message: progress_callback(
                        scene_detection_weight * fraction,
                        message,
                    )
                )
                if progress_callback
                else None
            ),
            should_cancel=should_cancel,
        )
        if scene_cache_callback:
            scene_cache_callback(scenes)
    findings: list[FindingCreate] = []
    skipped = 0
    result_dir = work_dir / "visual-results"
    result_dir.mkdir(parents=True, exist_ok=True)

    if not scenes:
        return findings

    # Deferred scenes are spooled to disk; only this small ordered index stays in memory.
    pending: list[tuple[int, Scene, pending_scenes.PendingScene | None]] = []
    by_scene: dict[int, list[FindingCreate]] = {}

    def result_path_for(scene: Scene) -> Path:
        if checkpoint_dir is not None:
            return scene_checkpoint_path(checkpoint_dir, scene, phase="complete")
        return result_dir / f"scene_{scene.index:04d}.json"

    def save_result(path: Path, findings: list[FindingCreate]) -> None:
        if checkpoint_dir is not None:
            save_scene_checkpoint(path, findings)
        else:
            root.atomic_write_json(path, [finding.model_dump(mode="json") for finding in findings])

    def describe(scene_index: int, frames, detected, summary_progress):
        return root.summarize_flagged_segments(
            detected,
            frames,
            qwen_model=qwen_model,
            summaries_per_segment=qwen_summaries_per_segment,
            join_gap_seconds=qwen_segment_join_gap_seconds,
            replay_dir=root.settings.qwen_replays_dir / video_id / f"scene_{scene_index:04d}",
            should_cancel=should_cancel,
            provenance_callback=(
                (lambda state: provenance_callback(f"scene_{scene_index:04d}:{state}"))
                if provenance_callback else None
            ),
            progress_callback=summary_progress,
        )

    source_frame_interval = root.get_video_frame_interval(video_path, video_duration_seconds)
    total_scenes = len(scenes)
    for idx, scene in enumerate(scenes, start=1):
        if should_cancel and should_cancel():
            raise ScanCancelledError("Scan cancelled")
        scene_start = scene_detection_weight + (
            ((idx - 1) / total_scenes) * (1.0 - scene_detection_weight)
        )
        scene_weight = (1.0 - scene_detection_weight) / total_scenes
        if progress_callback:
            progress_callback(scene_start, f"Visual scan: scene {idx}/{total_scenes}")

        result_path = result_path_for(scene)
        cached_findings = root._load_cached_visual_findings(result_path)
        if cached_findings is not None:
            if provenance_callback:
                reuse = "checkpoint_reused" if checkpoint_dir is not None else "reused"
                provenance_callback(f"scene_{scene.index:04d}:{reuse}")
            by_scene[idx] = cached_findings
            if progress_callback:
                progress_callback(
                    scene_start + scene_weight,
                    f"Visual scan: scene {idx}/{total_scenes} restored from cache",
                )
            continue

        if deferred and checkpoint_dir is not None:
            detection_path = scene_checkpoint_path(checkpoint_dir, scene, phase="detected")
            if root._load_cached_visual_findings(detection_path) is not None:
                pending.append((idx, scene, None))
                if progress_callback:
                    progress_callback(
                        scene_start + scene_weight,
                        f"Visual detection: scene {idx}/{total_scenes} restored from checkpoint",
                    )
                continue

        fine_extract_start = 0.0
        fine_extract_weight = 0.5
        fine_scan_start = 0.5
        fine_scan_weight = 0.4
        fine_summary_start = 0.9
        fine_summary_weight = 0.1
        if coarse_scan_enabled:
            coarse_dir = work_dir / "coarse" / f"scene_{scene.index:04d}"
            coarse_frames = root.sample_scene_frames(
                video_path,
                scene,
                coarse_dir,
                interval_seconds=coarse_scan_interval_seconds,
                should_cancel=should_cancel,
                progress_callback=(
                    (
                        lambda fraction, message: progress_callback(
                            scene_start + (scene_weight * 0.35 * fraction),
                            f"Coarse sample: scene {idx}/{total_scenes} — {message}",
                        )
                    )
                    if progress_callback
                    else None
                ),
            )
            flagged = False
            for coarse_idx, (frame_path, timestamp) in enumerate(coarse_frames, start=1):
                if should_cancel and should_cancel():
                    raise ScanCancelledError("Scan cancelled")
                if root.scan_frame(frame_path, timestamp, video_model=video_model):
                    flagged = True
                    break
                if progress_callback:
                    progress_callback(
                        scene_start
                        + (scene_weight * (0.35 + (0.15 * coarse_idx / len(coarse_frames)))),
                        (
                            f"Coarse scan: scene {idx}/{total_scenes}, "
                            f"frame {coarse_idx}/{len(coarse_frames)}"
                        ),
                    )
            _discard_frames(coarse_dir)
            if not coarse_frames:
                root.logger.info("Scene %d has no coarse sample; fine-scanning it", scene.index)
                flagged = True
            if not flagged:
                skipped += 1
                save_result(result_path, [])
                if progress_callback:
                    progress_callback(
                        scene_start + scene_weight,
                        f"Visual scan: scene {idx}/{total_scenes} complete",
                    )
                continue
            fine_extract_start = 0.50
            fine_extract_weight = 0.25
            fine_scan_start = 0.75
            fine_scan_weight = 0.20
            fine_summary_start = 0.95
            fine_summary_weight = 0.05

        root.logger.info(
            "Scene %d (%.1f–%.1fs): fine-scanning every source frame",
            scene.index,
            scene.start_seconds,
            scene.end_seconds,
        )
        fine_dir = work_dir / "fine" / f"scene_{scene.index:04d}"
        fine_frames = root.sample_scene_frames(
            video_path,
            scene,
            fine_dir,
            interval_seconds=None,
            timestamp_interval_seconds=source_frame_interval,
            should_cancel=should_cancel,
            progress_callback=(
                (
                    lambda fraction, message: progress_callback(
                        scene_start
                        + (scene_weight * (fine_extract_start + (fine_extract_weight * fraction))),
                        f"Fine sample: scene {idx}/{total_scenes} — {message}",
                    )
                )
                if progress_callback
                else None
            ),
        )
        scene_findings = root.scan_frames(
            fine_frames,
            video_id,
            video_model=video_model,
            frame_interval_seconds=source_frame_interval,
            video_duration_seconds=video_duration_seconds,
            progress_callback=(
                (lambda done, total: progress_callback(
                    scene_start
                    + (
                        scene_weight
                        * (fine_scan_start + (fine_scan_weight * done / max(total, 1)))
                    ),
                    f"Visual scan: scene {idx}/{total_scenes}, frame {done}/{total}",
                ))
                if progress_callback and fine_frames
                else None
            ),
            should_cancel=should_cancel,
        )
        if deferred:
            if checkpoint_dir is not None:
                save_scene_checkpoint(
                    scene_checkpoint_path(checkpoint_dir, scene, phase="detected"), scene_findings
                )
            entry = pending_scenes.spool_scene(
                result_dir, idx, scene.index, fine_frames, scene_findings
            )
            pending.append((idx, scene, entry))
            flagged_stamps = {finding.start_seconds for finding in scene_findings}
            _discard_frames(
                fine_dir, {frame for frame, stamp in fine_frames if stamp in flagged_stamps}
            )
            del fine_frames, scene_findings
            if progress_callback:
                progress_callback(
                    scene_start + scene_weight,
                    f"Visual scan: scene {idx}/{total_scenes} detected",
                )
            continue
        scene_findings = describe(
            scene.index,
            fine_frames,
            scene_findings,
            (
                (lambda done, total: progress_callback(
                    scene_start
                    + (scene_weight * (
                        fine_summary_start + (fine_summary_weight * done / max(total, 1))
                    )),
                    f"Visual summary: scene {idx}/{total_scenes}, segment {done}/{total}",
                ))
                if progress_callback
                else None
            ),
        )
        save_result(result_path, scene_findings)
        _discard_frames(fine_dir)
        by_scene[idx] = scene_findings

        if should_cancel and should_cancel():
            raise ScanCancelledError("Scan cancelled")

        if progress_callback:
            progress_callback(
                scene_start + scene_weight,
                f"Visual scan: scene {idx}/{total_scenes} complete",
            )

    if pending:
        release_detector(video_model)
    try:
        for done, (idx, scene, entry) in enumerate(pending, start=1):
            if should_cancel and should_cancel():
                raise ScanCancelledError("Scan cancelled")
            base = _DEFERRED_DETECTION_SHARE + (
                (1 - _DEFERRED_DETECTION_SHARE) * (done - 1) / len(pending)
            )
            step = (1 - _DEFERRED_DETECTION_SHARE) / len(pending)
            if entry is None:
                assert checkpoint_dir is not None
                detected = root._load_cached_visual_findings(
                    scene_checkpoint_path(checkpoint_dir, scene, phase="detected")
                )
                if detected is None:
                    raise RuntimeError("Saved scene detection is no longer readable")
                frames = root.sample_scene_frames(
                    video_path, scene, work_dir / "fine" / f"scene_{scene.index:04d}",
                    interval_seconds=None, timestamp_interval_seconds=source_frame_interval,
                    should_cancel=should_cancel,
                ) if detected else []
            else:
                frames, detected = pending_scenes.load_scene(entry)
            described = describe(
                scene.index,
                frames,
                detected,
                (
                    (lambda finished, total, base=base, idx=idx: report(
                        base + step * finished / max(total, 1),
                        f"Visual summary: scene {idx}/{total_scenes}, segment {finished}/{total}",
                    ))
                    if report
                    else None
                ),
            )
            save_result(result_path_for(scene), described)
            _discard_frames(work_dir / "fine" / f"scene_{scene.index:04d}")
            if entry is not None:
                entry.path.unlink()
            by_scene[idx] = described
            if report:
                report(base + step, f"Visual summary: scene {idx}/{total_scenes} complete")
    finally:
        if pending:
            pending_scenes.discard_all(result_dir)
    for idx in sorted(by_scene):
        findings.extend(by_scene[idx])

    root.logger.info(
        "Scene-based visual scan: %d/%d scenes skipped by coarse scanning, %d findings",
        skipped,
        len(scenes),
        len(findings),
    )
    return findings

