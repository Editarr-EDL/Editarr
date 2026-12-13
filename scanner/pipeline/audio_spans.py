"""Narrow a flagged transcript unit to the words that made a sentence filter flag it.

Each member that voted for a unit proposes spans of one to three words:

* a word list proposes the shortest runs it flags on their own;
* a classifier is probed by occlusion: the shortest window whose removal drops its
  score below its threshold (the largest drop wins). Model2Vec voters are used when a
  unit has one, since re-scoring with them is nearly free; slower classifiers probe only
  units no Model2Vec member voted for.

The spans are accepted only when the unit, re-scored by every rule member with all of
them removed, no longer collects the rule's votes. Otherwise, or when the transcript has
no word timings, the whole unit stays flagged: the meaning is spread across the sentence.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from .audio_classifiers import SentenceClassifier

MAX_SPAN_WORDS = 3


@dataclass(frozen=True)
class Span:
    """Inclusive word indexes within a unit; `word` names a word-list match."""

    first: int
    last: int
    word: str | None = None


@dataclass(frozen=True)
class Member:
    """One rule member, able to vote on any text."""

    filter: str
    threshold: float = 0.0
    classifier: SentenceClassifier | None = None
    word_hit: Callable[[str], str | None] | None = None
    cheap: bool = False

    def votes(self, texts: Sequence[str]) -> list[bool]:
        if self.classifier is not None:
            return [result.score >= self.threshold for result in self.classifier.score(texts)]
        return [self.word_hit(text) is not None for text in texts]


Words = list[dict[str, Any]]


def joined(words: Words, skip: set[int] | frozenset[int] = frozenset()) -> str:
    return " ".join(word["text"] for index, word in enumerate(words) if index not in skip)


def word_list_spans(words: Words, word_hit: Callable[[str], str | None]) -> list[Span] | None:
    """Non-overlapping runs of the smallest size (1-3 words) that the list flags."""
    for size in range(1, MAX_SPAN_WORDS + 1):
        spans, index = [], 0
        while index + size <= len(words):
            hit = word_hit(joined(words[index:index + size]))
            if hit is not None:
                spans.append(Span(index, index + size - 1, hit))
                index += size
            else:
                index += 1
        if spans:
            return spans
    return None


def occlusion_spans(classifier: SentenceClassifier, threshold: float,
                    units: dict[int, Words]) -> dict[int, Span]:
    """Per unit, the smallest window whose removal drops the score below `threshold`.

    Every unit's variants of one window size are scored in one batch. Units without
    such a window are absent from the result.
    """
    found = {key: Span(0, 0) for key, words in units.items() if len(words) == 1}
    pending = {key: words for key, words in units.items() if len(words) > 1}
    for size in range(1, MAX_SPAN_WORDS + 1):
        owners, variants = [], []
        for key, words in pending.items():
            for first in range(len(words) - size + 1):
                if size < len(words):
                    owners.append((key, first))
                    variants.append(joined(words, set(range(first, first + size))))
        best: dict[int, tuple[int, float]] = {}
        for (key, first), result in zip(owners, classifier.score(variants) if variants else [],
                                         strict=True):
            if result.score < threshold and (key not in best or result.score < best[key][1]):
                best[key] = (first, result.score)
        for key, (first, _score) in best.items():
            found[key] = Span(first, first + size - 1)
            del pending[key]
        if not pending:
            break
    return found


def merge_spans(spans: list[Span]) -> list[Span]:
    """Join overlapping spans and spans one word apart; keep a word only if unmixed.

    Separate matches of different word-list words stay separate, so profanity beside a
    deity word ("God, shit!") keeps its own label; overlapping ones take the longer word.
    """
    merged: list[Span] = []
    for span in sorted(spans, key=lambda item: (item.first, item.last)):
        previous = merged[-1] if merged else None
        distinct = (previous is not None and previous.word and span.word
                    and previous.word != span.word)
        if distinct and span.first > previous.last:
            merged.append(span)
        elif previous is not None and span.first <= previous.last + 2:
            if distinct:
                word = max(previous, span, key=lambda item: item.last - item.first).word
            else:
                word = previous.word if previous.word and span.word else None
            merged[-1] = Span(previous.first, max(previous.last, span.last), word)
        else:
            merged.append(span)
    return merged


def narrow_units(
    words_by_unit: dict[int, Words],
    voters: dict[int, list[Member]],
    members: Sequence[Member],
    min_votes: int,
) -> dict[int, list[Span]]:
    """Spans for each flagged unit that can be narrowed; other units stay whole."""
    proposals: dict[int, list[Span]] = {key: [] for key, words in words_by_unit.items() if words}
    failed: set[int] = set()
    by_classifier: dict[str, tuple[Member, dict[int, Words]]] = {}
    for key in list(proposals):
        words = words_by_unit[key]
        classifiers = [member for member in voters[key] if member.classifier is not None]
        probes = [member for member in classifiers if member.cheap] or classifiers
        for member in probes:
            by_classifier.setdefault(member.filter, (member, {}))[1][key] = words
        for member in voters[key]:
            if member.word_hit is None:
                continue
            spans = word_list_spans(words, member.word_hit)
            if spans is None:
                failed.add(key)
            else:
                proposals[key] += spans
    for member, units in by_classifier.values():
        found = occlusion_spans(member.classifier, member.threshold, units)
        for key in units:
            if key in found:
                proposals[key].append(found[key])
            else:
                failed.add(key)
    candidates = {key: merge_spans(spans) for key, spans in proposals.items()
                  if spans and key not in failed}
    keys = list(candidates)
    masked = [joined(words_by_unit[key], {index for span in candidates[key]
                                         for index in range(span.first, span.last + 1)})
              for key in keys]
    remaining = [0] * len(keys)
    for member in members:
        for position, vote in enumerate(member.votes(masked) if masked else []):
            remaining[position] += vote
    return {key: candidates[key] for key, votes in zip(keys, remaining, strict=True)
            if votes < min_votes}
