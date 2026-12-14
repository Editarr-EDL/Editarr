"""Hugging Face text classifiers: Transformers sequence classifiers and Model2Vec pipelines.

Weights come from the Hugging Face cache; without `--allow-downloads` a model that is not
cached is reported unavailable instead of downloaded. Loading and scoring use the
production classifiers in `scanner.pipeline.audio_classifiers`, so measured results match
what a scan runs. Model2Vec pipelines saved in the legacy `pipeline.skops` format load
only scikit-learn types.
"""

from __future__ import annotations

from typing import Any

from scanner.pipeline.audio_classifiers import (
    Model2VecSentenceClassifier,
    TransformersSentenceClassifier,
    positive_index,
)

from .base import AudioBackend, BackendUnavailable, unit_flags

__all__ = ["Model2VecClassifier", "TransformersClassifier", "positive_index"]


def _snapshot(repo: str, allow_downloads: bool) -> str:
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError

    try:
        return snapshot_download(repo, local_files_only=not allow_downloads)
    except LocalEntryNotFoundError as error:
        raise BackendUnavailable(
            f"{repo} is not in the Hugging Face cache; rerun with --allow-downloads"
        ) from error


class TransformersClassifier(AudioBackend):
    """`AutoModelForSequenceClassification` on MPS when available, else CPU."""

    family = "transformers"
    batch_size = 32

    def __init__(self, model_id: str, repo: str, *, display_name: str | None = None,
                 label: str | None = None, max_length: int = 128,
                 allow_downloads: bool = False) -> None:
        self.model_id = model_id
        self.display_name = display_name or repo
        self.source = f"https://huggingface.co/{repo}"
        self.repo, self.label, self.max_length = repo, label, max_length
        self.allow_downloads = allow_downloads
        self._device = "cpu"
        self._peak_mb: float | None = None

    def prepare(self) -> None:
        self.path = _snapshot(self.repo, self.allow_downloads)

    def load(self) -> None:
        try:
            self.classifier = TransformersSentenceClassifier(
                self.path, label=self.label, max_length=self.max_length)
        except ValueError as error:
            raise BackendUnavailable(str(error)) from error
        self._device = self.classifier.device
        self.labels = self.classifier.labels
        self.positive_label = self.labels[self.classifier.positive]

    def classify(self, film, units, segments):
        import torch

        results = self.classifier.score([unit["text"] for unit in units],
                                        on_batch=lambda: self._sample_memory(torch))
        return unit_flags(units, [result.score for result in results])

    def _sample_memory(self, torch) -> None:
        if self._device == "mps":
            current = torch.mps.driver_allocated_memory() / 2**20
            self._peak_mb = max(self._peak_mb or 0.0, round(current, 1))

    def device(self) -> str:
        return self._device

    def accelerator_peak_mb(self) -> float | None:
        return self._peak_mb

    def meta(self) -> dict[str, Any]:
        return {**super().meta(), "labels": getattr(self, "labels", None),
                "positive_label": getattr(self, "positive_label", None),
                "max_length": self.max_length}


class Model2VecClassifier(AudioBackend):
    """Model2Vec `StaticModelPipeline` (static embeddings plus a small MLP head) on CPU."""

    family = "model2vec"

    def __init__(self, model_id: str, repo: str, *, display_name: str | None = None,
                 label: str | None = None, allow_downloads: bool = False) -> None:
        self.model_id = model_id
        self.display_name = display_name or repo
        self.source = f"https://huggingface.co/{repo}"
        self.repo, self.label, self.allow_downloads = repo, label, allow_downloads

    def prepare(self) -> None:
        try:
            import model2vec  # noqa: F401
            import skops  # noqa: F401
        except ImportError as error:
            raise BackendUnavailable(
                "Model2Vec models need model2vec and skops: uv sync --inexact"
            ) from error
        self.path = _snapshot(self.repo, self.allow_downloads)

    def load(self) -> None:
        try:
            self.classifier = Model2VecSentenceClassifier(self.path, label=self.label)
        except ValueError as error:
            raise BackendUnavailable(str(error)) from error
        self.labels = self.classifier.labels
        self.positive_label = self.labels[self.classifier.positive]

    def classify(self, film, units, segments):
        results = self.classifier.score([unit["text"] for unit in units])
        return unit_flags(units, [result.score for result in results])

    def meta(self) -> dict[str, Any]:
        return {**super().meta(), "labels": getattr(self, "labels", None),
                "positive_label": getattr(self, "positive_label", None)}
