"""Load and validate the authored MTS credits evaluation corpus."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from .credits_detector import ChapterMarker, FrameObservation

CORPUS_VERSION = "mts-credits-evaluation-v1"
REQUIRED_TAGS = frozenset(
    {
        "scrolling",
        "static_cards",
        "moving_imagery",
        "post_credits",
        "credible_chapter",
        "missing_chapters",
        "misleading_chapter",
        "no_credits",
        "non_english",
        "black_frames",
        "ambiguous",
    }
)


@dataclass(frozen=True)
class CreditsEvaluationCase:
    case_id: str
    source: str
    duration_seconds: float
    expected_boundary_seconds: float | None
    tolerance_seconds: float
    tags: tuple[str, ...]
    chapters: tuple[ChapterMarker, ...]
    observations: tuple[FrameObservation, ...]
    scene_boundaries: tuple[float, ...]


@dataclass(frozen=True)
class CreditsEvaluationCorpus:
    version: str
    license: str
    source: str
    cases: tuple[CreditsEvaluationCase, ...]


def _number(value: object, *, field: str, minimum: float = 0.0) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < minimum
    ):
        raise ValueError(f"Credits corpus {field} must be finite and at least {minimum}")
    return float(value)


def _load_case(payload: object, index: int) -> CreditsEvaluationCase:
    """Load and validate one credits evaluation case from its fixture directory."""
    fields = {
        "id",
        "source",
        "duration_seconds",
        "expected_boundary_seconds",
        "tolerance_seconds",
        "tags",
        "chapters",
        "observations",
        "scene_boundaries",
    }
    if not isinstance(payload, dict) or set(payload) != fields:
        raise ValueError(f"Credits corpus case {index} has an invalid schema")
    case_id = payload["id"]
    source = payload["source"]
    tags = payload["tags"]
    if not isinstance(case_id, str) or not case_id.strip():
        raise ValueError(f"Credits corpus case {index} needs an id")
    if not isinstance(source, str) or not source.strip():
        raise ValueError(f"Credits corpus case {index} needs a source")
    if not isinstance(tags, list) or not tags or not all(isinstance(tag, str) for tag in tags):
        raise ValueError(f"Credits corpus case {index} needs tags")
    duration = _number(payload["duration_seconds"], field="duration", minimum=0.001)
    tolerance = _number(payload["tolerance_seconds"], field="tolerance")
    expected_raw = payload["expected_boundary_seconds"]
    expected = (
        None
        if expected_raw is None
        else _number(expected_raw, field="expected boundary")
    )
    if expected is not None and expected > duration:
        raise ValueError(f"Credits corpus case {index} boundary exceeds duration")
    try:
        chapters = tuple(ChapterMarker(**item) for item in payload["chapters"])
        observations = tuple(FrameObservation(**item) for item in payload["observations"])
        scenes = tuple(float(value) for value in payload["scene_boundaries"])
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Credits corpus case {index} has invalid evidence") from exc
    timestamps = (
        [item.start_seconds for item in chapters]
        + [item.timestamp_seconds for item in observations]
        + list(scenes)
    )
    if any(not math.isfinite(value) or not 0 <= value <= duration for value in timestamps):
        raise ValueError(f"Credits corpus case {index} evidence exceeds duration")
    return CreditsEvaluationCase(
        case_id=case_id.strip(),
        source=source.strip(),
        duration_seconds=duration,
        expected_boundary_seconds=expected,
        tolerance_seconds=tolerance,
        tags=tuple(tags),
        chapters=chapters,
        observations=observations,
        scene_boundaries=scenes,
    )


def load_credits_evaluation_corpus(path: Path) -> CreditsEvaluationCorpus:
    """Load and validate the bounded legal credits corpus."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read credits corpus: {path}") from exc
    if not isinstance(payload, dict) or set(payload) != {
        "version",
        "license",
        "source",
        "cases",
    }:
        raise ValueError("Credits corpus has an invalid top-level schema")
    if payload["version"] != CORPUS_VERSION:
        raise ValueError("Unsupported credits corpus version")
    if payload["license"] != "CC0-1.0" or not isinstance(payload["source"], str):
        raise ValueError("Credits corpus must declare its legal source")
    raw_cases = payload["cases"]
    if not isinstance(raw_cases, list) or not raw_cases or len(raw_cases) > 1_000:
        raise ValueError("Credits corpus must contain 1 to 1000 cases")
    cases = tuple(_load_case(item, index) for index, item in enumerate(raw_cases, start=1))
    case_ids = [case.case_id for case in cases]
    if len(case_ids) != len(set(case_ids)):
        raise ValueError("Credits corpus case ids must be unique")
    represented_tags = {tag for case in cases for tag in case.tags}
    if missing := REQUIRED_TAGS - represented_tags:
        raise ValueError(f"Credits corpus is missing required tags: {', '.join(sorted(missing))}")
    return CreditsEvaluationCorpus(
        version=payload["version"],
        license=payload["license"],
        source=payload["source"],
        cases=cases,
    )

