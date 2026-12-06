"""Measured quality and cost of the audio filters and sensitivity rules.

Source: the spoken sexual-content evaluation in docs/model-development.md ("Spoken
sexual-content evaluation"): 12 films, 25.8 hours, 1,506 tagged moments
(369 sexual_reference + 1,137 profanity), Apple Speech transcripts, sentence units.
Recall counts tagged moments caught; precision and false flags count flagged sentences.
Memory is the measured process footprint in MB; time is classification seconds per hour
of audio (transcription excluded).  Qwen was measured on a sample only (the first 20
minutes of 7 films), so it is marked ``partial``. ``findings_per_hour`` (all flags, right or
wrong) follows from the false flags and precision.

A scan's total time also includes transcription and, where Qwen is available, Qwen's
categorization of every finding; ``SCAN_TIME_ESTIMATES`` holds those costs as measured on
an M4 Pro (warm models; Apple Speech from the evaluation's 12 films, the Whisper backends
on five minutes of TV dialogue, Qwen3-VL 8B on the 81 Balanced findings of a 29-minute
episode).
"""

from __future__ import annotations

from typing import Literal, TypedDict


class FilterEstimate(TypedDict):
    recall: float
    recall_sexual: float
    recall_profanity: float
    precision: float
    false_flags_per_hour: float
    memory_mb: int
    seconds_per_audio_hour: float
    findings_per_hour: float
    sample: Literal["full", "partial"]


_COLUMNS = ("recall", "recall_sexual", "recall_profanity", "precision",
            "false_flags_per_hour", "memory_mb", "seconds_per_audio_hour")


def _estimate(*values: float, sample: Literal["full", "partial"] = "full") -> FilterEstimate:
    estimate = dict(zip(_COLUMNS, values, strict=True))
    estimate["memory_mb"] = int(estimate["memory_mb"])
    false_share = 1 - estimate["precision"]
    findings = estimate["false_flags_per_hour"] / false_share if false_share > 0 else 0.0
    return FilterEstimate(**estimate, findings_per_hour=round(findings, 1), sample=sample)


# Single filters at their default threshold (Advanced mode).
FILTER_ESTIMATES: dict[str, FilterEstimate] = {
    "better_profanity": _estimate(0.843, 0.767, 0.867, 0.785, 12.7, 60, 1.7),
    "glin_profanity": _estimate(0.790, 0.721, 0.813, 0.725, 15.9, 60, 0.8),
    "alt_profanity_check": _estimate(0.811, 0.650, 0.863, 0.717, 17.8, 130, 0.9),
    "enguard_tiny_2m": _estimate(0.637, 0.791, 0.588, 0.463, 41.6, 420, 0.01),
    "enguard_tiny_8m": _estimate(0.600, 0.786, 0.540, 0.506, 30.9, 550, 0.01),
    "enguard_small_32m": _estimate(0.543, 0.732, 0.482, 0.537, 22.4, 860, 0.01),
    "uget_sexual_content": _estimate(0.748, 0.799, 0.732, 0.604, 27.1, 2900, 1.1),
    "cbx_profanity_17m": _estimate(0.742, 0.539, 0.808, 0.823, 7.6, 1900, 0.25),
    "qwen": _estimate(0.875, 0.758, 0.947, 0.868, 15.4, 7700, 2100, sample="partial"),
}

# Sensitivity rules (Simple mode), in slider order.
RULE_ESTIMATES: dict[str, FilterEstimate] = {
    "sensitivity_precise": _estimate(0.851, 0.797, 0.869, 0.810, 11.1, 5300, 4.9),
    "sensitivity_careful": _estimate(0.880, 0.870, 0.884, 0.699, 23.0, 2700, 2.9),
    "sensitivity_balanced": _estimate(0.900, 0.902, 0.900, 0.600, 40.2, 2600, 2.0),
    "sensitivity_thorough": _estimate(0.921, 0.940, 0.915, 0.510, 70.9, 4600, 3.1),
    "sensitivity_very_thorough": _estimate(0.940, 0.962, 0.933, 0.417, 129.6, 2700, 3.8),
    "sensitivity_maximum": _estimate(0.958, 0.984, 0.950, 0.330, 311.0, 5600, 4.0),
}

# Costs outside the filter itself, for a whole-scan time estimate.
SCAN_TIME_ESTIMATES = {
    "transcriber_seconds_per_audio_hour": {"apple_speech": 35, "mlx_whisper": 50, "whisper": 340},
    "qwen_categorization_seconds_per_finding": 1.5,
    "qwen_load_seconds": 10,
}
