"""Combine sentence-level model results into ensembles and search for the best ones.

Every sentence classifier and profanity filter flags the same transcript units (`unit`
indexes), so an ensemble is a rule over units: a unit is flagged when at least
`min_votes` of the chosen models flag it, each at its own threshold. `search` scores every
subset, threshold choice and vote count against the target tags; `write_ensemble` saves
one rule as a model result so the viewer shows it beside the single models. Models
without unit flags (Qwen) and partial runs (`--max-minutes`) cannot be combined.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.sparse import csr_matrix

from scanner.pipeline.audio_units import transcript_units

from .paths import AudioLayout, check_model_id, read_json, write_json
from .scoring import DEFAULT_GRID_S, DEFAULT_TOLERANCE_S, event_window

SCORE_THRESHOLDS = (0.1, 0.3, 0.5, 0.7, 0.9)


@dataclass(frozen=True)
class Member:
    model_id: str
    threshold: float

    def label(self) -> str:
        return self.model_id if self.threshold == 0.5 else f"{self.model_id}@{self.threshold:g}"


def parse_members(text: str) -> list[Member]:
    """`a,b@0.7` → members; a missing threshold means 0.5."""
    members = []
    for part in (item.strip() for item in text.split(",")):
        if part:
            model_id, _, threshold = part.partition("@")
            members.append(Member(check_model_id(model_id), float(threshold or 0.5)))
    return members


class UnitTable:
    """All films' units concatenated, with each model's per-unit score and event overlaps."""

    def __init__(self, layout: AudioLayout, model_ids: list[str], *,
                 tolerance: float = DEFAULT_TOLERANCE_S, grid: float = DEFAULT_GRID_S) -> None:
        payload = layout.load_films()
        self.tags = payload["tags"]
        results = {model_id: read_json(layout.model_result(model_id)) for model_id in model_ids}
        configs = {model_id: result.get("unit_config") for model_id, result in results.items()}
        if len({repr(config) for config in configs.values()}) > 1:
            details = ", ".join(f"{model_id} {config}" for model_id, config in configs.items())
            raise ValueError("Ensemble members were run with different unit settings "
                             f"(--max-words, --merge-seconds); rerun them alike: {details}")
        config = next(iter(configs.values()), None)
        self.kinds = {model_id: result.get("kind") for model_id, result in results.items()}
        self.results = results
        rows: list[tuple[str, int, dict]] = []
        event_units: list[list[int]] = []
        self.event_tags: list[str] = []
        target, near_other = [], []
        self.hours = 0.0
        for film in payload["films"]:
            imdb_id = film["imdb_id"]
            if not all(imdb_id in result["films"] for result in results.values()):
                continue
            if any(result["films"][imdb_id].get("until_s") for result in results.values()):
                raise ValueError("Ensembles need full-film results; rerun without --max-minutes")
            transcript = read_json(layout.transcript(imdb_id))
            units = transcript_units(transcript["segments"], max_words=config["max_words"],
                                     merge_s=config["merge_s"])
            offset = len(rows)
            rows.extend((imdb_id, unit["index"], unit) for unit in units)
            windows = [event_window(event, tolerance, grid) for event in film["events"]]
            others = [event_window(event, tolerance, grid) for event in film["context_events"]]
            for unit in units:
                target.append(any(w.overlaps(unit["start"], unit["end"]) for w in windows))
                near_other.append(any(w.overlaps(unit["start"], unit["end"]) for w in others))
            for event, window in zip(film["events"], windows, strict=True):
                event_units.append([offset + unit["index"] for unit in units
                                    if window.overlaps(unit["start"], unit["end"])])
                self.event_tags.append(event["tag"])
            self.hours += (film.get("duration_s") or 0) / 3600
        self.rows = rows
        pairs = [(event, unit) for event, units in enumerate(event_units) for unit in units]
        self.events_by_unit = csr_matrix(
            (np.ones(len(pairs), dtype=np.int32),
             ([event for event, _ in pairs], [unit for _, unit in pairs])),
            shape=(len(event_units), len(rows)))
        self.tag_masks = {tag: np.array([event_tag == tag for event_tag in self.event_tags])
                          for tag in self.tags}
        self.target = np.array(target, dtype=bool)
        self.near_other = np.array(near_other, dtype=bool)
        self.event_units = event_units
        index = {(imdb_id, unit_index): row for row, (imdb_id, unit_index, _) in enumerate(rows)}
        self.scores = {}
        for model_id, result in results.items():
            scores = np.zeros(len(rows), dtype=np.float32)
            for imdb_id, film_result in result["films"].items():
                for flag in film_result["flags"]:
                    row = index.get((imdb_id, flag.get("unit")))
                    if row is not None:
                        scores[row] = max(scores[row], flag["score"])
            self.scores[model_id] = scores

    def fired(self, members: list[Member], min_votes: int) -> np.ndarray:
        votes = sum((self.scores[m.model_id] >= m.threshold).astype(np.int8) for m in members)
        return votes >= min_votes

    def evaluate(self, fired: np.ndarray) -> dict[str, Any]:
        caught = (self.events_by_unit @ fired.astype(np.int32)) > 0
        flags = int(fired.sum())
        matched = int((fired & self.target).sum())
        false = flags - matched
        recall_by_tag = {}
        for tag, mask in self.tag_masks.items():
            recall_by_tag[tag] = round(float(caught[mask].mean()), 4) if mask.any() else None
        recall = float(caught.mean()) if len(caught) else 0.0
        precision = matched / flags if flags else 0.0
        return {
            "recall": round(recall, 4),
            "recall_by_tag": recall_by_tag,
            "flags": flags,
            "false_flags": false,
            "false_near_other_tag": int((fired & ~self.target & self.near_other).sum()),
            "false_per_hour": round(false / self.hours, 1) if self.hours else None,
            "precision": round(precision, 4),
            "f1": round(2 * precision * recall / (precision + recall), 4)
            if precision + recall else 0.0,
        }

    def cost_s(self, members: list[Member]) -> float:
        """Classification seconds for all films (each model loaded and run once)."""
        model_ids = {member.model_id for member in members}
        return round(sum(
            (self.results[m]["run"].get("load_s") or 0)
            + sum(film["inference_s"] for film in self.results[m]["films"].values())
            for m in model_ids), 2)


def _threshold_options(table: UnitTable, model_id: str) -> tuple[float, ...]:
    return SCORE_THRESHOLDS if table.kinds[model_id] == "scores" else (0.5,)


def search(table: UnitTable, model_ids: list[str]) -> list[dict[str, Any]]:
    """Score every subset × threshold choice × vote count; return all rules, best F1 first."""
    rules = []
    for size in range(1, len(model_ids) + 1):
        for subset in itertools.combinations(model_ids, size):
            options = [_threshold_options(table, model_id) for model_id in subset]
            for thresholds in itertools.product(*options):
                members = [Member(m, t) for m, t in zip(subset, thresholds, strict=True)]
                for min_votes in range(1, size + 1):
                    result = table.evaluate(table.fired(members, min_votes))
                    rules.append({"members": [m.label() for m in members],
                                  "min_votes": min_votes, "cost_s": table.cost_s(members),
                                  **result})
    rules.sort(key=lambda rule: (-rule["f1"], -rule["recall"]))
    return rules


def pareto(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rules no other rule beats on both recall and false flags, by increasing recall."""
    frontier, best_false = [], float("inf")
    for rule in sorted(rules, key=lambda r: (-r["recall"], r["false_flags"], r["cost_s"])):
        if rule["false_flags"] < best_false:
            frontier.append(rule)
            best_false = rule["false_flags"]
    return sorted(frontier, key=lambda rule: rule["recall"])


