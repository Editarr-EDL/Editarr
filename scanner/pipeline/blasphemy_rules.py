"""Python port of the NO BLASPHEMY matcher (MIT, github.com/thealialexander/blasphemy-filter).

Ported from `extension/matcher.js` at commit 959966444de1 for offline audio scans; see
docs/model-artifact-notices.md. The built-in phrases are stored as the upstream word
fingerprints (FNV-1a and DJB2 over UTF-16 code units), never as words. Matching walks a
trie of fingerprint sequences; lighter exclamations also need clause position,
punctuation or conversation context, and devotional context (prayer lead-ins, "please
help", "amen") suppresses them. `find_matches` returns character ranges like the
upstream `findMatches`. The extension's custom-phrase feature is not ported.

Upstream license (MIT):

Copyright (c) 2026 Ali Alexander

Permission is hereby granted, free of charge, to any person obtaining a copy of this
software and associated documentation files (the "Software"), to deal in the Software
without restriction, including without limitation the rights to use, copy, modify, merge,
publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons
to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or
substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED,
INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR
PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE
FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
DEALINGS IN THE SOFTWARE.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

UPSTREAM_COMMIT = "959966444de1d6b24fe16e2e3c6e076de4275779"


def fingerprint(word: str) -> int:
    """The upstream 53-bit word fingerprint."""
    normalized = unicodedata.normalize("NFKC", word).lower()
    normalized = "".join(c for c in normalized if unicodedata.category(c) != "Cf")
    normalized = normalized.replace("\u2019", "'").replace("\u2018", "'")
    fnv, djb = 0x811C9DC5, 0x1505
    data = normalized.encode("utf-16-le")
    for index in range(0, len(data), 2):
        unit = data[index] | data[index + 1] << 8
        fnv = ((fnv ^ unit) * 0x01000193) & 0xFFFFFFFF
        djb = ((djb * 33) & 0xFFFFFFFF) ^ unit
    return fnv * 0x200000 + (djb & 0x1FFFFF)


def _choices(*keys: int) -> list[list[int]]:
    return [[key] for key in keys]


def _words(*words: str) -> list[list[int]]:
    return _choices(*(fingerprint(word) for word in words))


GENERAL, PERSONAL, MESSIANIC, LORD = (
    0x90373DFA73C69, 0xA18A573A7B61F, 0x1097FFB0BC312, 0x1E864A1F4F25D0,
)
_OTHER_NAMES = _choices(0x5A10C6662F38F, 0x17841F91177532, 0x17EC2677AD9A2D)
_FATHER, _SON, _SPIRIT = 0x161FDC4C6B1129, 0x1C06C74F679077, 0x18C5FA3D0AA5E0
_GHOST, _HOLY, _TRINITY = 0xF08007A0536A2, 0x1758CBC5F13497, 0x12DC14DD8BE1C0
_ALMIGHTY, _HEAVENLY, _HEAVEN = 0x2348C52DBFE2E, 0x1BC666CDA85601, 0x19138C9C0D494
_CURSES = _choices(
    0x1B75F7A3AADBE3, 0x10FC3F173148DD, 0x1949EAAC915C82, 0x1B48CE87115D1E,
    0x1D8023A87CFDE3, 0x874E685465830, 0x10106F44CF949E,
)
_INTENSIFIERS = _choices(
    0x1127B9B6DAEE1E, 0xC79F49FF5C7F7, 0x17DEB2878DACA0, 0x57511F686AF9E,
    0x103A350C4E8E10, 0x1A43E1F458DF98, 0x19763AB473436, 0x110042DAA9A54F,
    0xF2179738838EE, 0x1B75F7A3AADBE3, 0x1949EAAC915C82, 0x18F74190C8640E,
    0x117EFCAAAA8359, 0x1CCEE9A94E687E,
)
_ATTACKS = _choices(0x1CCEE9A94E687E, 0x880B505EB2095, 0x11A8083EAF1717)
_INSULTS = _choices(
    0x12549FF21C75EA, 0x102C042E0F7136, 0x14EB33ED0D5DBA, 0xD89FF9A082254,
    0xB341B57F49813, 0x5A04F4358761, 0x179BF7393F9169, 0x1FA885E405C7A6,
    0xF935CC7F0F4A9, 0x6F00D10C18448, 0xBECD2F7D3DBC2, 0xC983F91428342,
    0xAF095453665AB, 0x123710FA7D7311, 0x1B008412276839, 0x1FDB1606AF1B73,
    0x1F84E4907FA3EB, 0xFACFB36486B6A, 0x11CE918EBA793, 0x8490039630B13,
    0xB0A2B6A4FA49A, 0x42B012A8E146C, 0x13F368151B58CE, 0x188EB0A6CE95A8,
    0x120ECC89576080,
)
_STANDALONE = _choices(
    0x110042DAA9A54F, 0x731F328282331, 0xD250690083872, 0xF2179738838EE,
    0x1D440CD3290501, 0x18625023139AB0, 0x190A8BE67C4D53, 0x10314EA56F450F,
    0x182934EA5E4F5C, 0x328E383CCEEB2, 0x1585EA55475C20, 0x1F703935D2E026,
    0x16DD6978C7688A,
)
_PROFANE_EXCLAMATIONS = _choices(
    0x150ADD6679ABC3, 0x65F95CF6F1AAF, 0xADA8F0C4F2446, 0x171C29AD79A21B,
    0x1505C91879A9D3, 0x10480BCB30EFC5, 0x38E2EFCD15C88, 0x1CCEE9A94E687E,
    0x15BB7007A7397D, 0xB513125D5AAB0, 0x11C964D49599FE, 0x1B75F7A3AADBE3,
)
_MASKED_EXCLAMATIONS = frozenset({
    0x16DDC2C719A360, 0x70A39084E0A8A, 0x12DBE588D88AA2, 0x109DB8F059A33E,
    0x1D4A29AF0E0AD4, 0x17210B9B79A40B, 0x18BAF015ED18E1, 0x17CC7F76CD0F08,
    0x1FEC8C412D0F49, 0x1BBD24C26E60D7,
})
_MIDDLE_INITIAL, _THE, _OF = fingerprint("h"), fingerprint("the"), fingerprint("of")
_FULL_SON = [PERSONAL, MESSIANIC]
_NAMES = [
    *_choices(GENERAL, PERSONAL, MESSIANIC, LORD, _ALMIGHTY),
    *_OTHER_NAMES,
    _FULL_SON,
    [MESSIANIC, PERSONAL],
    [PERSONAL, _MIDDLE_INITIAL, MESSIANIC],
    [LORD, PERSONAL],
    [LORD, *_FULL_SON],
    [LORD, GENERAL],
    [GENERAL, _ALMIGHTY],
    [_ALMIGHTY, GENERAL],
    [_THE, LORD],
    [GENERAL, _THE, _FATHER],
    [GENERAL, _THE, _SON],
    [_FATHER, GENERAL],
    [_HEAVENLY, _FATHER],
    [_FATHER, fingerprint("in"), _HEAVEN],
    [_HOLY, _SPIRIT],
    [_HOLY, _GHOST],
    [_SPIRIT, _OF, GENERAL],
    [_HOLY, _TRINITY],
]
_EMPHASIS = [*_INTENSIFIERS, *([word[0], fingerprint("ass")] for word in _INTENSIFIERS)]
_INTERJECTIONS = _words("oh", "ohh", "ohhh")
_INTERJECTION_KEYS = frozenset(key for (key,) in _INTERJECTIONS)
_MILD_ADDRESS = _choices(GENERAL, LORD, _ALMIGHTY)

_PRAYER_CONTINUATION = re.compile(
    r"^(?:[\s,!.:;—–-]+|\Z)(?:(?:please\s+)?(?:hear|help|save|bless|forgive|guide|protect|"
    r"deliver|lead|teach|heal|strengthen|receive|comfort|grant|show|fill|renew|have mercy|"
    r"be with|be praised|come to|be glorified|come upon)\b|(?:i|we)\s+(?:pray|ask|thank|"
    r"trust|need|praise|believe|love|worship|repent|confess|adore|offer|seek|call upon|"
    r"give thanks|give you)\b|(?:in|by|through)\s+(?:your|thy)\b|(?:you|thou)\s+(?:are|art|"
    r"have|hast|alone)\b|is\s+(?:good|great|faithful|holy|love)\b|our\s+(?:father|creator|"
    r"savior|saviour)\b|amen\b)",
    re.IGNORECASE,
)
_PRAYER_LEAD_IN = re.compile(
    r"\b(?:prayed|praying|prayer|prays|we pray|i pray|supplication|invocation|hymn)\s*"
    r"(?:(?:to|and said|saying)\s*)?[:,“\"‘']*\s*\Z",
    re.IGNORECASE,
)
_CONVERSATION = re.compile(
    r"^\s*,\s*(?:what|why|how|no|yes|really|well|look|wow|man|dude|that|this|come on)\b",
    re.IGNORECASE,
)
_CLAUSE_START = re.compile(r"^[\s\"'“‘(\[{]*\Z")
_AFTER_CLAUSE_END = re.compile(r"[.!?;:—–]\s*[\"'“‘(\[{]*\s*\Z")
_EXCLAIMED = re.compile(r"^\s*!")


def _passes_context(condition: str, text: str, start: int, end: int) -> bool:
    if condition == "always":
        return True
    before = text[max(0, start - 100):start]
    after = text[end:end + 150]
    if _PRAYER_LEAD_IN.search(before) or _PRAYER_CONTINUATION.search(after):
        return False
    if condition == "interjection":
        return True
    starts_clause = (start == len(before) and bool(_CLAUSE_START.search(before))) or bool(
        _AFTER_CLAUSE_END.search(before))
    if condition == "clause":
        return starts_clause
    if condition == "address":
        return starts_clause and bool(_EXCLAIMED.search(after) or _CONVERSATION.search(after))
    return starts_clause and bool(_EXCLAIMED.search(after))


class _Node:
    __slots__ = ("conditions", "next")

    def __init__(self) -> None:
        self.next: dict[int, _Node] = {}
        self.conditions: list[str] = []


_ROOT = _Node()


def _add_rule(condition: str, *slots: Iterable[list[int]]) -> None:
    slots = [list(slot) for slot in slots]

    def insert(node: _Node, slot: int) -> None:
        if slot == len(slots):
            if condition not in node.conditions:
                node.conditions.append(condition)
            return
        for choice in slots[slot]:
            cursor = node
            for key in choice:
                cursor = cursor.next.setdefault(key, _Node())
            insert(cursor, slot + 1)

    insert(_ROOT, 0)


_ARTICLES = [[], *_words("a", "an", "just"), [fingerprint("such"), fingerprint("a")]]
_add_rule("always", _STANDALONE)
_add_rule("always", _NAMES, _CURSES)
_add_rule("always", _CURSES, _NAMES)
_add_rule("always", _ATTACKS, _NAMES)
_add_rule("always", _INTENSIFIERS, _NAMES)
_add_rule("always", _choices(PERSONAL), _EMPHASIS, _choices(MESSIANIC))
_add_rule("always", _choices(_HOLY), _EMPHASIS, _choices(_SPIRIT, _GHOST, _TRINITY))
_add_rule("always", _choices(_HOLY), [[], *_EMPHASIS],
          [*_PROFANE_EXCLAMATIONS, *_choices(*_MASKED_EXCLAMATIONS)])
_add_rule("always", _choices(GENERAL), _words("the"), _EMPHASIS, _choices(_FATHER, _SON))
_add_rule("always", _choices(_HEAVENLY), _EMPHASIS, _choices(_FATHER))
_add_rule("always", _NAMES, _words("is"), _ARTICLES, _INSULTS)
_add_rule("always", _NAMES, _words("'s"), [[], *_words("a", "an")], _INSULTS)
_add_rule("always", _words("for"), _NAMES, _words("'s"), _words("sake"))
_add_rule("always", _words("what", "why", "how"), _words("in"), _NAMES, _words("'s"),
          _words("name"))
_add_rule("always", _words("swear"), _words("to", "on"), _NAMES)
_add_rule("interjection", _INTERJECTIONS, [[], *_words("my")], [[], *_EMPHASIS], _NAMES)
_add_rule("clause", _words("good"), _MILD_ADDRESS)
_add_rule("address", _words("dear", "my"), _NAMES)
_add_rule("address", _NAMES)
_add_rule("exclamation", _words("by", "on"), _MILD_ADDRESS)
_add_rule("exclamation", _choices(LORD), [[fingerprint("have"), fingerprint("mercy")]])


def _word_char(char: str) -> bool:
    return char == "_" or unicodedata.category(char)[0] in "LMN"


def _word_continues(char: str) -> bool:
    return _word_char(char) or unicodedata.category(char) == "Cf"


def _gap_is(gap: str, allowed: Iterable[str]) -> bool:
    return all(char.isspace() or unicodedata.category(char) in allowed for char in gap)


def _masked_end(text: str, end: int) -> int | None:
    """End of a masking suffix such as `*` or `!x` starting at `end`, if any."""
    position = end
    while position < len(text):
        if text[position] == "*":
            position += 1
        elif text.startswith("\\*", position):
            position += 2
        else:
            break
    if position > end:
        while position < len(text) and _word_continues(text[position]):
            position += 1
        return position
    if end < len(text) and text[end] == "!" and end + 1 < len(text) and _word_continues(
            text[end + 1]):
        position = end + 1
        while position < len(text) and _word_continues(text[position]):
            position += 1
        return position
    return None


def _tokenize(text: str) -> list[tuple[int, int, int, bool]]:
    """`(start, end, key, joins_previous)` tokens, as upstream `tokenize`."""
    tokens: list[tuple[int, int, int, bool]] = []
    previous_end, previous_key, index = 0, None, 0
    while index < len(text):
        char = text[index]
        if _word_char(char):
            end = index + 1
            while end < len(text) and _word_continues(text[end]):
                end += 1
        elif (char in "'\u2019\u2018" and index + 1 < len(text) and text[index + 1] in "sS"
              and (index + 2 >= len(text) or not _word_char(text[index + 2]))):
            end = index + 2
        else:
            index += 1
            continue
        start, key = index, fingerprint(text[index:end])
        masked = _masked_end(text, end)
        if masked is not None:
            masked_key = fingerprint(text[start:masked].replace("\\*", "*"))
            if masked_key in _MASKED_EXCLAMATIONS:
                end, key = masked, masked_key
        gap = text[previous_end:start]
        joins = (
            _gap_is(gap, ("Cf", "Pd"))
            or (previous_key == _MIDDLE_INITIAL and gap.startswith(".")
                and _gap_is(gap[1:], ("Cf",)))
            or (previous_key in _INTERJECTION_KEYS and gap.count(",") == 1
                and _gap_is(gap.replace(",", "", 1), ("Cf",)))
        )
        tokens.append((start, end, key, joins))
        previous_end, previous_key, index = end, key, end
    return tokens


def find_matches(text: str) -> list[tuple[int, int]]:
    """Character ranges of irreverent religious expressions in `text`."""
    tokens = _tokenize(text)
    matches: list[tuple[int, int]] = []
    index = 0
    while index < len(tokens):
        start = tokens[index][0]
        if start > 0 and text[start - 1] in "@#/":
            index += 1
            continue
        cursor, last = _ROOT, index - 1
        for position in range(index, len(tokens)):
            _start, end, key, joins = tokens[position]
            if position > index and not joins:
                break
            cursor = cursor.next.get(key)
            if cursor is None:
                break
            if end < len(text) and text[end] in "/@":
                continue
            if any(_passes_context(condition, text, start, end)
                   for condition in cursor.conditions):
                last = position
        if last >= index:
            matches.append((start, tokens[last][1]))
            index = last
        index += 1
    return matches
