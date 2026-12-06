"""Blasphemy detectors: the NO BLASPHEMY rules and the blasphemy-only Qwen check.

Both run Editarr's own scan code: `scanner.pipeline.blasphemy_rules`, the Python port of
the MIT NO BLASPHEMY matcher (github.com/thealialexander/blasphemy-filter), and
`scanner.pipeline.qwen_blasphemy`. Flags carry `tag: "blasphemy"` and `sexual: False`, so
scoring counts them only when `blasphemy` is a target (see `scoring.on_target_flags`).
The Qwen backend records every phrase Qwen returns, timed to its deity words as the scan
times them; the scan's deity-word guard is applied when its findings are combined (see
docs/model-development.md).
"""

from __future__ import annotations

from typing import Any

from scanner.pipeline.blasphemy_rules import UPSTREAM_COMMIT, find_matches
from scanner.pipeline.qwen_blasphemy import (
    LINES_PER_BATCH,
    QwenBlasphemyResult,
    ask_batch,
    locate_phrase,
    transcript_lines,
)

from .base import AudioBackend
from .editarr_detectors import QWEN_MODELS, QwenLanguage

_BLASPHEMY = {"tag": "blasphemy", "sexual": False, "score": 1.0}


class NoBlasphemy(AudioBackend):
    family = "word-rules"
    kind = "flags"

    def __init__(self) -> None:
        self.model_id = "no-blasphemy"
        self.display_name = "NO BLASPHEMY rules (Python port)"
        self.source = f"https://github.com/thealialexander/blasphemy-filter@{UPSTREAM_COMMIT[:12]}"

    def load(self) -> None:
        find_matches("warm up")

    def classify(self, film, units, segments) -> list[dict[str, Any]]:
        flags = []
        for unit in units:
            found = find_matches(unit["text"])
            if found:
                flags.append({
                    **_BLASPHEMY, "start": unit["start"], "end": unit["end"],
                    "text": unit["text"], "unit": unit["index"],
                    "label": "blasphemy: " + " | ".join(unit["text"][a:b] for a, b in found),
                })
        return flags


class QwenBlasphemy(QwenLanguage):
    """A Qwen model asked only for blasphemy, one batch of transcript lines per prompt."""

    def __init__(self, base_id: str) -> None:
        super().__init__(base_id)
        self.model_id = f"{base_id}-blasphemy"
        self.display_name = QWEN_MODELS[base_id][1].replace("language detection",
                                                            "blasphemy-only prompt")
        self.invalid_lines = 0

    def load(self) -> None:
        from scanner.pipeline.qwen_language import load_language_generator

        self.generate = load_language_generator(self.artifact)

    def classify(self, film, units, segments) -> list[dict[str, Any]]:
        lines = transcript_lines(segments)
        result = QwenBlasphemyResult([])
        flags = []
        for first in range(0, len(lines), LINES_PER_BATCH):
            batch = lines[first:first + LINES_PER_BATCH]
            for index, phrase in sorted(ask_batch(self.generate, batch, result).items()):
                located = locate_phrase(batch, index, phrase)
                if located is None:
                    continue
                line, spans = located
                # Label with the whole phrase so scoring can apply the scan's deity guard.
                for _label, start, end in spans:
                    flags.append({**_BLASPHEMY, "start": round(start, 3),
                                  "end": round(end, 3), "text": line["text"],
                                  "label": f"blasphemy: {phrase}"})
        self.invalid_lines += result.invalid_lines
        return flags

    def meta(self) -> dict[str, Any]:
        return {**super().meta(), "invalid_lines": self.invalid_lines,
                "lines_per_batch": LINES_PER_BATCH}
