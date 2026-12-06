"""CobuildX `cbx-indic-profanity-detector` multi-label classifiers (ModernBERT + linear heads).

The repository ships its own loader (`cbx_profanity.py`); this re-creates the same small
network from standard Transformers parts so no downloaded Python runs. The backbone
reads at most 256 tokens; its head scores `profanity`, `insult`, `hate`, `sexual` and an
overall `offensive` flag from the mean of the [CLS] state and the mean-pooled states.
A backend scores one head, or the highest of several heads, per transcript sentence.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .base import AudioBackend, BackendUnavailable, unit_flags
from .text_classifiers import _snapshot


def _network(path: Path, config: dict[str, Any]):
    import torch.nn as nn
    from safetensors.torch import load_file
    from transformers import AutoConfig, AutoModel

    class Net(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.backbone = AutoModel.from_config(AutoConfig.from_pretrained(path),
                                                  attn_implementation="sdpa")
            hidden = self.backbone.config.hidden_size
            if config.get("embedding_rank"):
                self.backbone.embeddings.tok_embeddings = nn.Sequential(
                    nn.Embedding(self.backbone.config.vocab_size, config["embedding_rank"]),
                    nn.Linear(config["embedding_rank"], hidden, bias=False))
            self.head = nn.Linear(hidden, len(config["heads"]))

        def forward(self, input_ids, attention_mask):
            states = self.backbone(input_ids=input_ids,
                                   attention_mask=attention_mask).last_hidden_state.float()
            mask = attention_mask.unsqueeze(-1).float()
            pooled = (states * mask).sum(1) / mask.sum(1).clamp(min=1)
            return self.head((states[:, 0] + pooled) / 2)

    net = Net()
    net.load_state_dict(load_file(str(path / "model.safetensors")))
    return net.eval()


class CbxClassifier(AudioBackend):
    family = "transformers"
    batch_size = 64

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
        self.config = json.loads((self.path / "profanity_config.json").read_text())
        missing = set(self.heads) - set(self.config["heads"])
        if missing:
            raise BackendUnavailable(f"{self.repo} has no head named {sorted(missing)}")
        card = [self.config["thresholds"][head] for head in self.heads]
        self.threshold = self._threshold if self._threshold is not None else round(min(card), 2)

    def load(self) -> None:
        import torch
        from transformers import AutoTokenizer

        self._device = "mps" if torch.backends.mps.is_available() else "cpu"
        self.tokenizer = AutoTokenizer.from_pretrained(self.path)
        self.net = _network(self.path, self.config).to(self._device)
        self.indexes = [self.config["heads"].index(head) for head in self.heads]

    def classify(self, film, units, segments):
        import torch

        max_len = self.config["max_len"]
        encoded = self.tokenizer([unit["text"] for unit in units], verbose=False)["input_ids"]
        encoded = [ids[: max_len - 1] + [ids[-1]] if len(ids) > max_len else ids
                   for ids in encoded]
        scores = [0.0] * len(encoded)
        order = sorted(range(len(encoded)), key=lambda index: len(encoded[index]))
        pad = self.tokenizer.pad_token_id
        with torch.inference_mode():
            for start in range(0, len(order), self.batch_size):
                batch = order[start : start + self.batch_size]
                width = max(len(encoded[index]) for index in batch)
                ids = torch.full((len(batch), width), pad, dtype=torch.long)
                mask = torch.zeros((len(batch), width), dtype=torch.long)
                for row, index in enumerate(batch):
                    ids[row, : len(encoded[index])] = torch.tensor(encoded[index])
                    mask[row, : len(encoded[index])] = 1
                probabilities = torch.sigmoid(
                    self.net(ids.to(self._device), mask.to(self._device))).cpu()
                for row, index in enumerate(batch):
                    scores[index] = max(float(probabilities[row, head]) for head in self.indexes)
        return unit_flags(units, scores)

    def device(self) -> str:
        return self._device

    def meta(self) -> dict[str, Any]:
        return {**super().meta(), "heads": list(self.heads)}
