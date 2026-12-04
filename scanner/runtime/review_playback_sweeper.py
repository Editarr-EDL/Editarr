"""End idle review playback sessions without waiting for client traffic.

A crashed or offline browser never asks to stop its session, so this thread
periodically expires idle sessions and hands them to `end_sessions`, which
stops their Jellyfin transcodes. On shutdown it also ends every remaining
session, since the in-memory registry does not survive the process.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

from .review_playback_sessions import ReviewPlaybackRegistry, ReviewPlaybackSession, registry

logger = logging.getLogger(__name__)

SessionEnder = Callable[[list[ReviewPlaybackSession]], None]


class ReviewPlaybackSweeper:
    """Every `poll_seconds`, pass expired sessions from `sessions` to `end_sessions`."""

    def __init__(
        self,
        end_sessions: SessionEnder,
        *,
        sessions: ReviewPlaybackRegistry = registry,
        poll_seconds: float = 30.0,
    ) -> None:
        self.end_sessions = end_sessions
        self.sessions = sessions
        self.poll_seconds = poll_seconds
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, name="review-playback-sweep", daemon=True)

    def tick(self) -> list[ReviewPlaybackSession]:
        expired = self.sessions.expire()
        if expired:
            self.end_sessions(expired)
        return expired

    def run(self) -> None:
        while not self.stop_event.wait(self.poll_seconds):
            try:
                self.tick()
            except Exception:
                logger.exception("Could not end idle review playback sessions")

    def start(self) -> None:
        self.thread.start()

    def stop(self, timeout: float = 5.0) -> bool:
        """Stop sweeping and end every remaining session, returning within `timeout` seconds.

        A hung Jellyfin must not hold up shutdown, so the final stops run in a daemon
        thread that is abandoned at the deadline. Returns False if cleanup was still running.
        """
        deadline = time.monotonic() + timeout
        self.stop_event.set()
        if self.thread.is_alive():
            self.thread.join(timeout)
        remaining = self.sessions.clear()
        if remaining:
            final = threading.Thread(
                target=self._end_remaining,
                args=(remaining,),
                name="review-playback-shutdown",
                daemon=True,
            )
            final.start()
            final.join(max(0.0, deadline - time.monotonic()))
            if final.is_alive():
                return False
        return not self.thread.is_alive()

    def _end_remaining(self, sessions: list[ReviewPlaybackSession]) -> None:
        try:
            self.end_sessions(sessions)
        except Exception:
            logger.exception("Could not end review playback sessions on shutdown")
