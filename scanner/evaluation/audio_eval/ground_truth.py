"""Read timed tags from the Movie's Explicit Content CSVs.

`tag_timestamps.csv` rows carry `imdb_id`, `category`, `tag_name`, `start_approx` and
`end_approx` in whole seconds on a coarse grid (six seconds in this dataset), so a tag
at `start..end` covers roughly `[start, end + grid)`; scoring widens it accordingly.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

# Language and sexual tags near a flag explain an unmatched flag without counting it.
CONTEXT_CATEGORIES = frozenset({"language", "sexual", "other"})


def read_movies(directory: Path) -> dict[str, dict[str, str]]:
    with (directory / "movies.csv").open(newline="", encoding="utf-8") as handle:
        return {row["imdb_id"]: row for row in csv.DictReader(handle)}


def _rows(directory: Path, imdb_id: str) -> list[dict[str, str]]:
    with (directory / "tag_timestamps.csv").open(newline="", encoding="utf-8") as handle:
        return [row for row in csv.DictReader(handle) if row.get("imdb_id") == imdb_id]


def film_events(
    directory: Path, imdb_id: str, tags: list[str], offset_s: float = 0.0
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return the film's target events and nearby context tags, sorted by start.

    Each event id is `<imdb id>:<row number>` so results stay comparable across runs.
    """
    wanted = set(tags)
    events: list[dict[str, Any]] = []
    context: list[dict[str, Any]] = []
    for row in _rows(directory, imdb_id):
        try:
            start = float(row["start_approx"]) + offset_s
            end = max(float(row["end_approx"]) + offset_s, start)
        except (KeyError, TypeError, ValueError):
            continue
        record = {
            "id": f"{imdb_id}:{row.get('') or row.get('Unnamed: 0') or len(events) + len(context)}",
            "category": row["category"],
            "tag": row["tag_name"],
            "start": start,
            "end": end,
        }
        if row["tag_name"] in wanted:
            events.append(record)
        elif row["category"] in CONTEXT_CATEGORIES:
            context.append(record)
    events.sort(key=lambda event: (event["start"], event["tag"]))
    context.sort(key=lambda event: (event["start"], event["tag"]))
    return events, context
