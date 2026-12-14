"""Suggest per-film timestamp offsets when a local file is a different cut.

For each film, shift every tag by each candidate offset and count the tags a model's
flags catch. A clear peak away from zero suggests setting that film's `offsets` entry in
`audio_films.local.json` and rerunning `films`. Uses existing results; nothing is rerun.
"""

from __future__ import annotations

from typing import Any

from .paths import AudioLayout, read_json
from .scoring import DEFAULT_GRID_S, DEFAULT_TOLERANCE_S, score_film


def _shifted(film: dict[str, Any], offset: float) -> dict[str, Any]:
    events = [{**event, "start": event["start"] + offset, "end": event["end"] + offset}
              for event in film["events"]]
    return {**film, "events": events, "context_events": []}


def suggest_offsets(
    layout: AudioLayout, model_id: str, *, span_s: float = 240.0, step_s: float = 2.0,
    threshold: float | None = None,
) -> list[dict[str, Any]]:
    """Per film: tags caught at offset 0 and at the best offset in `[-span, span]`."""
    result = read_json(layout.model_result(model_id))
    threshold = result.get("threshold", 0.5) if threshold is None else threshold
    rows = []
    for film in layout.load_films()["films"]:
        scored = result["films"].get(film["imdb_id"])
        if not scored or not film["events"]:
            continue
        steps = int(span_s / step_s)
        counts = {}
        for index in range(-steps, steps + 1):
            offset = round(index * step_s, 3)
            events = score_film(_shifted(film, offset), scored["flags"], threshold=threshold,
                                tolerance=DEFAULT_TOLERANCE_S, grid=DEFAULT_GRID_S)["events"]
            counts[offset] = sum(event["caught"] for event in events)
        best = max(counts, key=lambda offset: (counts[offset], -abs(offset)))
        rows.append({"imdb_id": film["imdb_id"], "title": film["title"],
                     "events": len(film["events"]), "caught_at_zero": counts[0.0],
                     "best_offset_s": best, "caught_at_best": counts[best],
                     "current_offset_s": film.get("offset_s", 0.0)})
    return rows
