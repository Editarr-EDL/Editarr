"""Match model flags to tagged moments.

A tag at `start..end` (whole seconds on a coarse grid) becomes the window
`[start - tolerance, end + grid + tolerance]`. An event is caught when a sexual flag at or
above the threshold overlaps its window; a flag is matched when it overlaps any target
event's window. Unmatched flags that overlap another language or sexual tag are reported
as `near_other_tag`: the ground truth labels that moment, but not with a target tag.

When the targets include a broad language tag such as `profanity`, every language flag is
on target (`on_target_flags`), including Qwen's swearing or vulgarity findings. A
`blasphemy` target counts only blasphemy flags, and only they catch (or are matched by)
blasphemy events; they never catch sexual tags.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from typing import Any

SEXUAL_TAGS = frozenset({"sexual_reference", "sexually_suggestive"})
# Targets that only flags labelled with the same tag can match.
SPECIFIC_TAGS = frozenset({"blasphemy"})
DEFAULT_TOLERANCE_S = 3.0
DEFAULT_GRID_S = 6.0
SWEEP = tuple(round(value / 100, 2) for value in (*range(5, 100, 5), 99))


@dataclass(frozen=True)
class Window:
    start: float
    end: float

    def overlaps(self, start: float, end: float) -> bool:
        return start <= self.end and end >= self.start


def flag_tag(flag: dict[str, Any]) -> str | None:
    """The dataset tag a flag claims: its `tag`, or a Qwen `blasphemy: ...` label."""
    if flag.get("tag"):
        return flag["tag"]
    category = str(flag.get("label") or "").split(":", 1)[0].strip()
    return category if category in SPECIFIC_TAGS else None


def on_target_flags(flags: list[dict[str, Any]], tags: list[str]) -> list[dict[str, Any]]:
    """Mark the flags that count toward `tags` with `sexual: True`.

    Sexual targets keep each flag's own marking. A broad language target such as
    `profanity` counts every flag. Specific targets such as `blasphemy` count only flags
    with that tag (plus sexual flags when sexual tags are also targets); other labelled
    flags are kept as other-category evidence and unlabelled ones are dropped.
    """
    targets = set(tags)
    if targets <= SEXUAL_TAGS:
        return flags
    if not targets <= SEXUAL_TAGS | SPECIFIC_TAGS:
        return [flag if flag.get("sexual", True) else {**flag, "sexual": True} for flag in flags]
    sexual_targets = bool(targets & SEXUAL_TAGS)
    selected = []
    for flag in flags:
        on_target = flag_tag(flag) in targets or (
            sexual_targets and flag.get("sexual", True) and flag_tag(flag) is None)
        if on_target or flag.get("label"):
            selected.append({**flag, "sexual": on_target})
    return selected


def event_window(event: dict[str, Any], tolerance: float, grid: float) -> Window:
    return Window(event["start"] - tolerance, event["end"] + grid + tolerance)


def clip_film(film: dict[str, Any], until_s: float | None, tolerance: float,
              grid: float) -> dict[str, Any]:
    """The part of a film a model scored: tags whose window ends by `until_s`."""
    if until_s is None:
        return film
    inside = [event for event in film["events"]
              if event_window(event, tolerance, grid).end <= until_s]
    context = [event for event in film.get("context_events", []) if event["start"] < until_s]
    duration = min(film.get("duration_s") or until_s, until_s)
    return {**film, "events": inside, "context_events": context, "duration_s": duration}


def clip_flags(flags: list[dict[str, Any]], until_s: float | None) -> list[dict[str, Any]]:
    return flags if until_s is None else [flag for flag in flags if flag["start"] < until_s]


class FlagIndex:
    """Flags of one film sorted by start, for overlap queries against event windows."""

    def __init__(self, flags: list[dict[str, Any]]) -> None:
        self.flags = sorted(flags, key=lambda flag: flag["start"])
        self.starts = [flag["start"] for flag in self.flags]
        self.max_length = max((flag["end"] - flag["start"] for flag in self.flags), default=0.0)

    def overlapping(self, window: Window) -> list[dict[str, Any]]:
        first = bisect_left(self.starts, window.start - self.max_length)
        last = bisect_right(self.starts, window.end, lo=first)
        return [flag for flag in self.flags[first:last]
                if window.overlaps(flag["start"], flag["end"])]


def covered_seconds(events: list[dict[str, Any]], tolerance: float, grid: float,
                    duration: float | None) -> float:
    """Seconds of the film inside the union of the events' match windows."""
    spans = sorted((max(0.0, w.start), min(duration or w.end, w.end))
                   for w in _windows(events, tolerance, grid))
    total, current_start, current_end = 0.0, None, None
    for start, end in spans:
        if current_end is None or start > current_end:
            if current_end is not None:
                total += current_end - current_start
            current_start, current_end = start, end
        else:
            current_end = max(current_end, end)
    if current_end is not None:
        total += current_end - current_start
    return total


def _windows(events: list[dict[str, Any]], tolerance: float, grid: float) -> list[Window]:
    return [event_window(event, tolerance, grid) for event in events]


def _overlaps_any(flag: dict[str, Any], windows: list[Window]) -> bool:
    return any(window.overlaps(flag["start"], flag["end"]) for window in windows)


