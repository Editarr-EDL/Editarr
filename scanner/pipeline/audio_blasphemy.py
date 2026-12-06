"""Blasphemy findings for sensitivity-rule scans: NO BLASPHEMY rules plus optional Qwen.

The rules (`blasphemy_rules`) run on every transcript unit. When the scan runs Qwen, the
blasphemy-only Qwen check (`qwen_blasphemy`) adds the moments the rules missed; its
findings that overlap a rule finding are dropped. Either way a finding covers only the
deity words of the matched phrase ("Oh, my God" flags "God"; see `blasphemy_words`). With
blasphemy detection on, profanity findings made only of deity words and filler ("god",
"oh my god", "goddamn") are left to these detectors, so sincere speech such as "I believe
in God" is not flagged as profanity, while "god damn it" still flags "damn".
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from scanner.models import FindingCreate, McfCategory, McfCategoryFamily, Severity

from .audio_units import transcript_units
from .blasphemy_rules import find_matches
from .blasphemy_words import deity_spans, only_deity_words
from .qwen_blasphemy import QwenBlasphemyResult, qwen_blasphemy_findings

RULE_CONFIDENCE = 0.95
_EDGE_PUNCTUATION = re.compile(r"^\W+|\W+$")


def _word_offsets(text: str, words: list[dict[str, Any]]) -> list[tuple[int, int] | None]:
    """Character range of each timed word within `text`, found in order."""
    offsets: list[tuple[int, int] | None] = []
    cursor, lowered = 0, text.casefold()
    for word in words:
        token = str(word["text"]).strip().casefold()
        position = lowered.find(token, cursor) if token else -1
        if position < 0:
            offsets.append(None)
            continue
        offsets.append((position, position + len(token)))
        cursor = position + len(token)
    return offsets


def _match_spans(unit: dict[str, Any], offsets, start: int, end: int,
                 ) -> list[tuple[str, float, float]]:
    """The match's deity words as `(label, start, end)`; else its words, else the unit."""
    label = _EDGE_PUNCTUATION.sub("", unit["text"][start:end]).casefold()[:80]
    covered = [(word["text"], word["start"], word["end"])
               for word, span in zip(unit["words"], offsets, strict=True)
               if span is not None and span[0] < end and span[1] > start]
    if not covered:
        return [(label, unit["start"], unit["end"])]
    return deity_spans(covered) or [(label, covered[0][1], covered[-1][2])]


def rule_blasphemy_findings(segments: list[dict[str, Any]], video_id: str, *,
                            padding: float) -> list[FindingCreate]:
    """One finding per deity name in each NO BLASPHEMY match, timed to its words."""
    findings = []
    for unit in transcript_units(segments):
        matches = find_matches(unit["text"])
        if not matches:
            continue
        offsets = _word_offsets(unit["text"], unit["words"])
        for start, end in matches:
            for label, first, last in _match_spans(unit, offsets, start, end):
                findings.append(FindingCreate(
                    video_id=video_id, source="audio", category=McfCategoryFamily.LANGUAGE,
                    subcategory=McfCategory.blasphemy, severity=Severity.MEDIUM,
                    confidence=RULE_CONFIDENCE, start_seconds=max(0.0, first - padding),
                    end_seconds=last + padding, label=label, details=unit["text"],
                ))
    return findings


def _overlaps(finding: FindingCreate, others: list[FindingCreate]) -> bool:
    end = finding.end_seconds or finding.start_seconds
    return any(finding.start_seconds <= (other.end_seconds or other.start_seconds)
               and end >= other.start_seconds for other in others)


def without_deity_profanity(findings: list[FindingCreate]) -> list[FindingCreate]:
    """Drop non-blasphemy findings made only of deity words and filler."""
    return [finding for finding in findings
            if finding.subcategory == McfCategory.blasphemy
            or not only_deity_words(finding.label or "")]


def blasphemy_findings(
    segments: list[dict[str, Any]],
    video_id: str,
    *,
    padding: float,
    qwen_model: str | None,
    qwen_check: Callable[..., QwenBlasphemyResult | None] = qwen_blasphemy_findings,
    progress_callback: Callable[[float, str], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> tuple[list[FindingCreate], str]:
    """Rule findings plus non-overlapping Qwen findings, and the Qwen outcome:
    ``not_requested``, ``unavailable`` or ``complete``/``partial``."""
    rules = rule_blasphemy_findings(segments, video_id, padding=padding)
    if not qwen_model:
        return rules, "not_requested"
    result = qwen_check(segments, qwen_model, video_id, padding=padding,
                        progress_callback=progress_callback, should_cancel=should_cancel)
    if result is None:
        return rules, "unavailable"
    added = [finding for finding in result.findings if not _overlaps(finding, rules)]
    outcome = "partial" if result.invalid_lines else "complete"
    return sorted(rules + added, key=lambda finding: finding.start_seconds), outcome
