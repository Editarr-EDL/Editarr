"""Play a saved review's media in the browser through a proxied Jellyfin session."""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException

from scanner import api as root
from scanner.db import get_db
from scanner.integrations.jellyfin_errors import JellyfinError
from scanner.integrations.jellyfin_hls import (
    PLAYLIST_TYPES,
    StreamPathRejected,
    allowed_stream_path,
    rewrite_playlist,
    without_secrets,
)
from scanner.integrations.jellyfin_playback import JellyfinPlayback
from scanner.modeling.model_core import ReviewWriteModel
from scanner.persistence.repository.review_access import ReviewAccess
from scanner.runtime.review_playback_sessions import (
    ReviewPlaybackSession,
    new_session_id,
    registry,
)
from scanner.security.access.grants import PrincipalAccess
from scanner.security.access.request_access import request_access

from .review_access import review_caller
from .review_playback_access import playback_target, reauthorize

router = APIRouter()
logger = logging.getLogger(__name__)
_MAX_PLAYLIST_BYTES = 4 * 1024 * 1024


class ReviewPlaybackStart(ReviewWriteModel):
    max_height: Literal[480, 720, 1080] | None = None
    # Jellyfin's stream index of the audio track; null lets Jellyfin choose.
    audio_stream_index: int | None = Field(default=None, ge=0, le=1000, strict=True)


class ReviewPlaybackAudioTrack(BaseModel):
    index: int
    label: str
    language: str | None
    is_default: bool


class ReviewPlaybackStarted(BaseModel):
    session_id: str
    stream_path: str
    duration_seconds: float | None
    audio_tracks: list[ReviewPlaybackAudioTrack]
    audio_stream_index: int | None


class ReviewPlaybackProgress(ReviewWriteModel):
    position_seconds: float = Field(ge=0, allow_inf_nan=False)
    paused: bool


def _device_id(user_id: int) -> str:
    return f"editarr-review-{user_id}"


def _release(db: Session) -> tuple[str, str] | None:
    """Read Jellyfin's credentials, then end the request's transaction and release its connection.

    Call this after all other database work: Jellyfin calls and streamed segments are slow,
    and holding a SQLite connection across them would keep scan workers from committing.
    """
    try:
        return root.get_jellyfin_credentials(db)
    finally:
        db.close()


def _credentials(db: Session) -> tuple[str, str]:
    """Like `_release`, but refuse playback when Jellyfin is not configured."""
    credentials = _release(db)
    if not credentials:
        raise root._review_http_error("playback_unavailable", "Configure Jellyfin first", 409)
    return credentials


def _stop(credentials: tuple[str, str] | None, session: ReviewPlaybackSession) -> None:
    if not credentials:
        return
    try:
        with JellyfinPlayback(*credentials, device_id=session.device_id) as client:
            client.stop(session.item_id, session.stream, session.position_seconds)
    except Exception as exc:  # noqa: BLE001 - best effort; Jellyfin also times out idle transcodes
        logger.warning("Review playback could not stop its Jellyfin transcode: %s", exc)


def end_sessions(sessions: list[ReviewPlaybackSession]) -> None:
    """Stop the Jellyfin transcodes of sessions already removed from the registry."""
    credentials = _release(root.get_session_factory()())
    for session in sessions:
        _stop(credentials, session)


def _jellyfin_user_id(caller: ReviewAccess) -> str | None:
    """The caller's linked Jellyfin user, whose library access Jellyfin applies to playback."""
    provider = caller.access.principal.account.provider
    return provider.user_id.value if provider else None


def _caller_session(request: Request) -> int | None:
    return getattr(request.state.access_credential, "session_id", None)


@router.post("/api/reviews/{review_id}/playback", response_model=ReviewPlaybackStarted)
def api_start_review_playback(
    review_id: str,
    body: ReviewPlaybackStart,
    request: Request,
    caller: ReviewAccess = Depends(review_caller),
):
    """Start a Jellyfin transcode of the review's media version for its owner."""
    user_id = int(caller.access.principal.user_id)
    try:
        item_id, media_source_id = playback_target(caller, review_id)
    except ValueError as exc:
        raise root._review_mutation_error(exc) from exc
    jellyfin_user = _jellyfin_user_id(caller)
    if jellyfin_user is None:
        raise root._review_http_error(
            "playback_requires_jellyfin_account", "Link your account to Jellyfin to play reviews"
        )
    device_id = _device_id(user_id)
    credentials = _credentials(caller.db)
    try:
        with JellyfinPlayback(*credentials, device_id=device_id) as client:
            stream = client.start(
                item_id, media_source_id, body.max_height, jellyfin_user, body.audio_stream_index
            )
            client.report("start", item_id, stream, 0.0, True)
    except JellyfinError as exc:
        logger.warning("Review playback could not start: %s", exc)
        raise root._review_http_error("playback_unavailable", str(exc), 502) from exc
    session = ReviewPlaybackSession(
        id=new_session_id(),
        user_id=user_id,
        login_session_id=_caller_session(request),
        review_id=review_id,
        item_id=item_id,
        device_id=device_id,
        stream=stream,
        authorized_revision=int(caller.access.principal.permission_revision),
    )
    for evicted in registry.add(session):
        _stop(credentials, evicted)
    query = f"?{stream.playlist_query}" if stream.playlist_query else ""
    return ReviewPlaybackStarted(
        session_id=session.id,
        stream_path=f"review-playback/{session.id}/stream/{stream.playlist_path}{query}",
        duration_seconds=stream.duration_seconds,
        audio_tracks=[
            ReviewPlaybackAudioTrack(
                index=track.index,
                label=track.label,
                language=track.language,
                is_default=track.default,
            )
            for track in stream.audio_tracks
        ],
        audio_stream_index=stream.audio_stream_index,
    )


