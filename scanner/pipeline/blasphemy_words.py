"""Deity words: the part of a blasphemous phrase that a blasphemy finding covers.

A detector may find a longer phrase ("Oh, my God", or a whole line from Qwen); the
finding is narrowed to its deity words, keeping a name together across one word
("Jesus H. Christ"). Profanity findings that name a deity are left to the blasphemy
detectors only when nothing but deity words and filler remains in them, so "god damn it"
still flags "damn" as profanity.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

DEITY_WORD = re.compile(r"\b(?:god|gods|godd?amn\w*|jesus|christ|lord|almighty|holy)\b",
                        re.IGNORECASE)
_DEITY_TOKEN = re.compile(r"(?:god|gods|godd?amn\w*|jesus|christ|lord|almighty|holy)(?:'s)?",
                          re.IGNORECASE)
_EDGE = re.compile(r"^\W+|\W+$")
_FILLER = frozenset({"oh", "ohh", "my", "dear", "good", "for", "sake", "the", "in", "name",
                     "what", "why", "how", "swear", "to", "on", "a", "an", "is", "s", "by",
                     "thank", "thanks", "father", "son", "spirit", "ghost", "h"})

TimedWord = tuple[str, float, float]


def _token(text: str) -> str:
    return _EDGE.sub("", text.replace("\u2019", "'").replace("\u2018", "'")).casefold()


def is_deity_token(text: str) -> bool:
    return bool(_DEITY_TOKEN.fullmatch(_token(text)))


def deity_spans(words: Sequence[TimedWord]) -> list[tuple[str, float, float]]:
    """`(label, start, end)` for each run of deity words (one-word gaps join a name)."""
    indexes = [index for index, (text, _start, _end) in enumerate(words) if is_deity_token(text)]
    runs: list[list[int]] = []
    for index in indexes:
        if runs and index - runs[-1][-1] <= 2:
            runs[-1].append(index)
        else:
            runs.append([index])
    spans = []
    for run in runs:
        chosen = words[run[0]:run[-1] + 1]
        label = " ".join(_token(text) for text, _start, _end in chosen if _token(text))
        spans.append((label, chosen[0][1], chosen[-1][2]))
    return spans


def only_deity_words(label: str) -> bool:
    """Whether `label` has a deity word and nothing else but filler."""
    tokens = [_token(token) for token in label.split()]
    tokens = [token for token in tokens if token]
    return any(is_deity_token(token) for token in tokens) and all(
        is_deity_token(token) or token in _FILLER for token in tokens)
