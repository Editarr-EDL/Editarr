"""Editarr's shipped transcript detectors: Qwen language detection and profanity filters.

Qwen runs the same transcript discovery and categorization as an audio scan, so its
findings are the ones a scan would store. Findings categorized as `sexualDialogue`,
`innuendo` or any sex subcategory count as sexual flags; its other language findings are
kept with `sexual: false` so the viewer can show a moment caught under another category.
The profanity filters have no sexual category: every unit they flag counts, which makes
them a word-list baseline rather than a like-for-like detector.
"""

from __future__ import annotations

from typing import Any

from scanner.models import MCF_CATEGORY_TO_FAMILY, McfCategoryFamily

from .base import AudioBackend, BackendUnavailable

SEXUAL_LANGUAGE = frozenset({"sexualDialogue", "innuendo"})
QWEN_MODELS = {
    "qwen3-vl-8b": ("qwen3-vl-8b-instruct-4bit", "Qwen3-VL 8B (Editarr language detection)"),
    "qwen3-vl-4b": ("qwen3-vl-4b-instruct-4bit", "Qwen3-VL 4B (Editarr language detection)"),
    "qwen38-27b": ("qwen38-27b-instruct-4bit", "Qwen 27B (Editarr language detection)"),
    "qwen35-9b": ("qwen35-9b-4bit", "Qwen3.5 9B (Editarr language detection)"),
}
PROFANITY_FILTERS = {
    "better-profanity": ("better_profanity", "better-profanity word list (baseline)"),
    "glin-profanity": ("glin_profanity", "glin-profanity (baseline)"),
    "alt-profanity-check": ("alt_profanity_check", "alt-profanity-check (baseline)"),
}


def is_sexual(subcategory: str) -> bool:
    family = MCF_CATEGORY_TO_FAMILY.get(subcategory)
    return subcategory in SEXUAL_LANGUAGE or family == McfCategoryFamily.SEX


class QwenLanguage(AudioBackend):
    family = "qwen-mlx"
    kind = "flags"

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        self.artifact, self.display_name = QWEN_MODELS[model_id]
        self.source = f"editarr:{self.artifact}"
        self.statuses: list[str] = []

    def prepare(self) -> None:
        from scanner.evaluation.folder_eval.backends import require_local_artifacts
        from scanner.settings.capabilities import qwen_enrichment_capability

        if qwen_enrichment_capability().availability != "available":
            raise BackendUnavailable("Qwen language detection is unavailable on this machine")
        require_local_artifacts((self.artifact,))

    def load(self) -> None:
        from scanner.pipeline import qwen_summary

        qwen_summary._load_model(self.artifact)

    def classify(self, film, units, segments):
        from scanner.pipeline.qwen_language import categorize_language_findings

        statuses: list[str] = []
        findings = categorize_language_findings(
            [], self.artifact, transcript_segments=segments, video_id=film["imdb_id"],
            audio_padding_seconds=0.0, provenance_callback=statuses.append,
        )
        status = statuses[-1] if statuses else "failed"
        self.statuses.append(status)
        if status not in {"complete", "no_inputs"}:
            raise RuntimeError(f"Qwen language detection ended with status {status!r}")
        return [
            {
                "start": round(finding.start_seconds, 3),
                "end": round(finding.end_seconds or finding.start_seconds, 3),
                "score": 1.0,
                "text": finding.details or "",
                "label": f"{finding.subcategory.value}: {finding.label or ''}".strip(),
                "sexual": is_sexual(finding.subcategory.value),
            }
            for finding in findings
        ]

    def device(self) -> str:
        return "mlx-gpu"

    def meta(self) -> dict[str, Any]:
        return {**super().meta(), "statuses": self.statuses}

    def accelerator_peak_mb(self) -> float | None:
        try:
            import mlx.core as mx
        except ImportError:
            return None
        peak = getattr(mx, "get_peak_memory", None) or mx.metal.get_peak_memory
        return round(peak() / 2**20, 1)


class ProfanityFilter(AudioBackend):
    family = "word-filter"
    kind = "flags"

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        self.filter_name, self.display_name = PROFANITY_FILTERS[model_id]
        self.source = f"editarr:{self.filter_name}"

    def load(self) -> None:
        from scanner.pipeline.audio_filters import _audio_filter_detector

        self.detector = _audio_filter_detector(self.filter_name)
        self.detector("warm up")

    def classify(self, film, units, segments) -> list[dict[str, Any]]:
        return [
            {"start": unit["start"], "end": unit["end"], "score": 1.0, "text": unit["text"],
             "unit": unit["index"], "label": "profanity", "sexual": True}
            for unit in units
            if self.detector(unit["text"].casefold())
        ]