def can_match(flag: dict[str, Any], event_tag: str) -> bool:
    """Whether `flag` may catch an event tagged `event_tag`.

    A specific tag such as `blasphemy` is caught only by flags claiming it, and flags
    claiming a specific tag do not catch sexual tags.
    """
    if event_tag in SPECIFIC_TAGS:
        return flag_tag(flag) == event_tag
    if event_tag in SEXUAL_TAGS:
        return flag_tag(flag) not in SPECIFIC_TAGS
    return True


def score_film(
    film: dict[str, Any], flags: list[dict[str, Any]], *, threshold: float,
    tolerance: float = DEFAULT_TOLERANCE_S, grid: float = DEFAULT_GRID_S,
) -> dict[str, Any]:
    """Per-event best evidence plus counts of matched and unmatched flags at `threshold`."""
    sexual = FlagIndex([flag for flag in flags if flag.get("sexual", True)])
    other = FlagIndex([flag for flag in flags if not flag.get("sexual", True)])
    events = []
    for event in film["events"]:
        window = event_window(event, tolerance, grid)
        nearby = [flag for flag in sexual.overlapping(window) if can_match(flag, event["tag"])]
        best = max(nearby, key=lambda flag: flag["score"], default=None)
        alternative = next(iter(other.overlapping(window)), None)
        events.append({
            "id": event["id"],
            "score": None if best is None else best["score"],
            "caught": best is not None and best["score"] >= threshold,
            "evidence": None if best is None else {
                "start": best["start"], "end": best["end"], "text": best["text"][:300],
                **({"label": best["label"]} if best.get("label") else {}),
            },
            "other": None if alternative is None else alternative.get("label"),
        })
    target = [(event["tag"], event_window(event, tolerance, grid)) for event in film["events"]]
    context = _windows(film.get("context_events", []), tolerance, grid)
    unmatched = []
    matched = 0
    flagged = [flag for flag in sexual.flags if flag["score"] >= threshold]
    for flag in flagged:
        if any(can_match(flag, tag) and window.overlaps(flag["start"], flag["end"])
               for tag, window in target):
            matched += 1
        else:
            unmatched.append({**flag, "near_other_tag": _overlaps_any(flag, context)})
    return {"events": events, "flags": len(flagged), "matched": matched, "unmatched": unmatched}


def sweep(
    films: list[dict[str, Any]], flags_by_film: dict[str, list[dict[str, Any]]],
    thresholds: tuple[float, ...], tags: list[str], *, tolerance: float, grid: float,
) -> list[dict[str, Any]]:
    """Recall per tag, precision and flag counts at each threshold."""
    points = []
    for threshold in thresholds:
        totals = {tag: [0, 0] for tag in tags}
        flags = matched = any_category = 0
        chance = 0.0
        for film in films:
            film_flags = flags_by_film.get(film["imdb_id"], [])
            scored = score_film(film, film_flags, threshold=threshold, tolerance=tolerance,
                                grid=grid)
            flags += scored["flags"]
            matched += scored["matched"]
            chance += chance_caught(film, film_flags, threshold, tolerance, grid)
            for event, result in zip(film["events"], scored["events"], strict=True):
                totals[event["tag"]][0] += result["caught"]
                totals[event["tag"]][1] += 1
                any_category += result["caught"] or result["other"] is not None
        point = metrics(threshold, totals, flags, matched, chance)
        point["recall_any_category"] = (
            round(any_category / point["events"], 4) if point["events"] else None)
        points.append(point)
    return points


def chance_caught(
    film: dict[str, Any], flags: list[dict[str, Any]], threshold: float, tolerance: float,
    grid: float,
) -> float:
    """Expected events caught if the film's flags at `threshold` were placed at random.

    A flag of length `f` lands in a window of length `w` with probability
    `(w + f) / duration`, so an event survives `n` independent flags with probability
    `(1 - p) ** n`.
    """
    duration = film.get("duration_s") or 0.0
    chosen = [flag for flag in flags if flag.get("sexual", True) and flag["score"] >= threshold]
    if not duration or not chosen:
        return 0.0
    length = sum(flag["end"] - flag["start"] for flag in chosen) / len(chosen)
    expected = 0.0
    for event in film["events"]:
        window = event_window(event, tolerance, grid)
        probability = min(1.0, (window.end - window.start + length) / duration)
        expected += 1 - (1 - probability) ** len(chosen)
    return expected


def metrics(threshold: float, totals: dict[str, list[int]], flags: int, matched: int,
            chance: float = 0.0) -> dict:
    caught = sum(value[0] for value in totals.values())
    total = sum(value[1] for value in totals.values())
    recall = caught / total if total else None
    precision = matched / flags if flags else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision and recall else 0.0)
    return {
        "threshold": threshold,
        "recall": None if recall is None else round(recall, 4),
        "caught": caught,
        "events": total,
        "chance_recall": round(chance / total, 4) if total else None,
        "recall_by_tag": {
            tag: {"caught": value[0], "events": value[1],
                  "recall": round(value[0] / value[1], 4) if value[1] else None}
            for tag, value in totals.items()
        },
        "flags": flags,
        "matched_flags": matched,
        "precision": None if precision is None else round(precision, 4),
        "f1": round(f1, 4),
    }
