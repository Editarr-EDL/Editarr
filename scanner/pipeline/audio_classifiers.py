"""Sentence classifiers that score transcript text for sexual or offensive speech.

Each classifier loads from a local, verified model directory and returns one
:class:`SentenceScore` per input text.  :func:`load_classifier` acquires a filter's pinned
artifact through model acquisition and caches the loaded model for the worker process.
Transformers models run on Metal (MPS) when available, otherwise on the CPU; Model2Vec
models are NumPy and always run on the CPU.
"""

from __future__ import annotations

import re
import warnings
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from scanner.model_acquisition import acquire_artifact
from scanner.settings.audio_sensitivity import CLASSIFIER_FILTERS

_POSITIVE = re.compile(r"sex|nsfw|explicit|porn|adult|unsafe|toxic|fail|positive", re.I)
_NEGATIVE = re.compile(
    r"\b(?:non|not|no)[-_ ]?|^(?:safe|pass|neutral|normal|negative|clean)$", re.I
)
BatchCallback = Callable[[], None]


@dataclass(frozen=True)
class SentenceScore:
    """A sentence's positive-class probability and whether its evidence is sexual
    (rather than profane or insulting)."""

    score: float
    sexual: bool = True


class SentenceClassifier(Protocol):
    def score(self, texts: Sequence[str]) -> list[SentenceScore]: ...


def positive_index(labels: list[str], explicit: str | None) -> int:
    """Index of the class that means 'sexual': an explicit label, a name such as `FAIL`
    or `sexual`, else index 1 of a binary classifier.  Raises ``ValueError`` when the
    positive class cannot be identified."""
    if explicit is not None:
        for index, label in enumerate(labels):
            if str(label) == explicit or str(index) == explicit:
                return index
        raise ValueError(f"Label {explicit!r} is not one of {labels}")
    named = [
        index for index, label in enumerate(labels)
        if _POSITIVE.search(str(label)) and not _NEGATIVE.search(str(label))
    ]
    if len(named) == 1:
        return named[0]
    if len(labels) == 2:
        return 1
    raise ValueError(f"Cannot tell which of {labels} is positive; name the label")


def torch_device() -> str:
    """``mps`` when PyTorch can use Metal, otherwise ``cpu``."""
    import torch

    return "mps" if torch.backends.mps.is_available() else "cpu"


class Model2VecSentenceClassifier:
    """Model2Vec `StaticModelPipeline` (static embeddings plus a small MLP head).

    Legacy `pipeline.skops` heads are converted by Model2Vec, which loads only
    scikit-learn types from the file.
    """

    def __init__(self, path: str | Path, *, label: str | None = None) -> None:
        from model2vec.inference import StaticModelPipeline

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.pipeline = StaticModelPipeline.from_pretrained(Path(path))
        self.labels = [str(item) for item in self.pipeline.classes_]
        self.positive = positive_index(self.labels, label)

    def score(self, texts: Sequence[str]) -> list[SentenceScore]:
        if not texts:
            return []
        probabilities = self.pipeline.predict_proba(list(texts))
        return [SentenceScore(float(value)) for value in probabilities[:, self.positive]]


class TransformersSentenceClassifier:
    """`AutoModelForSequenceClassification` with a softmax over its classes."""

    batch_size = 32

    def __init__(self, path: str | Path, *, label: str | None = None, max_length: int = 128,
                 device: str | None = None) -> None:
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self.device = device or torch_device()
        self.max_length = max_length
        self.tokenizer = AutoTokenizer.from_pretrained(str(path))
        model = AutoModelForSequenceClassification.from_pretrained(str(path))
        self.model = model.eval().to(self.device)
        self.labels = [str(model.config.id2label[index])
                       for index in range(model.config.num_labels)]
        self.positive = positive_index(self.labels, label)

    def score(self, texts: Sequence[str], *,
              on_batch: BatchCallback | None = None) -> list[SentenceScore]:
        import torch

        scores: list[SentenceScore] = []
        texts = list(texts)
        with torch.inference_mode():
            for start in range(0, len(texts), self.batch_size):
                batch = self.tokenizer(
                    texts[start : start + self.batch_size], padding=True, truncation=True,
                    max_length=self.max_length, return_tensors="pt",
                ).to(self.device)
                logits = self.model(**batch).logits
                probabilities = torch.softmax(logits, dim=-1)[:, self.positive]
                scores.extend(SentenceScore(value)
                              for value in probabilities.float().cpu().tolist())
                if on_batch:
                    on_batch()
        return scores


_classifiers: dict[str, SentenceClassifier] = {}


def _create(filter_id: str, path: Path) -> SentenceClassifier:
    kind = CLASSIFIER_FILTERS[filter_id].kind
    if kind == "model2vec":
        return Model2VecSentenceClassifier(path, label="FAIL")
    if kind == "transformers":
        return TransformersSentenceClassifier(path, label="1", max_length=128)
    from .audio_cbx import CbxSentenceClassifier

    return CbxSentenceClassifier(path, heads=("offensive",))


def load_classifier(filter_id: str) -> SentenceClassifier:
    """Acquire (downloading when needed) and cache one classifier filter's model."""
    classifier = _classifiers.get(filter_id)
    if classifier is None:
        path = acquire_artifact(CLASSIFIER_FILTERS[filter_id].artifact_id)
        classifier = _classifiers[filter_id] = _create(filter_id, Path(path))
    return classifier
