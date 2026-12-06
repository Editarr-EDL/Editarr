"""Hugging Face text classifiers: Transformers sequence classifiers and Model2Vec pipelines.

Weights come from the Hugging Face cache; without `--allow-downloads` a model that is not
cached is reported unavailable instead of downloaded. Model2Vec pipelines saved in the
legacy `pipeline.skops` format load only scikit-learn types.
"""

from __future__ import annotations

import re
from typing import Any

from .base import AudioBackend, BackendUnavailable, unit_flags

_POSITIVE = re.compile(r"sex|nsfw|explicit|porn|adult|unsafe|toxic|fail|positive", re.I)
_NEGATIVE = re.compile(
    r"\b(?:non|not|no)[-_ ]?|^(?:safe|pass|neutral|normal|negative|clean)$", re.I
)


def positive_index(labels: list[str], explicit: str | None) -> int:
    """Index of the class that means 'sexual': an explicit label, a name such as `FAIL`
    or `sexual`, else index 1 of a binary classifier."""
    if explicit is not None:
        for index, label in enumerate(labels):
            if str(label) == explicit or str(index) == explicit:
                return index
        raise BackendUnavailable(f"Label {explicit!r} is not one of {labels}")
    named = [
        index for index, label in enumerate(labels)
        if _POSITIVE.search(str(label)) and not _NEGATIVE.search(str(label))
    ]
    if len(named) == 1:
        return named[0]
    if len(labels) == 2:
        return 1
    raise BackendUnavailable(f"Cannot tell which of {labels} is positive; use REPO@LABEL")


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
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self._device = "mps" if torch.backends.mps.is_available() else "cpu"
        self.tokenizer = AutoTokenizer.from_pretrained(self.path)
        model = AutoModelForSequenceClassification.from_pretrained(self.path)
        self.model = model.eval().to(self._device)
        labels = [model.config.id2label[index] for index in range(model.config.num_labels)]
        self.positive = positive_index(labels, self.label)
        self.labels, self.positive_label = labels, labels[self.positive]

    def classify(self, film, units, segments):
        import torch

        scores: list[float] = []
        texts = [unit["text"] for unit in units]
        with torch.inference_mode():
            for start in range(0, len(texts), self.batch_size):
                batch = self.tokenizer(
                    texts[start : start + self.batch_size], padding=True, truncation=True,
                    max_length=self.max_length, return_tensors="pt",
                ).to(self._device)
                logits = self.model(**batch).logits
                probabilities = torch.softmax(logits, dim=-1)[:, self.positive]
                scores.extend(probabilities.float().cpu().tolist())
                self._sample_memory(torch)
        return unit_flags(units, scores)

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
                "Model2Vec models need the evaluation extra: uv sync --inexact --extra evaluation"
            ) from error
        self.path = _snapshot(self.repo, self.allow_downloads)

    def load(self) -> None:
        import warnings

        from model2vec.inference import StaticModelPipeline

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.pipeline = StaticModelPipeline.from_pretrained(self.path)
        self.labels = [str(label) for label in self.pipeline.classes_]
        self.positive = positive_index(self.labels, self.label)
        self.positive_label = self.labels[self.positive]

    def classify(self, film, units, segments):
        if not units:
            return []
        probabilities = self.pipeline.predict_proba([unit["text"] for unit in units])
        return unit_flags(units, probabilities[:, self.positive].tolist())

    def meta(self) -> dict[str, Any]:
        return {**super().meta(), "labels": getattr(self, "labels", None),
                "positive_label": getattr(self, "positive_label", None)}
