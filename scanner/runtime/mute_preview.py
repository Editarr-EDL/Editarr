"""Render short browser-playable previews of individual scan findings."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from av.error import FFmpegError

from scanner.pipeline.audio_tracks import probe_audio_tracks
from scanner.pipeline.frames import playable_video_stream_index
from scanner.runtime.runtime_support import resolve_ffmpeg

MINIMUM_MUTE_PREVIEW_SECONDS = 1.0
PREVIEW_TIMEOUT_BASE_SECONDS = 60.0


def _run_preview(command: list[str], duration_seconds: float) -> bytes:
    """Run one bounded FFmpeg preview render and return its stdout.

    A stalled read (for example from an unreachable network share) must not hold
    the request thread forever, so the render is killed after a timeout that
    grows with the clip length. A timeout surfaces as ``ValueError``.
    """
    timeout = PREVIEW_TIMEOUT_BASE_SECONDS + 2 * max(0.0, duration_seconds)
    try:
        return subprocess.run(
            command, check=True, capture_output=True, timeout=timeout
        ).stdout
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"The preview did not render within {timeout:.0f} seconds") from exc


def render_mute_preview(
    media_path: str | Path,
    start_seconds: float,
    end_seconds: float,
    *,
    audio_stream_index: int | None = None,
) -> bytes:
    """Render one mute range as a browser-playable MP3, at least one second long."""
    if end_seconds <= start_seconds:
        raise ValueError("The mute filter does not have a valid time range")

    muted_duration_seconds = end_seconds - start_seconds
    preview_start_seconds = start_seconds
    preview_end_seconds = end_seconds
    if muted_duration_seconds < MINIMUM_MUTE_PREVIEW_SECONDS:
        padding_seconds = (MINIMUM_MUTE_PREVIEW_SECONDS - muted_duration_seconds) / 2
        preview_start_seconds = max(0, start_seconds - padding_seconds)
        preview_end_seconds = end_seconds + padding_seconds
        if preview_end_seconds - preview_start_seconds < MINIMUM_MUTE_PREVIEW_SECONDS:
            preview_end_seconds = preview_start_seconds + MINIMUM_MUTE_PREVIEW_SECONDS
    duration_seconds = preview_end_seconds - preview_start_seconds
    command = [
        resolve_ffmpeg(),
        "-v",
        "error",
        "-nostdin",
        # Input seeking means ffmpeg reads only the short audio clip instead
        # of decoding the whole feature-length media file.
        "-ss",
        f"{preview_start_seconds:.3f}",
        "-i",
        str(media_path),
        "-t",
        f"{duration_seconds:.3f}",
        *(["-map", f"0:{audio_stream_index}"] if audio_stream_index is not None else []),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "128k",
        "-f",
        "mp3",
        "pipe:1",
    ]

    if sys.platform == "darwin":
        input_index = command.index("-i")
        hw_command = [
            *command[:input_index],
            "-hwaccel",
            "videotoolbox",
            *command[input_index:],
        ]
        try:
            return _run_preview(hw_command, duration_seconds)
        except subprocess.CalledProcessError:
            pass

    try:
        return _run_preview(command, duration_seconds)
    except subprocess.CalledProcessError as exc:
        message = exc.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"Unable to render mute preview: {message or exc}") from exc


def _video_preview_audio_map(media_path: str | Path, audio_stream_index: int | None) -> str:
    """Keep an explicit track, otherwise prefer the file's default playback audio."""
    if audio_stream_index is None:
        try:
            audio_stream_index = probe_audio_tracks(media_path).preselected_stream_index
        except (OSError, FFmpegError, ValueError):
            # FFmpeg can still attempt its optional first track if the metadata probe fails.
            pass
    return f"0:{audio_stream_index}" if audio_stream_index is not None else "0:a:0?"


def render_video_preview(
    media_path: str | Path,
    start_seconds: float,
    end_seconds: float,
    *,
    audio_stream_index: int | None = None,
) -> bytes:
    """Render one exact skip range as an MP4 with stereo audio when available."""
    if end_seconds <= start_seconds:
        raise ValueError("The video filter does not have a valid time range")

    duration_seconds = end_seconds - start_seconds
    stream_index = playable_video_stream_index(str(media_path))
    video_stream = f"0:{stream_index}" if stream_index is not None else "0:v:0"
    audio_stream = _video_preview_audio_map(media_path, audio_stream_index)
    # A normal fast-start MP4 carries an accurate duration and index. In
    # contrast, fragmented MP4 written to stdout can render as a one-second,
    # blank clip in Safari even when ffmpeg decoded the complete range.
    # ffmpeg opens the output itself, so no handle may stay open on Windows.
    with tempfile.TemporaryDirectory(prefix="editarr-preview-") as directory:
        output_path = Path(directory) / "preview.mp4"
        command = [
            resolve_ffmpeg(),
            "-v",
            "error",
            "-nostdin",
            "-y",
            # Input seeking means ffmpeg reads only this filter's short clip.
            "-ss",
            f"{start_seconds:.3f}",
            "-i",
            str(media_path),
            "-t",
            f"{duration_seconds:.3f}",
            "-map",
            video_stream,
            "-map",
            audio_stream,
            # H.264 needs even dimensions, and these codecs are broadly
            # supported by the browsers Editarr targets.
            "-vf",
            "scale='min(1280,iw)':'min(720,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
            "-c:v",
            "libx264",
            "-tag:v",
            "avc1",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-c:a",
            "aac",
            "-ac",
            "2",
            "-ar",
            "48000",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            str(output_path),
        ]
        try:
            _run_preview(command, duration_seconds)
        except subprocess.CalledProcessError as exc:
            message = exc.stderr.decode("utf-8", errors="replace").strip()
            raise ValueError(f"Unable to render video preview: {message or exc}") from exc
        return output_path.read_bytes()
