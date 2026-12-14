"""Extract each film's audio once, transcribe it with an Editarr backend, and keep a preview.

The transcript (`transcripts/<imdb id>.json`) is shared by every model so they differ only
in classification. Its times are on the film's playback timeline. A small MP3 preview
(`audio/<imdb id>.mp3`) lets the viewer play each tagged moment; it starts at the track's
first sample, so the viewer subtracts the transcript's `playback_offset_s` to seek it. The
full-rate WAV used for transcription is temporary. MP3 is used because every browser,
including Chromium builds without proprietary codecs, can play it.
"""

from __future__ import annotations

import logging
import os
import subprocess
import time
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from scanner.evaluation.folder_eval.paths import ensure_results_destination
from scanner.pipeline.apple_speech import speech_locale, transcript_revision
from scanner.pipeline.audio import extract_audio, resolve_audio_model_name
from scanner.pipeline.audio_timing import audio_playback_offset
from scanner.pipeline.audio_tracks import AudioTrackSelection, probe_audio_tracks
from scanner.pipeline.audio_transcription import (
    _transcribe_serialized,
    _transcribe_with_resumable_chunks,
)
from scanner.runtime.runtime_support import resolve_ffmpeg
from scanner.settings.capabilities import APPLE_SPEECH_MODEL

from .paths import AudioLayout, read_json, write_json

log = logging.getLogger(__name__)
DEFAULT_TRANSCRIBER = APPLE_SPEECH_MODEL
PREVIEW_BITRATE = "48k"


def choose_audio_track(path: Path) -> AudioTrackSelection:
    """Prefer the default English track, then any English track, then Editarr's default."""
    inventory = probe_audio_tracks(path)
    english = [
        track for track in inventory.tracks
        if (track.language or "").casefold() in {"eng", "en", "en-us", "en-gb"}
    ]
    for candidates in ([track for track in english if track.is_default], english):
        if candidates:
            return inventory.select(candidates[0].stream_index)
    if inventory.preselected_stream_index is not None:
        return inventory.select()
    return inventory.select(inventory.tracks[0].stream_index)


def _transcriber(model: str, language: str | None):
    if model == APPLE_SPEECH_MODEL:
        locale = speech_locale(language)
        return partial(_transcribe_serialized, model_name=model, locale=locale), locale
    return None, None


def _encode_preview(source: Path, destination: Path, stream_index: int | None = None) -> None:
    """Encode mono MP3 from the transcription WAV, or from the film's selected stream.

    FFmpeg writes into a fresh private folder beside `destination`, which is then
    atomically replaced, so neither a linked results folder nor a planted file is
    written through.
    """
    ensure_results_destination(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    ensure_results_destination(destination)
    mapping = ["-map", f"0:{stream_index}"] if stream_index is not None else []
    with TemporaryDirectory(prefix=f".{destination.stem}-", dir=destination.parent) as scratch:
        partial_path = Path(scratch) / "preview.mp3"
        subprocess.run(
            [resolve_ffmpeg(), "-v", "error", "-y", "-i", str(source), *mapping, "-vn",
             "-ac", "1", "-c:a", "libmp3lame", "-b:a", PREVIEW_BITRATE, str(partial_path)],
            check=True,
        )
        ensure_results_destination(destination)
        os.replace(partial_path, destination)


def _ensure_preview(layout: AudioLayout, film: dict[str, Any], transcript: dict[str, Any]) -> None:
    """Create a missing preview from the film without transcribing it again."""
    destination = layout.preview_audio(film["imdb_id"])
    relative = f"audio/{destination.name}"
    if destination.is_symlink() or not destination.is_file():
        log.info("%s: encoding audio preview", film["title"])
        stream = (transcript.get("audio_track") or {}).get("stream_index")
        _encode_preview(Path(film["path"]), destination, stream)
    if transcript.get("preview") != relative:
        transcript["preview"] = relative
        write_json(layout.transcript(film["imdb_id"]), transcript)


def transcribe_film(
    layout: AudioLayout, film: dict[str, Any], *, model: str = DEFAULT_TRANSCRIBER,
    force: bool = False, preview: bool = True,
) -> dict[str, Any]:
    """Transcribe one film unless a transcript from the same backend already exists."""
    model = resolve_audio_model_name(model)
    destination = layout.transcript(film["imdb_id"])
    if destination.is_file() and not force:
        existing = read_json(destination)
        if existing.get("transcriber") == model:
            if preview:
                _ensure_preview(layout, film, existing)
            return existing
    path = Path(film["path"])
    selection = choose_audio_track(path)
    transcribe, locale = _transcriber(model, selection.track.language)
    revision = transcript_revision(locale) if locale else model
    with TemporaryDirectory(prefix="editarr-audio-eval-") as scratch:
        wav = Path(scratch) / "audio.wav"
        started = time.perf_counter()
        extract_audio(str(path), str(wav), audio_selection=selection)
        extract_s = time.perf_counter() - started
        offset = audio_playback_offset(str(path), selection)
        started = time.perf_counter()
        segments = _transcribe_with_resumable_chunks(
            str(wav), model, str(Path(scratch) / "transcript.json"), transcribe=transcribe
        )
        transcribe_s = time.perf_counter() - started
        if preview:
            _encode_preview(wav, layout.preview_audio(film["imdb_id"]))
    for segment in segments:
        segment["start_seconds"] = float(segment.get("start_seconds", 0.0)) + offset
        segment["end_seconds"] = float(segment.get("end_seconds", 0.0)) + offset
        for word in segment.get("words") or []:
            word["start_seconds"] = float(word["start_seconds"]) + offset
            word["end_seconds"] = float(word["end_seconds"]) + offset
    payload = {
        "imdb_id": film["imdb_id"],
        "transcriber": model,
        "transcriber_revision": revision,
        "audio_track": {
            "stream_index": selection.track.stream_index,
            "language": selection.track.language,
            "title": selection.track.title,
        },
        "playback_offset_s": offset,
        "extract_s": round(extract_s, 2),
        "transcribe_s": round(transcribe_s, 2),
        "duration_s": film.get("duration_s"),
        "preview": f"audio/{layout.preview_audio(film['imdb_id']).name}" if preview else None,
        "segments": segments,
    }
    write_json(destination, payload)
    return payload
