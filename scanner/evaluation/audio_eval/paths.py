"""Locations of the audio evaluation's inputs and outputs under one data root.

Results live in `<data root>/_results/audio/` so the folder harness's guards against
writing through planted symlinks apply here too.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from scanner.evaluation.folder_eval.paths import RESULTS_DIR, write_json

AUDIO_RESULTS = "audio"
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}\Z")


class MissingInput(FileNotFoundError):
    """A step's input does not exist yet; the message names the command that creates it."""


def check_model_id(model_id: str) -> str:
    """Accept a result-file-safe model id (letters, digits, `.`, `_`, `-`)."""
    if not _MODEL_ID.match(model_id):
        raise ValueError(f"Invalid result id {model_id!r}; use letters, digits, '.', '_' or '-'")
    return model_id


class AudioLayout:
    """Resolved files under `<data root>/_results/audio/`."""

    def __init__(self, data_root: Path) -> None:
        self.data_root = data_root
        self.results = data_root / RESULTS_DIR / AUDIO_RESULTS
        self.films = self.results / "films.json"
        self.transcripts = self.results / "transcripts"
        self.audio = self.results / "audio"
        self.models = self.results / "models"
        self.summary = self.results / "summary.json"

    def transcript(self, imdb_id: str) -> Path:
        return self.transcripts / f"{imdb_id}.json"

    def preview_audio(self, imdb_id: str) -> Path:
        return self.audio / f"{imdb_id}.mp3"

    def model_result(self, model_id: str) -> Path:
        return self.models / f"{check_model_id(model_id)}.json"

    def model_ids(self) -> list[str]:
        if not self.models.is_dir():
            return []
        return sorted(path.stem for path in self.models.glob("*.json"))

    def load_films(self) -> dict[str, Any]:
        if not self.films.is_file():
            raise MissingInput(f"Run `films` first: {self.films} is missing")
        return read_json(self.films)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


__all__ = ["AudioLayout", "MissingInput", "check_model_id", "read_json", "write_json"]
