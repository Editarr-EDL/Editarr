"""Common shape of an audio-evaluation backend.

A backend classifies one film at a time and returns flags: `{start, end, score, text,
label, sexual}` on the film's timeline. Score backends (`kind="scores"`) return one flag
per transcript unit with its probability, so thresholds can be swept after the run; flag
backends (`kind="flags"`) return only what they detected, each with score 1.0.
"""

from __future__ import annotations

from typing import Any

from scanner.evaluation.folder_eval.backends import BackendUnavailable

DEFAULT_THRESHOLD = 0.5


class AudioBackend:
    """Base backend; subclasses set the class attributes and implement load/classify."""

    model_id: str
    display_name: str
    family: str
    kind: str = "scores"
    source: str = ""
    threshold: float = DEFAULT_THRESHOLD

    def prepare(self) -> None:
        """Fetch weights before timing starts (downloads only when allowed)."""

    def load(self) -> None:
        raise NotImplementedError

    def classify(
        self, film: dict[str, Any], units: list[dict[str, Any]], segments: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def device(self) -> str:
        return "cpu"

    def accelerator_peak_mb(self) -> float | None:
        """Peak accelerator (Metal/MLX) allocation in MiB, when the runtime reports it."""
        return None

    def meta(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "display_name": self.display_name,
            "family": self.family,
            "kind": self.kind,
            "source": self.source,
            "threshold": self.threshold,
            "device": self.device(),
        }


def unit_flags(units: list[dict[str, Any]], scores: list[float]) -> list[dict[str, Any]]:
    """Pair each transcript unit with its positive-class probability."""
    return [
        {"start": unit["start"], "end": unit["end"], "score": round(float(score), 4),
         "text": unit["text"], "unit": unit["index"], "sexual": True}
        for unit, score in zip(units, scores, strict=True)
    ]


__all__ = ["AudioBackend", "BackendUnavailable", "DEFAULT_THRESHOLD", "unit_flags"]
