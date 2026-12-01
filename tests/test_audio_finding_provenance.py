"""Recording and reusing the timing basis of generated audio findings."""

from types import SimpleNamespace

import pytest

from scanner import repository
from scanner.db import ScanRow
from scanner.modeling.model_version_reuse import VersionReuseCue, VersionReusePreview
from scanner.models import FindingCreate
from scanner.persistence.repository import media_identity_store, version_reuse
from scanner.runtime.media_fingerprints import sampled_media_fingerprint
from scanner.runtime.worker_stage import commit_worker_stage_results
from tests.queue_support import _enqueue_scan, _queue_factory
from tests.review_repository_support import review_db


@pytest.mark.parametrize(("padding", "unpadded"), [(0.0, True), (0.45, None)])
def test_worker_publishes_audio_timing_basis_with_its_findings(padding, unpadded):
    factory = _queue_factory()
    with factory() as db:
        scan, _ = _enqueue_scan(db, "audio-basis")
        effective = {"audio_padding_seconds": padding, "duration_seconds": 30.0}
        repository.record_scan_stage(db, scan.id, "audio_scan", "worker", "started", effective)
        finding = FindingCreate(
            video_id=scan.id,
            category="language",
            subcategory="swearing",
            source="audio",
            start_seconds=1.5 - padding,
            end_seconds=2.0 + padding,
        )
        commit_worker_stage_results(
            db, scan.id, "worker", "audio_scan", [finding], effective=effective,
        )
        scan_id = scan.id
    with factory() as db:
        assert db.get(ScanRow, scan_id).audio_findings_unpadded is unpadded
        assert repository.scan_checkpoint_stages(db, scan_id, require_provenance=True) == {
            "audio_scan",
        }
        [stored] = repository.get_scan_findings(db, scan_id).findings
        assert (stored.start_seconds, stored.end_seconds) == (
            finding.start_seconds, finding.end_seconds,
        )


@pytest.mark.parametrize("unpadded", [None, True])
def test_verified_reuse_preserves_raw_audio_basis_at_the_target_time(tmp_path, unpadded):
    target_path = tmp_path / "replacement.mkv"
    target_path.write_bytes(b"replacement cut")
    fingerprint = sampled_media_fingerprint(target_path)
    with review_db() as db:
        source = db.get(ScanRow, "scan")
        findings = version_reuse.source_findings(db, source.id)
        legacy_signature = version_reuse.source_signature(source, findings)
        source.audio_findings_unpadded = unpadded
        if unpadded:
            assert version_reuse.source_signature(source, findings) != legacy_signature
        version_id = media_identity_store.observe_sampled_version(
            db, media=source.media_item, media_source_id=None,
            source_path=str(target_path), fingerprint=fingerprint,
        )
        preview = VersionReusePreview(
            source_scan_id=source.id, version_id=version_id, token="a" * 64,
            verified_channels=["audio"], exact=False, issues=[], anchors=[],
            cues=[VersionReuseCue(
                source_finding_id=findings[0].id, channel="audio",
                source_start=1, source_end=2, target_start=5, target_end=6,
            )],
        )
        derived, reused = version_reuse.stage_verified_reuse(
            db, media=source.media_item,
            target=SimpleNamespace(
                media=SimpleNamespace(resolved_path=str(target_path)),
                source=SimpleNamespace(media_source_id=None),
            ),
            version_id=version_id, source_version_id=version_id, source=source,
            findings=findings, preview=preview, request=SimpleNamespace(method="manual"),
            audio_selection=None, duration=100.0, fingerprint=fingerprint,
        )
        assert not reused
        assert derived.audio_findings_unpadded is unpadded
        [stored] = version_reuse.source_findings(db, derived.id)
        assert (stored.start_seconds, stored.end_seconds) == (5, 6)
