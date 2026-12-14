"""CobuildX `cbx-indic-profanity-detector` multi-label classifiers (ModernBERT + linear heads).

Loading and scoring use the production `scanner.pipeline.audio_cbx` classifier, which
re-creates the network from standard Transformers parts so no downloaded Python runs. A
backend scores one head, or the highest of several heads, per transcript sentence.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from scanner.pipeline.audio_cbx import CbxSentenceClassifier

from .base import AudioBackend, BackendUnavailable, unit_flags
from .text_classifiers import _snapshot


class CbxClassifier(AudioBackend):
    family = "transformers"

    def __init__(self, model_id: str, repo: str, heads: tuple[str, ...], *, display_name: str,
                 threshold: float | None = None, allow_downloads: bool = False) -> None:
        self.model_id, self.repo, self.heads = model_id, repo, heads
        self.display_name = display_name
        self.source = f"https://huggingface.co/{repo}"
        self.allow_downloads = allow_downloads
        self._threshold = threshold
        self._device = "cpu"

    def prepare(self) -> None:
        self.path = Path(_snapshot(self.repo, self.allow_downloads))
        config = json.loads((self.path / "profanity_config.json").read_text())
        missing = set(self.heads) - set(config["heads"])
        if missing:
            raise BackendUnavailable(f"{self.repo} has no head named {sorted(missing)}")
        card = [config["thresholds"][head] for head in self.heads]
        self.threshold = self._threshold if self._threshold is not None else round(min(card), 2)

    def load(self) -> None:
        self.classifier = CbxSentenceClassifier(self.path, heads=self.heads)
        self._device = self.classifier.device

    def classify(self, film, units, segments):
        results = self.classifier.score([unit["text"] for unit in units])
        return unit_flags(units, [result.score for result in results])

    def device(self) -> str:
        return self._device

    def meta(self) -> dict[str, Any]:
        return {**super().meta(), "heads": list(self.heads)}
