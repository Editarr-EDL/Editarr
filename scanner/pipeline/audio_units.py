"""Turn a timed transcript into short text units for sentence-level classifiers.

A unit is one transcript segment, split at sentence ends when a segment runs longer than
`max_words`. `merge_s` optionally joins neighbouring units that start within that many
seconds of the first, giving classifiers more context at the cost of time resolution.
"""

from __future__ import annotations

import re
from typing import Any

MAX_WORDS = 40
_SENTENCE_END = re.compile(r"[.!?…]+[\"')\]]*$")


def _segment_units(segment: dict[str, Any], max_words: int) -> list[dict[str, Any]]:
    text = str(segment.get("text", "")).strip()
    start = float(segment.get("start_seconds", 0.0))
    end = float(segment.get("end_seconds", start))
    words = [word for word in segment.get("words") or [] if str(word.get("word", "")).strip()]
    if not text:
        return []
    if len(words) <= max_words:
        return [{"start": start, "end": end, "text": text}]
    units, current = [], []
    for word in words:
        current.append(word)
        token = str(word["word"]).strip()
        if len(current) >= max_words or (_SENTENCE_END.search(token) and len(current) >= 3):
            units.append(current)
            current = []
    if current:
        units.append(current)
    return [
        {
            "start": float(group[0]["start_seconds"]),
            "end": float(group[-1]["end_seconds"]),
            "text": " ".join(str(word["word"]).strip() for word in group),
        }
        for group in units
    ]


def transcript_units(
    segments: list[dict[str, Any]], *, max_words: int = MAX_WORDS, merge_s: float = 0.0
) -> list[dict[str, Any]]:
    """Return ordered `{index, start, end, text}` units for one film."""
    units = [unit for segment in segments for unit in _segment_units(segment, max_words)]
    units.sort(key=lambda unit: unit["start"])
    if merge_s > 0:
        merged: list[dict[str, Any]] = []
        for unit in units:
            if merged and unit["start"] - merged[-1]["start"] <= merge_s:
                merged[-1]["end"] = max(merged[-1]["end"], unit["end"])
                merged[-1]["text"] = f"{merged[-1]['text']} {unit['text']}"
            else:
                merged.append(dict(unit))
        units = merged
    return [
        {"index": index, "start": round(unit["start"], 3), "end": round(unit["end"], 3),
         "text": unit["text"]}
        for index, unit in enumerate(units)
    ]
