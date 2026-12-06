"""Capabilities and API payloads for sentence-classifier filters and sensitivity rules.

Kept apart from :mod:`scanner.settings.capabilities` so that module stays focused on the
general capability matrix.  Like it, this module never loads a model or downloads.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from scanner.models import ModelCapability

from .audio_sensitivity import (
    CLASSIFIER_FILTERS,
    DEFAULT_SENSITIVITY_RULE,
    SENSITIVITY_RULES,
)
from .audio_sensitivity_estimates import BLASPHEMY_ESTIMATES, FILTER_ESTIMATES, RULE_ESTIMATES
from .model_runtime import CapabilityEnvironment

DISPLAY_NAMES = {
    **{item.id: item.display_name for item in CLASSIFIER_FILTERS.values()},
    **{rule.id: rule.name for rule in SENSITIVITY_RULES},
}


def sentence_filter_capabilities(
    environment: CapabilityEnvironment,
    standard: Callable[..., ModelCapability],
    unavailable: Callable[[str, str | None], ModelCapability],
    known: Iterable[ModelCapability],
) -> list[ModelCapability]:
    """Classifier capabilities, then one capability per rule.

    ``standard`` builds a package-checked capability (as in ``model_capabilities``),
    ``unavailable(backend_id, reason)`` an unavailable one, and ``known`` holds the
    word-list filter capabilities that rules may use.  A rule is available only when
    every member is, and reports the first unavailable member's reason otherwise.
    """
    classifiers = [
        standard(
            item.id,
            "audio",
            item.packages,
            # Model2Vec heads are NumPy; only the Transformers models use the accelerator.
            device="cpu" if item.kind == "model2vec" else environment.torch_device,
        )
        for item in CLASSIFIER_FILTERS.values()
    ]
    by_id = {capability.id: capability for capability in (*known, *classifiers)}
    rules = []
    for rule in SENSITIVITY_RULES:
        blocked = next(
            (by_id[member] for member in rule.member_filters()
             if by_id[member].availability != "available"),
            None,
        )
        if blocked is None:
            rules.append(standard(rule.id, "audio", (), device=environment.torch_device))
        else:
            rules.append(unavailable(rule.id, blocked.reason))
    return [*classifiers, *rules]


def audio_filter_estimates() -> dict[str, dict[str, Any]]:
    """Measured estimates keyed by selectable filter id."""
    return {filter_id: dict(estimate) for filter_id, estimate in FILTER_ESTIMATES.items()}


def audio_sensitivity_payload(capabilities: Iterable[ModelCapability]) -> dict[str, Any]:
    """The Simple-mode slider: rules in order with members, estimates and availability."""
    available = {
        capability.id for capability in capabilities if capability.availability == "available"
    }
    return {
        "default": DEFAULT_SENSITIVITY_RULE,
        "rules": [
            {
                "id": rule.id,
                "name": rule.name,
                "min_votes": rule.min_votes,
                "members": [
                    {"filter": member.filter, "threshold": member.threshold}
                    for member in rule.members
                ],
                "estimate": dict(RULE_ESTIMATES[rule.id]),
                "available": rule.id in available,
                "blasphemy": rule.blasphemy,
            }
            for rule in SENSITIVITY_RULES
        ],
        "blasphemy": {key: dict(value) for key, value in BLASPHEMY_ESTIMATES.items()},
    }
