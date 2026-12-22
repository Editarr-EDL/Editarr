"""Show reviewers the target dialogue heard around each proposed cue time."""

import re
from bisect import bisect_left, bisect_right
from collections.abc import Sequence

from .model_version_reuse import VersionReuseDialogue
from .version_alignment import TimedWord

_CONTEXT_SECONDS = 2.0
_CONTEXT_WORDS = 12
_MATCHED_WORDS = 30
_WORD = re.compile(r"[^\W_]+")


def original_excerpt(text: str | None, label: str | None, limit: int) -> str | None:
    """Shorten saved dialogue to `limit` characters, keeping the flagged phrase in view."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text or None
    words = _WORD.findall(label or "")
    found = (
        re.search(
            r"(?<![^\W_])" + r"[\W_]+".join(map(re.escape, words)) + r"(?![^\W_])",
            text,
            re.IGNORECASE,
        )
        if words
        else None
    )
    start = 0
    if found and found.end() > limit - 1:
        centered = found.start() - (limit - 2 - len(found[0])) // 2
        start = max(0, min(centered, len(text) - (limit - 1)))
    size = limit - (1 if start else 0)
    if start + size < len(text):
        size -= 1
    end = start + size
    return f"{'…' if start else ''}{text[start:end]}{'…' if end < len(text) else ''}"


def _join(words: Sequence[TimedWord]) -> str:
    return " ".join(word.display or word.text for word in words)


class DialogueIndex:
    """Find transcript words near a time range in timed-transcript order."""

    def __init__(self, words: Sequence[TimedWord]):
        self._words = words
        self._starts = [word.start for word in words]

    def around(self, start: float, end: float | None) -> VersionReuseDialogue | None:
        """Split nearby words into those before, within and after a cue."""
        end = start if end is None or end < start else end
        low = bisect_left(self._starts, start - _CONTEXT_SECONDS)
        high = bisect_right(self._starts, end + _CONTEXT_SECONDS)
        before, matched, after = [], [], []
        for word in self._words[low:high]:
            if word.end > start and (word.start < end or word.start <= start == end):
                matched.append(word)
            elif word.start < start:
                before.append(word)
            else:
                after.append(word)
        if not (before or matched or after):
            return None
        return VersionReuseDialogue(
            before=_join(before[-_CONTEXT_WORDS:]),
            matched=_join(matched[:_MATCHED_WORDS]),
            after=_join(after[:_CONTEXT_WORDS]),
        )
