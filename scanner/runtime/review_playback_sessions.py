"""In-memory registry of review playback sessions proxied from Jellyfin.

A session belongs to the Editarr user and sign-in session that started it, so a
stream URL is useless to anyone else or after sign-out. Idle sessions expire and
each user keeps only a few open, so abandoned tabs cannot hold transcodes forever.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from scanner.integrations.jellyfin_playback import PlaybackStream

IDLE_SECONDS = 15 * 60
MAX_SESSIONS_PER_USER = 2


@dataclass
class ReviewPlaybackSession:
    id: str
    user_id: int
    login_session_id: int | None
    review_id: str
    item_id: str
    device_id: str
    stream: PlaybackStream
    position_seconds: float = 0.0
    touched: float = field(default_factory=time.monotonic)
    # When, and at which permission revision, the owner's access was last confirmed.
    authorized_at: float = field(default_factory=time.monotonic)
    authorized_revision: int | None = None


class ReviewPlaybackRegistry:
    """Thread-safe session store; `on_evict` ends each session dropped for age or count."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._sessions: dict[str, ReviewPlaybackSession] = {}

    def add(self, session: ReviewPlaybackSession) -> list[ReviewPlaybackSession]:
        """Store `session` and return expired or surplus sessions the caller must stop."""
        with self._lock:
            evicted = self._expire_locked()
            mine = sorted(
                (value for value in self._sessions.values() if value.user_id == session.user_id),
                key=lambda value: value.touched,
            )
            while len(mine) >= MAX_SESSIONS_PER_USER:
                evicted.append(self._sessions.pop(mine.pop(0).id))
            session.touched = self._clock()
            self._sessions[session.id] = session
            return evicted

    def get(
        self, session_id: str, user_id: int, login_session_id: int | None
    ) -> ReviewPlaybackSession | None:
        """Return and refresh the caller's own live session, or None."""
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None or self._clock() - session.touched > IDLE_SECONDS:
                return None
            if session.user_id != user_id or session.login_session_id != login_session_id:
                return None
            session.touched = self._clock()
            return session

    def remove(self, session_id: str) -> ReviewPlaybackSession | None:
        with self._lock:
            return self._sessions.pop(session_id, None)

    def expire(self) -> list[ReviewPlaybackSession]:
        with self._lock:
            return self._expire_locked()

    def clear(self) -> list[ReviewPlaybackSession]:
        """Remove and return every session, for the caller to stop."""
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
            return sessions

    def _expire_locked(self) -> list[ReviewPlaybackSession]:
        now = self._clock()
        stale = [key for key, value in self._sessions.items() if now - value.touched > IDLE_SECONDS]
        return [self._sessions.pop(key) for key in stale]


def new_session_id() -> str:
    return secrets.token_urlsafe(24)


registry = ReviewPlaybackRegistry()
