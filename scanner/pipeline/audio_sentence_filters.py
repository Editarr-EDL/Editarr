"""Sentence-level audio filters: single classifiers and voting sensitivity rules.

The transcript is split into sentence units; every rule member flags units on its own
(classifiers at the member's threshold, word lists by their own yes/no on the unit text)
and a unit is flagged when at least ``min_votes`` members flag it. A flagged unit becomes
one Language finding per span of offending words when ``audio_spans`` can narrow it, or
one finding for the whole unit otherwise.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from scanner.evaluation.subcategorization import subcategorize_detector_label
from scanner.models import FindingCreate, McfCategory, McfCategoryFamily, Severity
from scanner.settings.audio_sensitivity import CLASSIFIER_FILTERS, sentence_rule
from scanner.settings.capabilities import DISPLAY_NAMES

from .audio_classifiers import SentenceClassifier, load_classifier
from .audio_spans import Member, Span, narrow_units
from .audio_units import transcript_units
from .audio_words import _normalize_detected_word, _normalize_filter_word, _word_tokens
from .blasphemy_words import only_deity_words
from .processes import ScanCancelledError

SEXUAL_LABEL = "sexual reference"
OFFENSIVE_LABEL = "offensive language"
WORD_LIST_LABEL = "profanity"
WORD_CONFIDENCE = 0.9

WordDetector = Callable[[str], bool]
_EDGE_PUNCTUATION = re.compile(r"^[^\w]+|[^\w]+$")


@dataclass
class _UnitEvidence:
    votes: int = 0
    word: str | None = None
    sexual: bool = False
    score: float = 0.0
    phrase: str | None = None
    voters: list[Member] = field(default_factory=list)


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


def _unit_word(text: str, detector: WordDetector, current: str | None) -> str | None:
    """Label for a whole flagged unit: its first flagged non-deity word, if any.

    A deity-only label would let ``without_deity_profanity`` drop the finding, so profanity
    beside a deity word ("God, shit!") keeps the unit when it cannot be narrowed.
    """
    if current and not only_deity_words(current):
        return current
    flagged = [word for token in _word_tokens(text) if (word := _flagged_word(token, detector))]
    return next((word for word in flagged if not only_deity_words(word)),
                current or next(iter(flagged), None))


def _word_hit(detector: WordDetector) -> Callable[[str], str | None]:
    """The word-list label for a run of words the list flags on its own, if any."""

    def hit(text: str) -> str | None:
        tokens = _word_tokens(text)
        if len(tokens) == 1:
            return _flagged_word(text, detector)
        return " ".join(tokens).casefold() if tokens and detector(text.casefold()) else None

    return hit


def _label(evidence: _UnitEvidence) -> tuple[str, McfCategory | None, float]:
    """Finding label, a fixed subcategory (``None`` to subcategorize the word) and
    confidence for one flagged unit."""
    if evidence.word:
        return evidence.word, None, WORD_CONFIDENCE
    if evidence.score > 0:
        subcategory = "sexualDialogue" if evidence.sexual else "vulgarity"
        label = evidence.phrase or (SEXUAL_LABEL if evidence.sexual else OFFENSIVE_LABEL)
        return label, McfCategory(subcategory), round(min(evidence.score, 1.0), 4)
    return WORD_LIST_LABEL, None, WORD_CONFIDENCE


def _finding(
    video_id: str, start: float, end: float, padding: float, text: str,
    evidence: _UnitEvidence, filter_id: str,
) -> FindingCreate:
    label, subcategory, confidence = _label(evidence)
    if subcategory is None:
        subcategory = subcategorize_detector_label(
            producer=filter_id,
            category=McfCategoryFamily.LANGUAGE,
            label=label,
            confidence=confidence,
        ).subcategory
    return FindingCreate(
        video_id=video_id,
        category=McfCategoryFamily.LANGUAGE,
        subcategory=subcategory,
        start_seconds=max(0.0, start - padding),
        end_seconds=end + padding,
        severity=Severity.MEDIUM,
        confidence=confidence,
        label=label,
        details=text,
        source="audio",
    )


def _phrase(words: list[dict[str, Any]]) -> str:
    """Span words for a label: case-folded, edge punctuation removed ("fuck's" stays)."""
    trimmed = (_EDGE_PUNCTUATION.sub("", str(word["text"])).casefold() for word in words)
    return " ".join(word for word in trimmed if word)


def _span_evidence(evidence: _UnitEvidence, span: Span, phrase: str) -> _UnitEvidence:
    """Label a span with its words: a word-list span is subcategorized from its word, a
    classifier span keeps the classifier's subcategory."""
    if span.word:
        return _UnitEvidence(evidence.votes, span.word, evidence.sexual, evidence.score)
    if evidence.score > 0:
        return _UnitEvidence(evidence.votes, None, evidence.sexual, evidence.score,
                             phrase or None)
    return evidence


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
    """Score ``segments`` with a sentence filter or rule and return findings for the
    offending words of each flagged unit.  Progress is reported at ``progress_fraction``;
    loaders are injectable so tests can supply fake models."""
    classifier_loader = classifier_loader or load_classifier
    word_detector = word_detector or _default_word_detector
    rule = sentence_rule(filter_id)
    if rule is None:
        raise ValueError(f"Not a sentence filter: {filter_id}")
    units = transcript_units(segments)
    texts = [unit["text"] for unit in units]
    evidence = [_UnitEvidence() for _ in units]
    members: list[Member] = []
    for rule_member in rule.members:
        if should_cancel and should_cancel():
            raise ScanCancelledError("Scan cancelled")
        classifier = CLASSIFIER_FILTERS.get(rule_member.filter)
        if progress_callback:
            name = DISPLAY_NAMES[rule_member.filter]
            progress_callback(progress_fraction, f"Scoring transcript sentences with {name}")
        if classifier is not None:
            threshold = (classifier.threshold if rule_member.threshold is None
                         else rule_member.threshold)
            member = Member(rule_member.filter, threshold,
                            classifier=classifier_loader(rule_member.filter),
                            cheap=classifier.kind == "model2vec")
            members.append(member)
            scores = member.classifier.score(texts) if texts else []
            for item, result in zip(evidence, scores, strict=True):
                if result.score >= threshold:
                    item.votes += 1
                    item.voters.append(member)
                    item.sexual = item.sexual or result.sexual
                    item.score = max(item.score, result.score)
            continue
        detector = word_detector(rule_member.filter)
        member = Member(rule_member.filter, word_hit=_word_hit(detector))
        members.append(member)
        for item, text in zip(evidence, texts, strict=True):
            if detector(text.casefold()):
                item.votes += 1
                item.voters.append(member)
                item.word = _unit_word(text, detector, item.word)
    flagged = [index for index, item in enumerate(evidence) if item.votes >= rule.min_votes]
    if should_cancel and should_cancel():
        raise ScanCancelledError("Scan cancelled")
    if progress_callback and flagged:
        progress_callback(progress_fraction, "Finding the offending words")
    narrowed = narrow_units(
        {index: units[index]["words"] for index in flagged},
        {index: evidence[index].voters for index in flagged},
        members,
        rule.min_votes,
    )
    findings = []
    for index in flagged:
        unit, item = units[index], evidence[index]
        if index not in narrowed:
            findings.append(_finding(video_id, unit["start"], unit["end"], padding,
                                     unit["text"], item, filter_id))
            continue
        words = unit["words"]
        for span in narrowed[index]:
            phrase = _phrase(words[span.first:span.last + 1])
            findings.append(_finding(video_id, words[span.first]["start"],
                                     words[span.last]["end"], padding, unit["text"],
                                     _span_evidence(item, span, phrase), filter_id))
    return findings