def write_ensemble(layout: AudioLayout, table: UnitTable, members: list[Member], min_votes: int,
                   model_id: str | None = None) -> dict[str, Any]:
    """Save an ensemble as `models/<id>.json` so `summarize` and the viewer include it."""
    fired = table.fired(members, min_votes)
    labels = [member.label() for member in members]
    model_id = check_model_id(model_id or f"ens-{min_votes}of{len(members)}-" + "-".join(
        member.model_id.split("-")[0] for member in members))[:100]
    films: dict[str, Any] = {}
    for row, (imdb_id, _, unit) in enumerate(table.rows):
        film = films.setdefault(imdb_id, {"flags": []})
        if fired[row]:
            voters = [m.label() for m in members
                      if table.scores[m.model_id][row] >= m.threshold]
            film["flags"].append({"start": unit["start"], "end": unit["end"], "score": 1.0,
                                  "text": unit["text"], "unit": unit["index"], "sexual": True,
                                  "label": f"{len(voters)} votes: {', '.join(voters)}"})
    component_runs = [table.results[m.model_id] for m in members]
    for imdb_id, film in films.items():
        first = component_runs[0]["films"][imdb_id]
        film.update({
            "transcriber_revision": first.get("transcriber_revision"),
            "transcript_digest": first.get("transcript_digest"),
            "inference_s": round(sum(r["films"][imdb_id]["inference_s"]
                                     for r in {id(r): r for r in component_runs}.values()), 3),
            "audio_s": first.get("audio_s"), "units": first.get("units"), "until_s": None,
        })
    runs = [r["run"] for r in {id(r): r for r in component_runs}.values()]
    baseline = min((run.get("baseline_footprint_mb") or 0) for run in runs)
    cpu = sum((run.get("cpu_user_s") or 0) + (run.get("cpu_system_s") or 0) for run in runs)
    wall = sum(run.get("wall_s") or 0 for run in runs)
    payload = {
        "model_id": model_id,
        "display_name": f"Ensemble: {min_votes} of {len(members)} ({', '.join(labels)})",
        "family": "ensemble",
        "kind": "flags",
        "source": "ensemble",
        "threshold": 0.5,
        "device": "+".join(sorted({r.get("device") or "cpu" for r in component_runs})),
        "members": labels,
        "min_votes": min_votes,
        "unit_config": component_runs[0]["unit_config"],
        "run": {
            "load_s": round(sum(run.get("load_s") or 0 for run in runs), 2),
            # Loaded together, the members' own memory adds up on the shared baseline.
            "baseline_footprint_mb": baseline,
            "peak_footprint_mb": round(baseline + sum(
                (run.get("peak_footprint_mb") or 0) - (run.get("baseline_footprint_mb") or 0)
                for run in runs), 1),
            "peak_rss_mb": round(sum(run.get("peak_rss_mb") or 0 for run in runs), 1),
            "accelerator_peak_mb": max((run.get("accelerator_peak_mb") or 0 for run in runs),
                                       default=None) or None,
            "cpu_user_s": round(sum(run.get("cpu_user_s") or 0 for run in runs), 2),
            "cpu_system_s": round(sum(run.get("cpu_system_s") or 0 for run in runs), 2),
            "wall_s": round(wall, 2),
            "avg_cpu_cores": round(cpu / wall, 2) if wall else None,
        },
        "films": films,
    }
    write_json(layout.model_result(model_id), payload)
    return payload
