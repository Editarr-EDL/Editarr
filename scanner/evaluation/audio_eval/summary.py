"""Build `summary.json` for the viewer from `films.json`, transcripts and model results."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from .paths import AudioLayout, read_json, write_json
from .scoring import (
    DEFAULT_GRID_S,
    DEFAULT_TOLERANCE_S,
    SWEEP,
    clip_film,
    clip_flags,
    covered_seconds,
    event_window,
    on_target_flags,
    score_film,
    sweep,
)

log = logging.getLogger(__name__)
SNIPPET_PAD_S = 6.0
UNMATCHED_LIMIT = 250


def _transcript_lines(segments: list[dict[str, Any]], start: float, end: float) -> list[dict]:
    return [
        {"start": round(segment["start_seconds"], 2), "end": round(segment["end_seconds"], 2),
         "text": str(segment.get("text", "")).strip()}
        for segment in segments
        if segment["start_seconds"] <= end and segment["end_seconds"] >= start
    ]


def _speed(result: dict[str, Any]) -> dict[str, Any]:
    films = result.get("films", {}).values()
    inference = sum(film["inference_s"] for film in films)
    audio = sum(film.get("audio_s") or 0 for film in films)
    units = sum(film["units"] for film in films)
    run = result.get("run", {})
    return {
        "films": len(result.get("films", {})),
        "load_s": run.get("load_s"),
        "inference_s": round(inference, 2),
        "audio_s": round(audio, 1),
        "units": units,
        "ms_per_unit": round(inference * 1000 / units, 3) if units else None,
        "x_realtime": round(audio / inference, 1) if inference else None,
        "s_per_audio_hour": round(inference * 3600 / audio, 2) if audio else None,
    }


def _resources(result: dict[str, Any]) -> dict[str, Any]:
    run = result.get("run", {})
    keys = ("peak_rss_mb", "baseline_rss_mb", "peak_footprint_mb", "baseline_footprint_mb",
            "accelerator_peak_mb", "avg_cpu_cores", "cpu_user_s", "cpu_system_s", "wall_s",
            "cpu_count", "machine")
    resources = {key: run.get(key) for key in keys}
    if run.get("peak_footprint_mb") is not None and run.get("baseline_footprint_mb") is not None:
        resources["model_footprint_mb"] = round(
            run["peak_footprint_mb"] - run["baseline_footprint_mb"], 1)
    return resources


def _clipped(flags_by_film: dict[str, list[dict[str, Any]]],
             limits: dict[str, float | None]) -> dict[str, list[dict[str, Any]]]:
    return {key: clip_flags(flags, limits.get(key)) for key, flags in flags_by_film.items()
            if key in limits}


def _accuracy(
    films: list[dict[str, Any]], flags_by_film: dict[str, list[dict[str, Any]]],
    thresholds: tuple[float, ...], threshold: float, tags: list[str], tolerance: float,
    grid: float,
) -> dict[str, Any]:
    """Threshold sweep plus default and best-F1 points over one set of films."""
    points = sweep(films, flags_by_film, thresholds, tags, tolerance=tolerance, grid=grid)
    default = min(points, key=lambda point: abs(point["threshold"] - threshold))
    hours = sum(film.get("duration_s") or 0 for film in films) / 3600
    return {
        "films": [film["imdb_id"] for film in films],
        "sweep": points,
        "default": default,
        "best": max(points, key=lambda point: (point["f1"], point["recall"] or 0)),
        "audio_hours": round(hours, 3),
        "flags_per_hour": round(default["flags"] / hours, 1) if hours else None,
        "base_rate": _base_rate(films, tolerance, grid),
    }


def _base_rate(films: list[dict[str, Any]], tolerance: float, grid: float) -> float | None:
    """Share of runtime inside target windows: the precision of randomly placed flags."""
    duration = sum(film.get("duration_s") or 0 for film in films)
    covered = sum(covered_seconds(film["events"], tolerance, grid, film.get("duration_s"))
                  for film in films)
    return round(covered / duration, 4) if duration else None


def summarize(
    layout: AudioLayout, *, tolerance: float = DEFAULT_TOLERANCE_S, grid: float = DEFAULT_GRID_S,
) -> dict[str, Any]:
    films_payload = layout.load_films()
    films, tags = films_payload["films"], films_payload["tags"]
    transcripts = {
        film["imdb_id"]: read_json(layout.transcript(film["imdb_id"]))
        for film in films if layout.transcript(film["imdb_id"]).is_file()
    }
    results = {model_id: read_json(layout.model_result(model_id))
               for model_id in layout.model_ids()}
    scored_ids = [set(result["films"]) for result in results.values() if result["films"]]
    common_ids = set.intersection(*scored_ids) if scored_ids else set()
    # Within the common films, compare every model over the shortest range any scored.
    common_until = {
        imdb_id: min((result["films"][imdb_id].get("until_s") or float("inf")
                      for result in results.values() if result["films"]), default=float("inf"))
        for imdb_id in common_ids
    }
    models, matrix = [], {}
    for model_id, result in results.items():
        limits = {key: value.get("until_s") for key, value in result["films"].items()}
        flags_by_film = {key: on_target_flags(value["flags"], tags)
                         for key, value in result["films"].items()}
        scored_films = [clip_film(film, limits[film["imdb_id"]], tolerance, grid)
                        for film in films if film["imdb_id"] in flags_by_film]
        threshold = result.get("threshold", 0.5)
        thresholds = SWEEP if result.get("kind") == "scores" else (threshold,)
        overall = _accuracy(scored_films, _clipped(flags_by_film, limits), thresholds,
                            threshold, tags, tolerance, grid)
        common_limits = {key: None if value == float("inf") else value
                         for key, value in common_until.items()}
        common = _accuracy(
            [clip_film(film, common_limits[film["imdb_id"]], tolerance, grid)
             for film in films if film["imdb_id"] in common_ids],
            _clipped(flags_by_film, common_limits), thresholds, threshold, tags, tolerance, grid)
        flags_by_film = _clipped(flags_by_film, limits)
        unmatched = []
        for film in scored_films:
            scored = score_film(film, flags_by_film[film["imdb_id"]], threshold=threshold,
                                tolerance=tolerance, grid=grid)
            matrix.setdefault(model_id, {}).update(
                {event["id"]: event for event in scored["events"]})
            unmatched.extend({**flag, "imdb_id": film["imdb_id"]} for flag in scored["unmatched"])
        unmatched.sort(key=lambda flag: (-flag["score"], flag["imdb_id"], flag["start"]))
        models.append({
            "id": model_id,
            "display_name": result.get("display_name", model_id),
            "family": result.get("family"),
            "kind": result.get("kind"),
            "source": result.get("source"),
            "device": result.get("device"),
            "threshold": threshold,
            "complete": len(scored_films) == len(films),
            **overall,
            "common": common,
            "unmatched_near_other_tag": sum(flag["near_other_tag"] for flag in unmatched),
            "unmatched": [
                {key: flag.get(key) for key in
                 ("imdb_id", "start", "end", "score", "text", "label", "near_other_tag")}
                for flag in unmatched[:UNMATCHED_LIMIT]
            ],
            "speed": _speed(result),
            "resources": _resources(result),
            "statuses": result.get("statuses"),
        })
    film_rows = []
    for film in films:
        transcript = transcripts.get(film["imdb_id"])
        segments = transcript["segments"] if transcript else []
        events = []
        for event in film["events"]:
            window = event_window(event, tolerance, grid)
            events.append({
                **event,
                "window": [window.start, window.end],
                "transcript": _transcript_lines(
                    segments, window.start - SNIPPET_PAD_S, window.end + SNIPPET_PAD_S),
                "models": {model_id: rows.get(event["id"]) for model_id, rows in matrix.items()},
            })
        film_rows.append({
            key: film.get(key) for key in
            ("imdb_id", "title", "year", "duration_s", "ground_truth_duration_s", "offset_s")
        } | {
            "events": events,
            "transcriber": transcript and transcript.get("transcriber_revision"),
            "transcribe_s": transcript and transcript.get("transcribe_s"),
            "audio_track": transcript and transcript.get("audio_track"),
            "preview": transcript and transcript.get("preview"),
            # The preview starts at the selected track's first sample, not at film time 0.
            "preview_offset_s": (transcript or {}).get("playback_offset_s") or 0.0,
            "segments": len(segments),
        })
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tags": tags,
        "tolerance_s": tolerance,
        "base_rate": _base_rate(films, tolerance, grid),
        "common_films": sorted(common_ids),
        "common_until_s": {key: None if value == float("inf") else value
                           for key, value in common_until.items()},
        "grid_s": grid,
        "models": models,
        "films": film_rows,
    }
    write_json(layout.summary, payload)
    return payload
