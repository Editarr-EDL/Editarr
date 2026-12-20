"""Validate and select the per-family classification objects of a Qwen reply."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from scanner.models import MCF_CATEGORY_TO_FAMILY, McfCategory, McfCategoryFamily

from .severity_rubric import parse_level

# Qwen may name several subcategories for one family, but a longer run for a single
# family signals runaway or looping output, so the whole reply fails closed.
MAX_CLASSIFICATIONS_PER_FAMILY = 4
# Objects for unrequested families are ignored, but only this many beyond the
# requested families' allowance, so ignoring cannot admit runaway output.
MAX_IGNORED_CLASSIFICATIONS = 4

_CLASSIFICATION_KEYS = {"family", "subcategory", "confidence", "evidence"}


class InvalidClassificationError(ValueError):
    """Raised when a reply's classifications cannot be used; the reply fails closed."""

    def __init__(self, *, out_of_family: bool = False) -> None:
        super().__init__("out-of-family classification" if out_of_family else "invalid")
        self.out_of_family = out_of_family


@dataclass(frozen=True)
class QwenClassification:
    """One validated classification object from a constrained Qwen reply."""

    family: McfCategoryFamily
    subcategory: McfCategory
    confidence: float
    evidence: str
    severity: int | None


def _parse_classification(
    candidate: object, families: tuple[McfCategoryFamily, ...]
) -> QwenClassification:
    """Validate one untrusted classification object for the requested ``families``."""
    # Severity is optional and read leniently; an unusable value only lowers its rank.
    if not isinstance(candidate, dict) or set(candidate) - {"severity"} != _CLASSIFICATION_KEYS:
        raise InvalidClassificationError
    confidence = candidate["confidence"]
    evidence = candidate["evidence"]
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or not math.isfinite(confidence)
        or not 0.0 <= confidence <= 1.0
        or not isinstance(evidence, str)
        or not evidence.strip()
        or len(evidence) > 1_000
    ):
        raise InvalidClassificationError
    try:
        family = McfCategoryFamily(candidate["family"])
        subcategory = McfCategory(candidate["subcategory"])
    except (TypeError, ValueError):
        raise InvalidClassificationError from None
    if family not in families or MCF_CATEGORY_TO_FAMILY[subcategory.value] != family:
        raise InvalidClassificationError(out_of_family=True)
    return QwenClassification(
        family=family,
        subcategory=subcategory,
        confidence=float(confidence),
        evidence=evidence.strip(),
        severity=parse_level(candidate.get("severity"), family),
    )


def rank_classifications(
    classifications: list[object],
    families: tuple[McfCategoryFamily, ...],
    general: Mapping[McfCategoryFamily, McfCategory],
) -> dict[McfCategoryFamily, tuple[QwenClassification, ...]]:
    """Validate an objectionable reply and rank every classification per requested family.

    Objects naming an unrequested ``family`` (an unknown string or another real family)
    are ignored. Every other object must be a valid classification of its requested
    family and every family covered, with at most ``MAX_CLASSIFICATIONS_PER_FAMILY``
    objects per family; otherwise ``InvalidClassificationError`` is raised, as it is for
    a non-object, a missing or non-string ``family``, or more than
    ``MAX_IGNORED_CLASSIFICATIONS`` objects beyond the requested allowance. A family's
    objects are ordered by the highest usable severity (a missing one ranks lowest),
    then a specific subcategory over the family's ``general`` token, then the higher
    confidence, then the earliest position in the reply. A repeated subcategory keeps
    only its best-ranked object.
    """
    allowance = MAX_CLASSIFICATIONS_PER_FAMILY * len(families) + MAX_IGNORED_CLASSIFICATIONS
    if len(classifications) > allowance:
        raise InvalidClassificationError
    requested = {family.value for family in families}
    parsed = []
    for candidate in classifications:
        if not isinstance(candidate, dict) or not isinstance(candidate.get("family"), str):
            raise InvalidClassificationError
        if candidate["family"] in requested:
            parsed.append(_parse_classification(candidate, families))
    ranked: dict[McfCategoryFamily, tuple[QwenClassification, ...]] = {}
    for family in families:
        options = [item for item in parsed if item.family == family]
        if not options or len(options) > MAX_CLASSIFICATIONS_PER_FAMILY:
            raise InvalidClassificationError
        # A stable descending sort keeps reply order among equal keys.
        ordered = sorted(
            options,
            key=lambda item: (
                -1 if item.severity is None else item.severity,
                item.subcategory != general[family],
                item.confidence,
            ),
            reverse=True,
        )
        unique: dict[McfCategory, QwenClassification] = {}
        for item in ordered:
            unique.setdefault(item.subcategory, item)
        ranked[family] = tuple(unique.values())
    return ranked


def select_classifications(
    classifications: list[object],
    families: tuple[McfCategoryFamily, ...],
    general: Mapping[McfCategoryFamily, McfCategory],
) -> dict[McfCategoryFamily, QwenClassification]:
    """Choose the best-ranked classification per family; see :func:`rank_classifications`."""
    ranked = rank_classifications(classifications, families, general)
    return {family: options[0] for family, options in ranked.items()}
