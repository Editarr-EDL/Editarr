"""Sentence-classifier audio filters and the sensitivity rules that combine them.

Pure declarations shared by capabilities, model acquisition, provenance and the audio
pipeline.  A *classifier filter* scores each transcript sentence with one pinned model and
flags it at the filter's threshold.  A *sensitivity rule* flags a sentence when at least
``min_votes`` of its members flag it; members are classifier filters at a rule-specific
threshold or word-list filters (threshold ``None``).  Sensitivity rules also detect
blasphemy (``blasphemy``): the NO BLASPHEMY rules always, and the blasphemy-only Qwen check
when the scan runs Qwen.  Both kinds are stored in the free-text ``scans.audio_filter``
column.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

# Bump when a rule's members, thresholds or vote counts change, so scan provenance tells
# results from different rule definitions apart.
SENSITIVITY_RULES_VERSION = "2026.12.06"
# How flagged sentences are narrowed to their offending words (pipeline/audio_spans.py).
SPAN_METHOD = "word-occlusion-v1"
# Blasphemy detectors of the sensitivity rules (pipeline/audio_blasphemy.py).
BLASPHEMY_RULES = "no-blasphemy@959966444de1"
BLASPHEMY_QWEN = "qwen-blasphemy-v1"

WORD_LIST_FILTERS = ("better_profanity", "glin_profanity", "alt_profanity_check")
TORCH_PACKAGES = ("torch", "transformers", "safetensors")


@dataclass(frozen=True)
class ClassifierFilter:
    """One sentence classifier: its pinned artifact, loader kind and default threshold."""

    id: str
    display_name: str
    artifact_id: str
    kind: Literal["model2vec", "transformers", "cbx"]
    threshold: float
    packages: tuple[str, ...]


@dataclass(frozen=True)
class RuleMember:
    filter: str
    threshold: float | None


@dataclass(frozen=True)
class SensitivityRule:
    id: str
    name: str
    min_votes: int
    members: tuple[RuleMember, ...]
    blasphemy: bool = False

    def member_filters(self) -> tuple[str, ...]:
        return tuple(member.filter for member in self.members)


def _model2vec(filter_id: str, name: str, artifact_id: str, threshold: float):
    return ClassifierFilter(filter_id, name, artifact_id, "model2vec", threshold,
                            (*TORCH_PACKAGES, "model2vec", "skops"))


CLASSIFIER_FILTERS: dict[str, ClassifierFilter] = {
    item.id: item
    for item in (
        _model2vec("enguard_tiny_2m", "enguard tiny-guard 2M", "enguard-tiny-guard-2m", 0.3),
        _model2vec("enguard_tiny_8m", "enguard tiny-guard 8M", "enguard-tiny-guard-8m", 0.3),
        _model2vec("enguard_small_32m", "enguard small-guard 32M", "enguard-small-guard-32m",
                   0.4),
        ClassifierFilter("uget_sexual_content", "uget sexual content (mBERT)",
                         "uget-sexual-content", "transformers", 0.9, TORCH_PACKAGES),
        ClassifierFilter("cbx_profanity_17m", "CobuildX profanity 17M",
                         "cbx-indic-profanity-17m", "cbx", 0.8, TORCH_PACKAGES),
    )
}


def _rule(rule_id: str, name: str, min_votes: int, *members: str) -> SensitivityRule:
    """``members`` are ``filter@threshold`` for classifiers or a bare word-list id."""
    parsed = []
    for member in members:
        filter_id, _, threshold = member.partition("@")
        parsed.append(RuleMember(filter_id, float(threshold) if threshold else None))
    return SensitivityRule(rule_id, name, min_votes, tuple(parsed), blasphemy=True)


# Slider order, from fewest false flags (precision) to most caught (recall).
SENSITIVITY_RULES: tuple[SensitivityRule, ...] = (
    _rule("sensitivity_precise", "Precise", 3, "enguard_tiny_2m@0.7", "enguard_small_32m@0.5",
          "uget_sexual_content@0.9", "cbx_profanity_17m@0.1", "better_profanity",
          "glin_profanity", "alt_profanity_check"),
    _rule("sensitivity_careful", "Careful", 2, "enguard_tiny_2m@0.5", "enguard_tiny_8m@0.3",
          "cbx_profanity_17m@0.3", "better_profanity", "alt_profanity_check"),
    _rule("sensitivity_balanced", "Balanced", 1, "enguard_tiny_2m@0.5", "enguard_tiny_8m@0.7",
          "cbx_profanity_17m@0.7", "better_profanity"),
    _rule("sensitivity_thorough", "Thorough", 1, "enguard_tiny_8m@0.3",
          "uget_sexual_content@0.9", "cbx_profanity_17m@0.7", "better_profanity"),
    _rule("sensitivity_very_thorough", "Very thorough", 1, "enguard_tiny_2m@0.3",
          "enguard_tiny_8m@0.3", "cbx_profanity_17m@0.3", "better_profanity",
          "glin_profanity", "alt_profanity_check"),
    _rule("sensitivity_maximum", "Maximum", 1, "enguard_tiny_2m@0.1", "enguard_tiny_8m@0.1",
          "enguard_small_32m@0.1", "uget_sexual_content@0.9", "cbx_profanity_17m@0.1",
          "better_profanity", "glin_profanity"),
)
RULES_BY_ID = {rule.id: rule for rule in SENSITIVITY_RULES}
DEFAULT_SENSITIVITY_RULE = "sensitivity_balanced"
CLASSIFIER_FILTER_IDS = tuple(CLASSIFIER_FILTERS)
SENSITIVITY_RULE_IDS = tuple(RULES_BY_ID)
SENTENCE_FILTER_IDS = CLASSIFIER_FILTER_IDS + SENSITIVITY_RULE_IDS


def sentence_rule(filter_id: str) -> SensitivityRule | None:
    """The voting rule for a sentence filter: a sensitivity rule, or a one-member rule
    for a single classifier at its default threshold; ``None`` for other filters."""
    if filter_id in RULES_BY_ID:
        return RULES_BY_ID[filter_id]
    classifier = CLASSIFIER_FILTERS.get(filter_id)
    if classifier is None:
        return None
    return SensitivityRule(
        classifier.id, classifier.display_name, 1,
        (RuleMember(classifier.id, classifier.threshold),),
    )


def sentence_filter_settings(filter_id: str | None) -> dict[str, object] | None:
    """Provenance record of a sentence filter's members, thresholds and rule version."""
    rule = sentence_rule(filter_id or "")
    if rule is None:
        return None
    return {
        "rule": rule.id,
        "version": SENSITIVITY_RULES_VERSION,
        "spans": SPAN_METHOD,
        "min_votes": rule.min_votes,
        "members": [
            {"filter": member.filter, "threshold": member.threshold} for member in rule.members
        ],
        **({"blasphemy": {"rules": BLASPHEMY_RULES, "qwen": BLASPHEMY_QWEN}}
           if rule.blasphemy else {}),
    }
