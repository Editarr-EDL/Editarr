"""Audio findings for a sentence filter or sensitivity rule, including its blasphemy check."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from scanner.models import FindingCreate
from scanner.settings.audio_sensitivity import sentence_rule

from .audio_blasphemy import blasphemy_findings, without_deity_profanity
from .audio_sentence_filters import sentence_filter_findings

logger = logging.getLogger(__name__)


def rule_scan_findings(
    segments: list[dict[str, Any]],
    filter_id: str,
    video_id: str,
    *,
    padding: float,
    qwen_model: str | None,
    progress_callback: Callable[[float, str], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> list[FindingCreate]:
    """Sentence-filter findings, plus blasphemy findings for a sensitivity rule.

    Progress ends at 0.8 when Qwen categorization follows (``qwen_model``), else at 1.0;
    a rule's Qwen blasphemy check reports from 0.6 to 0.8.
    """
    rule = sentence_rule(filter_id)
    if rule is None:
        raise ValueError(f"Not a sentence filter: {filter_id}")
    findings = sentence_filter_findings(
        segments, filter_id, video_id, padding=padding, progress_callback=progress_callback,
        progress_fraction=(0.6 if rule.blasphemy else 0.8) if qwen_model else 1.0,
        should_cancel=should_cancel,
    )
    if not rule.blasphemy:
        return findings
    blasphemy, outcome = blasphemy_findings(
        segments, video_id, padding=padding, qwen_model=qwen_model,
        progress_callback=(
            (lambda fraction, message: progress_callback(0.6 + fraction * 0.2, message))
            if progress_callback
            else None
        ),
        should_cancel=should_cancel,
    )
    logger.info("Blasphemy: %d findings (Qwen check %s)", len(blasphemy), outcome)
    return without_deity_profanity(findings) + blasphemy
