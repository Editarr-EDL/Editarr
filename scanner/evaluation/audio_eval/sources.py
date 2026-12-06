"""Resolve local film files and the ground-truth CSV directory, then write `films.json`.

The committed `films.json` names films only. Paths are machine-specific and resolve,
highest precedence first:

1. `films --film IMDB_ID=PATH` (repeatable; any film in `movies.csv`, which also adds
   films not in the list) and `films --ground-truth-dir DIR`;
2. a local JSON config: `films --local-config PATH`, else `<data root>/audio_films.local.json`
   with `{"ground_truth_dir": DIR, "films": {IMDB_ID: PATH}, "offsets": {IMDB_ID: SECONDS}}`;
3. `films --movies-dir DIR`: the first video file under DIR whose path names the film's
   title (and year, when the folder has one).
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from scanner.evaluation.folder_eval.film_sources import parse_film_options
from scanner.evaluation.folder_eval.paths import VIDEO_EXTENSIONS
from scanner.runtime.runtime_support import resolve_ffmpeg

from .ground_truth import film_events, read_movies
from .paths import AudioLayout, write_json

DEFAULT_FILMS_PATH = Path(__file__).with_name("films.json")
LOCAL_CONFIG_NAME = "audio_films.local.json"
_WORD = re.compile(r"[a-z0-9]+")
_STOP = {"the", "a", "an", "and", "of"}


class FilmSourceError(ValueError):
    """A film or the ground-truth directory is not configured or does not exist."""


@dataclass
class FilmSources:
    ground_truth_dir: Path
    files: dict[str, Path] = field(default_factory=dict)
    offsets: dict[str, float] = field(default_factory=dict)
    movies_dir: Path | None = None


def _words(text: str) -> list[str]:
    return [word for word in _WORD.findall(text.casefold().replace("&", " and ")) if word]


def find_in_movies_dir(movies_dir: Path, title: str, year: int | None) -> Path | None:
    """Return the video under `movies_dir` whose path best names `title` (and `year`)."""
    wanted = [word for word in _words(title) if word not in _STOP] or _words(title)
    best: tuple[int, Path] | None = None
    for path in sorted(movies_dir.rglob("*")):
        if path.suffix.lower() not in VIDEO_EXTENSIONS or not path.is_file():
            continue
        relative = path.relative_to(movies_dir).as_posix()
        if any(part.startswith(".") for part in relative.split("/")):
            continue
        words = set(_words(relative))
        if not all(word in words for word in wanted):
            continue
        years = {int(word) for word in words if len(word) == 4 and word.isdigit()}
        film_years = {value for value in years if 1900 <= value <= 2100}
        if year is not None and film_years and year not in film_years:
            continue
        # Prefer a path naming the year, then the shortest (least extra words) path.
        score = (0 if year in film_years else 1) * 1000 + len(words)
        if best is None or score < best[0]:
            best = (score, path)
    return best[1] if best else None


def _load_local(path: Path, required: bool) -> dict[str, Any]:
    if not path.is_file():
        if required:
            raise FilmSourceError(f"Local films config {path} does not exist")
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    base = path.resolve().parent

    def resolve(value: str) -> Path:
        candidate = Path(value).expanduser()
        return candidate if candidate.is_absolute() else base / candidate

    return {
        "ground_truth_dir": resolve(payload["ground_truth_dir"])
        if payload.get("ground_truth_dir")
        else None,
        "films": {key: resolve(value) for key, value in (payload.get("films") or {}).items()},
        "offsets": {key: float(value) for key, value in (payload.get("offsets") or {}).items()},
        "movies_dir": resolve(payload["movies_dir"]) if payload.get("movies_dir") else None,
    }


def resolve_sources(
    layout: AudioLayout,
    *,
    ground_truth_dir: Path | None = None,
    film_options: Iterable[str] = (),
    local_config: Path | None = None,
    movies_dir: Path | None = None,
) -> FilmSources:
    """Combine CLI values and the local config by the documented precedence."""
    config_path = local_config or layout.data_root / LOCAL_CONFIG_NAME
    local = _load_local(config_path, required=local_config is not None)
    chosen = ground_truth_dir or local.get("ground_truth_dir")
    if chosen is None:
        raise FilmSourceError(
            f"No ground-truth directory: pass --ground-truth-dir or set ground_truth_dir in "
            f"{config_path}"
        )
    if not (chosen / "movies.csv").is_file() or not (chosen / "tag_timestamps.csv").is_file():
        raise FilmSourceError(f"{chosen} needs movies.csv and tag_timestamps.csv")
    files = {**local.get("films", {}), **parse_film_options(film_options)}
    return FilmSources(
        ground_truth_dir=chosen,
        files=files,
        offsets=local.get("offsets", {}),
        movies_dir=movies_dir or local.get("movies_dir"),
    )


def probe_duration(path: Path) -> float | None:
    ffprobe = str(Path(resolve_ffmpeg()).with_name("ffprobe"))
    for command in (ffprobe, "ffprobe"):
        try:
            output = subprocess.run(
                [command, "-v", "error", "-show_entries", "format=duration", "-of", "json",
                 str(path)],
                capture_output=True, text=True, check=True, timeout=60,
            ).stdout
            return round(float(json.loads(output)["format"]["duration"]), 3)
        except (OSError, subprocess.SubprocessError, KeyError, ValueError):
            continue
    return None


def build_films(
    layout: AudioLayout,
    sources: FilmSources,
    *,
    films_path: Path = DEFAULT_FILMS_PATH,
    tags: list[str] | None = None,
    only: set[str] | None = None,
) -> dict[str, Any]:
    """Write `_results/audio/films.json`: each film's file, duration and tagged events."""
    listing = json.loads(films_path.read_text(encoding="utf-8"))
    tags = tags or listing["tags"]
    movies = read_movies(sources.ground_truth_dir)
    listed = {film["imdb_id"]: film for film in listing["films"]}
    for imdb_id in sources.files:
        if imdb_id not in listed:
            if imdb_id not in movies:
                raise FilmSourceError(f"--film {imdb_id}: not an IMDb id in movies.csv")
            movie = movies[imdb_id]
            listed[imdb_id] = {"title": movie["title_main"], "year": int(movie["year"]),
                               "imdb_id": imdb_id}
    films = []
    for imdb_id, film in listed.items():
        if only and imdb_id not in only:
            continue
        if imdb_id not in movies:
            raise FilmSourceError(f"{film['title']} ({imdb_id}) is not in movies.csv")
        path = sources.files.get(imdb_id)
        if path is None and sources.movies_dir is not None:
            path = find_in_movies_dir(sources.movies_dir, film["title"], film.get("year"))
        if path is None:
            raise FilmSourceError(
                f"{film['title']} ({imdb_id}): no file; pass --film {imdb_id}=PATH, "
                f"--movies-dir, or add it to {LOCAL_CONFIG_NAME}"
            )
        path = path.expanduser().resolve()
        if not path.is_file():
            raise FilmSourceError(f"{film['title']} ({imdb_id}): {path} is not a file")
        offset = float(sources.offsets.get(imdb_id, film.get("offset_s", 0.0)))
        events, context = film_events(sources.ground_truth_dir, imdb_id, tags, offset)
        films.append({
            **film,
            "path": str(path),
            "duration_s": probe_duration(path),
            "ground_truth_duration_s": float(movies[imdb_id].get("duration_sec") or 0) or None,
            "offset_s": offset,
            "events": events,
            "context_events": context,
        })
    payload = {
        "ground_truth_dir": str(sources.ground_truth_dir),
        "tags": tags,
        "films": films,
    }
    write_json(layout.films, payload)
    return payload
