"""A busy SQLite database delays Editarr writers instead of failing them at once."""

from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import closing
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from scanner import db as database
from scanner.persistence import sqlite_busy
from scanner.persistence.write_lock import write_lock


@pytest.fixture
def fast_retries(monkeypatch):
    monkeypatch.setattr(sqlite_busy, "LOCK_RETRY_BASE_DELAY_SECONDS", 0.01)
    monkeypatch.setattr(sqlite_busy, "LOCK_RETRY_MAX_DELAY_SECONDS", 0.02)


@pytest.fixture
def specimen(tmp_path):
    path = tmp_path / "specimen.db"
    with closing(sqlite3.connect(path)) as setup, setup:
        setup.execute("CREATE TABLE marks (value INTEGER)")
    engine = create_engine(f"sqlite:///{path}", connect_args={"timeout": 0.02})
    yield path, engine
    engine.dispose()


def _hold_write_lock(path):
    holder = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    holder.execute("BEGIN IMMEDIATE")
    return holder


def _release(holder):
    holder.execute("ROLLBACK")
    holder.close()


def test_engine_connections_wait_thirty_seconds_for_the_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(
        database,
        "settings",
        SimpleNamespace(data_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'scanner.db'}"),
    )
    engine = database.get_engine()
    try:
        with engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA busy_timeout").scalar() == 30000
    finally:
        engine.dispose()


def test_write_lock_waits_for_a_briefly_held_lock(specimen, fast_retries, monkeypatch, caplog):
    path, engine = specimen
    monkeypatch.setattr(sqlite_busy, "LOCK_RETRY_ATTEMPTS", 200)
    holder = _hold_write_lock(path)
    released = threading.Timer(0.2, _release, (holder,))
    released.start()
    try:
        with Session(engine) as db, caplog.at_level(logging.WARNING, sqlite_busy.__name__):
            with write_lock(db):
                db.execute(text("INSERT INTO marks VALUES (1)"))
            db.commit()
    finally:
        released.join()
    assert "retrying" in caplog.text
    with closing(sqlite3.connect(path)) as reader:
        assert reader.execute("SELECT value FROM marks").fetchall() == [(1,)]


def test_write_lock_gives_up_after_bounded_attempts(specimen, fast_retries, monkeypatch, caplog):
    path, engine = specimen
    monkeypatch.setattr(sqlite_busy, "LOCK_RETRY_ATTEMPTS", 3)
    holder = _hold_write_lock(path)
    with Session(engine) as db:
        try:
            with caplog.at_level(logging.WARNING, sqlite_busy.__name__):
                with pytest.raises(OperationalError, match="database is locked"):
                    with write_lock(db):
                        pytest.fail("acquired a lock another connection holds")
        finally:
            _release(holder)
        assert caplog.text.count("retrying") == 2
        db.rollback()
        with write_lock(db):
            db.execute(text("INSERT INTO marks VALUES (2)"))
        db.commit()


def test_skipped_progress_drops_only_lock_errors():
    cleaned = []
    locked = sqlite3.OperationalError("database is locked")

    def fail(error):
        raise error

    skip = sqlite_busy.skip_on_sqlite_lock(fail, "progress", cleanup=lambda: cleaned.append(1))
    skip(OperationalError("BEGIN IMMEDIATE", {}, locked))
    assert cleaned == [1]
    with pytest.raises(sqlite3.OperationalError, match="no such table"):
        skip(sqlite3.OperationalError("no such table: scans"))
    with pytest.raises(RuntimeError):
        skip(RuntimeError("refused"))
    assert cleaned == [1]
