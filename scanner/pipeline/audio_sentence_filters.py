"""Sentence-level audio filters: single classifiers and voting sensitivity rules.

The transcript is split into sentence units; every rule member flags units on its own
(classifiers at the member's threshold, word lists by their own yes/no on the unit text)
and a unit becomes one Language finding when at least ``min_votes`` members flag it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from scanner.evaluation.subcategorization import subcategorize_detector_label
from scanner.models import FindingCreate, McfCategory, McfCategoryFamily, Severity
from scanner.settings.audio_sensitivity import CLASSIFIER_FILTERS, sentence_rule
from scanner.settings.capabilities import DISPLAY_NAMES

from .audio_classifiers import SentenceClassifier, load_classifier
from .audio_units import transcript_units
from .audio_words import _normalize_detected_word, _normalize_filter_word, _word_tokens
from .processes import ScanCancelledError

SEXUAL_LABEL = "sexual reference"
OFFENSIVE_LABEL = "offensive language"
WORD_LIST_LABEL = "profanity"
WORD_CONFIDENCE = 0.9

WordDetector = Callable[[str], bool]


@dataclass
class _UnitEvidence:
    votes: int = 0
    word: str | None = None
    sexual: bool = False
    score: float = 0.0


def _default_word_detector(filter_id: str) -> WordDetector:
    from .audio_filters import _audio_filter_detector

    return _audio_filter_detector(filter_id)


def _flagged_word(text: str, detector: WordDetector) -> str | None:
    """The first word of ``text`` the word list flags on its own, if any."""
    for token in _word_tokens(text):
        normalized = _normalize_detected_word(token)
        if normalized and (detector(_normalize_filter_word(token)) or detector(normalized)):
            return normalized
    return None


def _label(evidence: _UnitEvidence) -> tuple[str, McfCategory | None, float]:
    """Finding label, a fixed subcategory (``None`` to subcategorize the word) and
    confidence for one flagged unit."""
    if evidence.word:
        return evidence.word, None, WORD_CONFIDENCE
    if evidence.score > 0:
        subcategory = "sexualDialogue" if evidence.sexual else "vulgarity"
        label = SEXUAL_LABEL if evidence.sexual else OFFENSIVE_LABEL
        return label, McfCategory(subcategory), round(min(evidence.score, 1.0), 4)
    return WORD_LIST_LABEL, None, WORD_CONFIDENCE


def sentence_filter_findings(
    segments: list[dict[str, Any]],
    filter_id: str,
    video_id: str,
    *,
    padding: float,
    classifier_loader: Callable[[str], SentenceClassifier] | None = None,
    word_detector: Callable[[str], WordDetector] | None = None,
    progress_callback: Callable[[float, str], None] | None = None,
    progress_fraction: float = 1.0,
    should_cancel: Callable[[], bool] | None = None,
) -> list[FindingCreate]:
    """Score ``segments`` with a sentence filter or rule and return one finding per
    flagged unit.  Progress is reported at ``progress_fraction``; loaders are injectable
    so tests can supply fake models."""
    classifier_loader = classifier_loader or load_classifier
    word_detector = word_detector or _default_word_detector
    rule = sentence_rule(filter_id)
    if rule is None:
        raise ValueError(f"Not a sentence filter: {filter_id}")
    units = transcript_units(segments)
    texts = [unit["text"] for unit in units]
    evidence = [_UnitEvidence() for _ in units]
    for member in rule.members:
        if should_cancel and should_cancel():
            raise ScanCancelledError("Scan cancelled")
        classifier = CLASSIFIER_FILTERS.get(member.filter)
        if progress_callback:
            name = DISPLAY_NAMES[member.filter]
            progress_callback(progress_fraction, f"Scoring transcript sentences with {name}")
        if classifier is not None:
            threshold = classifier.threshold if member.threshold is None else member.threshold
            scores = classifier_loader(member.filter).score(texts) if texts else []
            for item, result in zip(evidence, scores, strict=True):
                if result.score >= threshold:
                    item.votes += 1
                    item.sexual = item.sexual or result.sexual
                    item.score = max(item.score, result.score)
            continue
        detector = word_detector(member.filter)
        for item, text in zip(evidence, texts, strict=True):
            if detector(text.casefold()):
                item.votes += 1
                item.word = item.word or _flagged_word(text, detector)
    findings = []
    for unit, item in zip(units, evidence, strict=True):
        if item.votes < rule.min_votes:
            continue
        label, subcategory, confidence = _label(item)
        if subcategory is None:
            subcategory = subcategorize_detector_label(
                producer=filter_id,
                category=McfCategoryFamily.LANGUAGE,
                label=label,
                confidence=confidence,
            ).subcategory
        findings.append(
            FindingCreate(
                video_id=video_id,
                category=McfCategoryFamily.LANGUAGE,
                subcategory=subcategory,
                start_seconds=max(0.0, unit["start"] - padding),
                end_seconds=unit["end"] + padding,
                severity=Severity.MEDIUM,
                confidence=confidence,
                label=label,
                details=unit["text"],
                source="audio",
            )
        )
    return findings
