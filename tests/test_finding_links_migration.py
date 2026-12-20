"""The finding-link upgrade preserves 0043 data and leaves existing rows unlinked."""

import sqlite3
from importlib import import_module

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine

from scanner.backup.snapshots import validate_safety_snapshot
from scanner.persistence.migrations import adoption
from scanner.persistence.migrations.runner import upgrade_connection
from scanner.persistence.migrations.schema import verify_versioned_schema
from tests.test_mcf_1_1_1_migration import _indexes, _rows
from tests.test_mcf_immodesty_migration import _fixture as _fixture_0042

pytestmark = pytest.mark.real_migrations

_SOURCE = adoption.MCF_IMMODESTY_REVISION
_MIGRATION = "scanner.persistence.migrations.versions.0044_finding_links"


def _upgrade_to(path, revision):
    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.begin() as connection:
            upgrade_connection(connection, revision)
    finally:
        engine.dispose()


def _fixture(path):
    _fixture_0042(path)
    _upgrade_to(path, _SOURCE)


def _link_ids(db):
    return [
        db.execute(f"SELECT link_id FROM {table}").fetchall()
        for table in ("scan_findings", "review_filters")
    ]


@pytest.mark.parametrize("source", [adoption.REVIEW_AUDIO_PADDING_REVISION, _SOURCE])
def test_upgrade_preserves_rows_backup_and_adds_unlinked_columns(tmp_path, source):
    path = tmp_path / "scanner.db"
    _fixture_0042(path)
    _upgrade_to(path, source)
    with sqlite3.connect(path) as db:
        original, indexes = _rows(db), _indexes(db)
        assert db.execute("SELECT COUNT(*) FROM scan_findings").fetchone()[0] > 0
        assert db.execute("SELECT COUNT(*) FROM review_filters").fetchone()[0] > 0

    generation = adoption.upgrade_existing_database(path, tmp_path)
    validate_safety_snapshot(generation)
    recovered = adoption.export_upgrade_recovery(path, tmp_path, tmp_path / "recovered.db")
    assert adoption._inspect_database(recovered) == source
    with sqlite3.connect(recovered) as db:
        assert _rows(db) == original

    assert adoption._inspect_database(path) == adoption.HEAD_REVISION == "0044_finding_links"
    with sqlite3.connect(path) as db:
        assert _rows(db) == original
        assert _indexes(db) == indexes
        assert all(value == (None,) for rows in _link_ids(db) for value in rows)
        db.execute("UPDATE scan_findings SET link_id = 'clip'")
        db.execute("UPDATE review_filters SET link_id = 'clip'")
        assert all(value == ("clip",) for rows in _link_ids(db) for value in rows)


def _downgrade(path):
    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.begin() as db, Operations.context(MigrationContext.configure(db)):
            import_module(_MIGRATION).downgrade()
            verify_versioned_schema(db, _SOURCE)
    finally:
        engine.dispose()


def test_downgrade_drops_unused_links(tmp_path):
    path = tmp_path / "scanner.db"
    _fixture(path)
    with sqlite3.connect(path) as db:
        before = _rows(db)
    adoption.upgrade_existing_database(path, tmp_path)

    _downgrade(path)

    with sqlite3.connect(path) as db:
        assert _rows(db) == before
        columns = {row[1] for row in db.execute("PRAGMA table_info(scan_findings)")}
        assert "link_id" not in columns


@pytest.mark.parametrize("table", ["scan_findings", "review_filters"])
def test_downgrade_refuses_when_links_are_in_use(tmp_path, table):
    path = tmp_path / "scanner.db"
    _fixture(path)
    adoption.upgrade_existing_database(path, tmp_path)
    with sqlite3.connect(path) as db:
        db.execute(f"UPDATE {table} SET link_id = 'clip'")

    with pytest.raises(RuntimeError, match="Restore a backup"):
        _downgrade(path)

    with sqlite3.connect(path) as db:
        assert db.execute(f"SELECT link_id FROM {table}").fetchone() == ("clip",)
