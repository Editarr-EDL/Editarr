"""Wait out transient SQLite write-lock contention instead of failing at once."""

import logging
import random
import sqlite3
import time
from collections.abc import Callable
from typing import TypeVar

from sqlalchemy.exc import OperationalError

_logger = logging.getLogger(__name__)

# SQLite's own busy wait per statement; pysqlite's 5 s default let one long writer
# orphan a whole scan.
SQLITE_BUSY_TIMEOUT_SECONDS = 30.0

# With the busy wait above, four attempts bound one acquisition to about two minutes.
LOCK_RETRY_ATTEMPTS = 4
LOCK_RETRY_BASE_DELAY_SECONDS = 0.5
LOCK_RETRY_MAX_DELAY_SECONDS = 4.0

T = TypeVar("T")


def is_sqlite_lock_error(error: BaseException) -> bool:
    """Return whether `error` is SQLite reporting a locked or busy database."""
    if isinstance(error, OperationalError):
        error = error.orig if error.orig is not None else error
    if not isinstance(error, (sqlite3.OperationalError, OperationalError)):
        return False
    message = str(error).lower()
    return "database is locked" in message or "database is busy" in message


def retry_on_sqlite_lock(
    action: Callable[[], T],
    description: str,
    *,
    before_retry: Callable[[], None] | None = None,
) -> T:
    """Run `action`, retrying lock errors with bounded, jittered exponential backoff.

    Only pass actions that changed nothing before failing, such as BEGIN IMMEDIATE.
    `before_retry` restores a clean state between attempts. The last error re-raises.
    """
    for attempt in range(1, LOCK_RETRY_ATTEMPTS + 1):
        try:
            return action()
        except Exception as error:
            if attempt == LOCK_RETRY_ATTEMPTS or not is_sqlite_lock_error(error):
                raise
            delay = min(
                LOCK_RETRY_MAX_DELAY_SECONDS, LOCK_RETRY_BASE_DELAY_SECONDS * 2 ** (attempt - 1)
            )
            delay *= random.uniform(0.5, 1.0)
            _logger.warning(
                "SQLite database busy during %s; retrying in %.2fs (attempt %d of %d)",
                description,
                delay,
                attempt,
                LOCK_RETRY_ATTEMPTS,
            )
            if before_retry is not None:
                before_retry()
            time.sleep(delay)
    raise AssertionError("unreachable")


def skip_on_sqlite_lock(
    action: Callable[..., object], description: str, *, cleanup: Callable[[], None]
) -> Callable[..., None]:
    """Wrap an informational write so a lock error still busy after retries is dropped.

    Only for writes a later call supersedes, such as scan progress; every other error,
    including an authority refusal, propagates. `cleanup` leaves the session reusable.
    """

    def run(*args, **kwargs) -> None:
        try:
            action(*args, **kwargs)
        except Exception as error:
            if not is_sqlite_lock_error(error):
                raise
            cleanup()
            _logger.warning("Skipped %s while the SQLite database stayed busy", description)

    return run
