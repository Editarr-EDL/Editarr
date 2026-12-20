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
an M4 Pro (warm models; Apple Speech from the evaluation's 12 films, Whisper Base on five
minutes of TV dialogue, Whisper Turbo scaled by its ratio to Whisper Base and Cohere
Transcribe 2 on Metal, both on five minutes of synthesized dialogue, Qwen3-VL 8B on the 81
Balanced findings of a 29-minute episode). Cohere also runs on the CPU, so
``TRANSCRIBER_CPU_SECONDS_PER_AUDIO_HOUR`` holds its CPU rates on that dialogue, and
:func:`scan_time_estimates` picks the rate for the device each backend will use.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal, TypedDict

from scanner.models import ModelCapability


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

# Sensitivity rules (Simple mode), in slider order, measured through the scan pipeline:
# flags narrowed to their words, deity-word profanity left to the blasphemy detectors.
RULE_ESTIMATES: dict[str, FilterEstimate] = {
    "sensitivity_precise": _estimate(0.833, 0.789, 0.847, 0.797, 12.3, 5300, 6.9),
    "sensitivity_careful": _estimate(0.858, 0.851, 0.860, 0.674, 26.3, 2700, 4.2),
    "sensitivity_balanced": _estimate(0.878, 0.875, 0.879, 0.601, 38.4, 2600, 2.3),
    "sensitivity_thorough": _estimate(0.903, 0.919, 0.898, 0.501, 70.1, 4600, 4.0),
    "sensitivity_very_thorough": _estimate(0.925, 0.951, 0.916, 0.406, 132.1, 2700, 6.3),
    "sensitivity_maximum": _estimate(0.953, 0.984, 0.943, 0.319, 316.3, 5600, 6.4),
}


class BlasphemyEstimate(TypedDict):
    recall: float
    precision: float
    false_flags_per_hour: float
    findings_per_hour: float
    seconds_per_audio_hour: float
    memory_mb: int


# Every sensitivity rule's blasphemy detection, against the 241 `blasphemy` tags of the same
# films: the NO BLASPHEMY rules alone, and with the blasphemy-only Qwen3-VL 8B check (its
# findings that overlap a rule finding are dropped), each finding narrowed to its deity
# words. Qwen's memory is shared with its
# categorization step.
BLASPHEMY_ESTIMATES: dict[str, BlasphemyEstimate] = {
    "rules": BlasphemyEstimate(recall=0.548, precision=0.831, false_flags_per_hour=1.0,
                               findings_per_hour=6.0, seconds_per_audio_hour=0.03,
                               memory_mb=1),
    "rules_and_qwen": BlasphemyEstimate(recall=0.685, precision=0.817,
                                        false_flags_per_hour=1.4, findings_per_hour=7.6,
                                        seconds_per_audio_hour=79.0, memory_mb=7700),
}

# Costs outside the filter itself, for a whole-scan time estimate.
SCAN_TIME_ESTIMATES = {
    "transcriber_seconds_per_audio_hour": {
        "apple_speech": 35, "mlx_whisper": 50, "whisper": 340,
        "mlx_whisper_turbo": 145, "whisper_turbo": 760,
        "cohere_transcribe": 140, "cohere_transcribe_nano": 35,
    },
    "qwen_categorization_seconds_per_finding": 1.5,
    "qwen_load_seconds": 10,
}

# Cohere uses Metal where PyTorch verified it and the CPU otherwise.
TRANSCRIBER_CPU_SECONDS_PER_AUDIO_HOUR = {"cohere_transcribe": 1320, "cohere_transcribe_nano": 330}


def scan_time_estimates(capabilities: Iterable[ModelCapability]) -> dict:
    """``SCAN_TIME_ESTIMATES`` with each transcriber's rate for its advertised device."""
    devices = {capability.id: capability.device for capability in capabilities}
    rates = dict(SCAN_TIME_ESTIMATES["transcriber_seconds_per_audio_hour"])
    for backend_id, cpu_rate in TRANSCRIBER_CPU_SECONDS_PER_AUDIO_HOUR.items():
        if devices.get(backend_id) == "cpu":
            rates[backend_id] = cpu_rate
    return {**SCAN_TIME_ESTIMATES, "transcriber_seconds_per_audio_hour": rates}
