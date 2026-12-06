"""CobuildX `cbx-indic-profanity-detector` multi-label classifier (ModernBERT + linear heads).

The model repository ships its own loader (`cbx_profanity.py`); this re-creates the same
small network from standard Transformers parts so no downloaded Python ever runs.  The
backbone reads at most `max_len` tokens; its head scores `profanity`, `insult`, `hate`,
`sexual` and an overall `offensive` flag from the mean of the [CLS] state and the
mean-pooled states.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .audio_classifiers import SentenceScore, torch_device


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


class CbxSentenceClassifier:
    """Scores the highest of ``heads`` per sentence.  A flag counts as sexual when the
    `sexual` head is at least the `profanity` head."""

    batch_size = 64

    def __init__(self, path: str | Path, *, heads: tuple[str, ...] = ("offensive",),
                 device: str | None = None) -> None:
        from transformers import AutoTokenizer

        path = Path(path)
        self.config = json.loads((path / "profanity_config.json").read_text())
        missing = set(heads) - set(self.config["heads"])
        if missing:
            raise ValueError(f"The CobuildX model has no head named {sorted(missing)}")
        self.heads = heads
        self.device = device or torch_device()
        self.tokenizer = AutoTokenizer.from_pretrained(str(path))
        self.net = _network(path, self.config).to(self.device)

    def head_probabilities(self, texts: Sequence[str]) -> list[dict[str, float]]:
        """Every head's sigmoid probability for each text."""
        import torch

        if not texts:
            return []
        max_len = self.config["max_len"]
        encoded = self.tokenizer(list(texts), verbose=False)["input_ids"]
        encoded = [ids[: max_len - 1] + [ids[-1]] if len(ids) > max_len else ids
                   for ids in encoded]
        results: list[dict[str, float]] = [{} for _ in encoded]
        # Batch similar lengths together to keep padding small.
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
                    self.net(ids.to(self.device), mask.to(self.device))).cpu().tolist()
                for row, index in enumerate(batch):
                    results[index] = dict(zip(self.config["heads"], probabilities[row],
                                              strict=True))
        return results

    def score(self, texts: Sequence[str]) -> list[SentenceScore]:
        return [
            SentenceScore(max(heads[name] for name in self.heads),
                          sexual=heads["sexual"] >= heads["profanity"])
            for heads in self.head_probabilities(texts)
        ]
