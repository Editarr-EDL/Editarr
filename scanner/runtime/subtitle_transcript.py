"""Project a completed, file-bound audio scan's cache as SubRip captions."""

from __future__ import annotations

import html
import json
import math
from dataclasses import dataclass, replace
from pathlib import Path

from scanner.formats.subtitles import SubtitleDocument, parse_subtitles, srt_time
from scanner.integrations.jellyfin_subtitles import normalize_language
from scanner.modeling.model_subtitles import ReviewAudioSource
from scanner.pipeline.audio import resolve_audio_model_name, transcription_cache_model_key
from scanner.pipeline.audio_timing import audio_playback_start
from scanner.pipeline.audio_tracks import AudioTrackSelection, probe_audio_tracks
from scanner.pipeline.cache import transcription_cache_path
from scanner.settings.capabilities import APPLE_SPEECH_MODEL, SUPPORTED_AUDIO_MODELS

from .scan_version import file_generation
from .subtitle_sidecars import read_local_bytes
from .transcript_evidence import (
    RecordedTranscript,
    TranscriptCandidate,
    analyzed_selection,
    scan_transcript_candidates,
)

_MAX_TRANSCRIPT_BYTES = 24 * 1024 * 1024


@dataclass(frozen=True)
class ReviewedAudio:
    source: ReviewAudioSource
    selection: AudioTrackSelection
    transcripts: tuple[TranscriptCandidate, ...]
    verified_generation: tuple[int, ...] | None = None


def reviewed_audio_sources(db, memberships, scans, media: Path) -> list[ReviewedAudio]:
    """Deduplicate completed, explicitly analyzed audio tracks in the saved review."""
    from scanner.persistence.repository.media_identity_store import get_version, scan_version_id
    from scanner.persistence.repository.review_version_evidence import version_file_matches

    audio = {}
    for membership in memberships:
        scan = scans[membership.scan_id]
        if (
            membership.role not in {"audio", "both"}
            or scan.origin != "generated"
            or not scan.scan_audio
            or not scan.analyzed_audio_selection_json
        ):
            continue
        selection = analyzed_selection(scan)
        if selection is None:
            continue
        identity = selection.extraction_cache_key()
        if identity not in audio:
            language = normalize_language(selection.track.language)
            title = selection.track.title or language or "Audio"
            title = " ".join(title.split())[:128]
            label = f"{title} · Track {selection.track.stream_index}"
            version_id = scan_version_id(db, scan.id)
            version = get_version(db, version_id) if version_id else None
            generation = file_generation(str(media)) if version is not None else None
            if generation is not None and (
                not version_file_matches(version, media, db=db)
                or file_generation(str(media)) != generation
            ):
                generation = None
            audio[identity] = ReviewedAudio(
                ReviewAudioSource(id=identity, label=label, language=language),
                selection,
                (),
                generation,
            )
        entry = audio[identity]
        transcripts = tuple(dict.fromkeys((*entry.transcripts, *scan_transcript_candidates(scan))))
        if transcripts != entry.transcripts:
            audio[identity] = replace(entry, transcripts=transcripts)
    return sorted(
        audio.values(), key=lambda entry: (entry.selection.track.stream_index, entry.source.id)
    )


def _time(value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("Invalid cached transcript time")
    return float(value)


def _cache_paths(audio: ReviewedAudio):
    for candidate in audio.transcripts:
        if isinstance(candidate, RecordedTranscript):
            if candidate.selection_key == audio.selection.extraction_cache_key():
                yield transcription_cache_path(
                    candidate.selection_key, candidate.model_key, create=False
                )
            continue
        try:
            backend = resolve_audio_model_name(candidate)
            if backend == APPLE_SPEECH_MODEL:
                continue
            key = transcription_cache_model_key(candidate)
        except ValueError:
            continue
        path = transcription_cache_path(audio.source.id, key, create=False)
        yield path
        # Try other cached variants of this backend for the same physical track, never
        # those of a backend whose id extends this one (cohere_transcribe_nano).
        longer = tuple(
            f"transcript_{other}_" for other in SUPPORTED_AUDIO_MODELS
            if other != backend and other.startswith(f"{backend}_")
        )
        yield from sorted(
            (
                variant for variant in path.parent.glob(f"transcript_{backend}_*.json")
                if not variant.name.startswith(longer)
            ),
            reverse=True,
        )


def _timed_segments(data: list) -> list[dict]:
    """Keep timed speech and skip empty point markers emitted by MLX Whisper."""
    timed = []
    for segment in data:
        if not isinstance(segment, dict) or not isinstance(segment.get("text"), str):
            raise ValueError("Invalid cached transcript segment")
        start = _time(segment.get("start_seconds"))
        end = _time(segment.get("end_seconds"))
        if start == end and not segment["text"].strip() and not segment.get("words"):
            continue
        if end <= start:
            raise ValueError("Invalid cached transcript duration")
        timed.append(segment)
    return timed


def cached_segments(audio: ReviewedAudio) -> list[dict] | None:
    """Find a usable transcript only in the cache scoped to the selected physical track."""
    for path in dict.fromkeys(_cache_paths(audio)):
        try:
            data = json.loads(read_local_bytes(path, _MAX_TRANSCRIPT_BYTES))
            if not isinstance(data, list) or not data or len(data) > 50_000:
                continue
            timed = _timed_segments(data)
            if timed:
                return timed
        except (ValueError, OSError, UnicodeError):
            continue
    return None


def _words(segment: dict, offset: float) -> tuple[tuple[str, float, float], ...]:
    words = segment.get("words")
    if not isinstance(words, list):
        return ()
    try:
        return tuple(
            (
                word["word"],
                _time(word["start_seconds"]) + offset,
                _time(word["end_seconds"]) + offset,
            )
            for word in words
            if isinstance(word["word"], str)
        )
    except (KeyError, ValueError, TypeError):
        return ()


def transcript_document(
    media: Path, audio: ReviewedAudio, segments: list[dict]
) -> SubtitleDocument:
    """Use exact analyzed audio and shift its cached WAV timeline to movie playback."""
    from av.error import FFmpegError

    try:
        inventory = probe_audio_tracks(media)
        selection = audio.selection
        if (
            audio.verified_generation is not None
            and selection.file_version != inventory.file_version
            and file_generation(str(media)) == audio.verified_generation
        ):
            selection = replace(selection, file_version=inventory.file_version)
        inventory.revalidate(selection)
        offset = float(audio_playback_start(media, selection, bounded=True))
    except FFmpegError as exc:
        raise ValueError("The selected audio timeline could not be verified") from exc
    srt = []
    timings = []
    for segment in segments:
        start = max(0, _time(segment["start_seconds"]) + offset)
        end = _time(segment["end_seconds"]) + offset
        text = " ".join(segment["text"].split())
        if round(start * 1000) >= round(end * 1000) or not text:
            continue
        # Transcript speech is literal; leave a valid plain cue even if it contains markup syntax.
        timings.append(_words(segment, offset))
        srt.append(
            f"{len(srt) + 1}\n{srt_time(start)} --> {srt_time(end)}\n"
            f"{html.escape(text, quote=False)}\n\n"
        )
    document = parse_subtitles("".join(srt).encode(), "srt")
    if not document.cues:
        raise ValueError("The cached transcript does not contain any timed dialogue")
    return replace(
        document,
        cues=tuple(
            replace(cue, words=times) for cue, times in zip(document.cues, timings, strict=True)
        ),
    )
