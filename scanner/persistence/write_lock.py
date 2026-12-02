"""Serialize a SQLite write with the reads it decides on."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import text
from sqlalchemy.orm import Session

from .sqlite_busy import retry_on_sqlite_lock


@contextmanager
def write_lock(db: Session) -> Iterator[None]:
    """Hold SQLite's write lock over a write and every read it decides on.

    Begins with BEGIN IMMEDIATE unless writes the caller already staged hold the
    lock, and drops rows loaded before it. No other writer commits until the caller
    commits or rolls back; a raised refusal rolls back. A busy BEGIN IMMEDIATE is
    safe to retry after a rollback because nothing was read or written under it.
    """
    db.flush()
    if not db.connection().connection.driver_connection.in_transaction:
        retry_on_sqlite_lock(
            lambda: db.execute(text("BEGIN IMMEDIATE")),
            "write lock acquisition",
            before_retry=db.rollback,
        )
    db.expire_all()
    try:
        yield
    except BaseException:
        db.rollback()
        raise
