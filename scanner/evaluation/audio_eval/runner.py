"""Score every film's transcript with one model and record its flags, speed and memory.

`run` keeps one model per process so peak memory belongs to that model; `run_all` starts a
fresh `run` process per model. Results go to `models/<id>.json` after each film, and a
rerun skips films already scored with the same unit settings and transcript.
"""

from __future__ import annotations

import hashlib
import json
import logging
import subprocess
import sys
import time
from collections.abc import Iterable
from typing import Any

from scanner.evaluation.folder_eval.backends import configure_model_downloads
from scanner.evaluation.folder_eval.run_lock import model_lock
from scanner.pipeline.audio_units import MAX_WORDS, transcript_units

from .backends import create_backend, result_id
from .paths import AudioLayout, MissingInput, read_json, write_json
from .resources import RunTracker

log = logging.getLogger(__name__)


def _unit_config(max_words: int, merge_s: float) -> dict[str, Any]:
    return {"max_words": max_words, "merge_s": merge_s}


def clip_segments(segments: list[dict[str, Any]], until_s: float | None) -> list[dict[str, Any]]:
    """Segments that start before `until_s` (all of them when it is None)."""
    if until_s is None:
        return segments
    return [segment for segment in segments if float(segment["start_seconds"]) < until_s]


def transcript_digest(segments: list[dict[str, Any]]) -> str:
    """Digest of a transcript's segments, so a re-transcribed film is scored again."""
    data = json.dumps(segments, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _existing(layout: AudioLayout, model_id: str, config: dict[str, Any]) -> dict[str, Any]:
    path = layout.model_result(model_id)
    if not path.is_file():
        return {}
    previous = read_json(path)
    if previous.get("unit_config") != config:
        log.info("%s: unit settings changed; rescoring every film", model_id)
        return {}
    return previous.get("films") or {}


def run_model(
    layout: AudioLayout,
    model: str,
    *,
    allow_downloads: bool = False,
    only: set[str] | None = None,
    max_words: int = MAX_WORDS,
    merge_s: float = 0.0,
    restart: bool = False,
    max_minutes: float | None = None,
) -> dict[str, Any]:
    """Score each film with `model` and write `models/<id>.json`.

    `max_minutes` scores only each film's opening minutes; scoring then counts only the
    tags and flags inside that range.
    """
    until_s = None if max_minutes is None else round(max_minutes * 60, 3)
    configure_model_downloads(allow_downloads)
    films = [film for film in layout.load_films()["films"] if not only or film["imdb_id"] in only]
    backend = create_backend(model, allow_downloads=allow_downloads)
    config = _unit_config(max_words, merge_s)
    layout.models.mkdir(parents=True, exist_ok=True)
    with model_lock(layout, backend.model_id):
        done = {} if restart else _existing(layout, backend.model_id, config)
        backend.prepare()
        tracker = RunTracker()
        started = time.perf_counter()
        backend.load()
        tracker.load_s = time.perf_counter() - started
        results = dict(done)
        for film in films:
            transcript_path = layout.transcript(film["imdb_id"])
            if not transcript_path.is_file():
                raise MissingInput(f"Run `transcribe` first: {transcript_path} is missing")
            transcript = read_json(transcript_path)
            previous = done.get(film["imdb_id"])
            digest = transcript_digest(transcript["segments"])
            if (
                previous
                and previous.get("transcriber_revision") == transcript.get("transcriber_revision")
                and previous.get("transcript_digest") == digest
                and previous.get("until_s") == until_s
            ):
                continue
            segments = clip_segments(transcript["segments"], until_s)
            units = transcript_units(segments, max_words=max_words, merge_s=merge_s)
            started = time.perf_counter()
            flags = backend.classify(film, units, segments)
            elapsed = time.perf_counter() - started
            results[film["imdb_id"]] = {
                "transcriber_revision": transcript.get("transcriber_revision"),
                "transcript_digest": digest,
                "inference_s": round(elapsed, 3),
                "audio_s": min(film.get("duration_s") or until_s or 0, until_s or float("inf")),
                "until_s": until_s,
                "units": len(units),
                "flags": flags,
            }
            log.info("%s: %s scored in %.1fs (%d flags)", backend.model_id, film["title"],
                     elapsed, sum(1 for flag in flags if flag["score"] >= backend.threshold))
            _write(layout, backend, config, results, tracker)
        return _write(layout, backend, config, results, tracker)


def _write(layout, backend, config, results, tracker) -> dict[str, Any]:
    payload = {
        **backend.meta(),
        "unit_config": config,
        "run": {**tracker.stats(), "accelerator_peak_mb": backend.accelerator_peak_mb()},
        "films": results,
    }
    write_json(layout.model_result(backend.model_id), payload)
    return payload


def run_all(
    layout: AudioLayout, models: Iterable[str], *, extra_args: list[str]
) -> dict[str, int]:
    """Run each model in its own process, one after another, so timings do not overlap."""
    outcomes: dict[str, int] = {}
    for model in models:
        command = [sys.executable, "-m", "scanner.evaluation.audio_eval",
                   "--data-root", str(layout.data_root), "run", "--model", model, *extra_args]
        log.info("Running %s", model)
        outcomes[result_id(model)] = subprocess.run(command, check=False).returncode
    return outcomes