def _session(session_id: str, request: Request, access: PrincipalAccess) -> ReviewPlaybackSession:
    session = registry.get(session_id, int(access.principal.user_id), _caller_session(request))
    if session is None:
        raise root._review_http_error(
            "playback_session_not_found", "Playback session has ended", 404
        )
    return session


def _authorized_session(
    session_id: str, request: Request, db: Session, access: PrincipalAccess
) -> ReviewPlaybackSession:
    """The caller's session, ended along with its transcode once preview or media access ends."""
    session = _session(session_id, request, access)
    try:
        reauthorize(db, access, session)
    except HTTPException:
        registry.remove(session.id)
        _stop(_release(db), session)
        raise
    return session


@router.get("/api/review-playback/{session_id}/stream/{path:path}", include_in_schema=False)
def api_review_playback_stream(
    session_id: str,
    path: str,
    request: Request,
    db: Session = Depends(get_db),
    access: PrincipalAccess = Depends(request_access),
):
    """Proxy one HLS playlist or segment of the caller's own playback session."""
    session = _authorized_session(session_id, request, db, access)
    if not allowed_stream_path(path):
        raise root._review_http_error(
            "playback_session_not_found", "Playback stream not found", 404
        )
    query = without_secrets(request.url.query)
    client = JellyfinPlayback(*_credentials(db), device_id=session.device_id)
    try:
        upstream = client.open_stream(session.item_id, path, query)
    except JellyfinError as exc:
        client.close()
        raise root._review_http_error("playback_unavailable", str(exc), 502) from exc
    content_type = (
        upstream.headers.get("content-type", "application/octet-stream").split(";", 1)[0].strip()
    )
    headers = {"cache-control": "no-store"}
    if path.endswith(".m3u8") or content_type.lower() in PLAYLIST_TYPES:
        try:
            raw = _read_limited(upstream)
            body = rewrite_playlist(raw.decode("utf-8"), path, session.item_id)
        except (StreamPathRejected, UnicodeDecodeError, ValueError) as exc:
            logger.warning("Review playback refused a Jellyfin playlist %s: %s", path, exc)
            raise root._review_http_error(
                "playback_unavailable", "Jellyfin returned an invalid playlist", 502
            ) from exc
        finally:
            upstream.close()
            client.close()
        return Response(body, media_type="application/vnd.apple.mpegurl", headers=headers)

    def chunks():
        try:
            yield from upstream.iter_bytes(64 * 1024)
        finally:
            upstream.close()
            client.close()

    return StreamingResponse(chunks(), media_type=content_type, headers=headers)


def _read_limited(response) -> bytes:
    data = bytearray()
    for chunk in response.iter_bytes(64 * 1024):
        data.extend(chunk)
        if len(data) > _MAX_PLAYLIST_BYTES:
            raise ValueError("Playlist is too large")
    return bytes(data)


@router.post("/api/review-playback/{session_id}/progress", status_code=204)
def api_review_playback_progress(
    session_id: str,
    body: ReviewPlaybackProgress,
    request: Request,
    db: Session = Depends(get_db),
    access: PrincipalAccess = Depends(request_access),
):
    """Keep the session alive and report the position to Jellyfin."""
    session = _authorized_session(session_id, request, db, access)
    session.position_seconds = body.position_seconds
    credentials = _credentials(db)
    with JellyfinPlayback(*credentials, device_id=session.device_id) as client:
        client.report(
            "progress", session.item_id, session.stream, body.position_seconds, body.paused
        )
    for expired in registry.expire():
        _stop(credentials, expired)
    return Response(status_code=204)


@router.delete("/api/review-playback/{session_id}", status_code=204)
def api_stop_review_playback(
    session_id: str,
    request: Request,
    db: Session = Depends(get_db),
    access: PrincipalAccess = Depends(request_access),
):
    """End the caller's playback session and its Jellyfin transcode."""
    session = _session(session_id, request, access)
    registry.remove(session.id)
    _stop(_release(db), session)
    return Response(status_code=204)
