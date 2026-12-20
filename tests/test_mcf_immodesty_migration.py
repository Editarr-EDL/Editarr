"""The immodesty upgrade preserves 0042 data and accepts the new Nudity subcategory."""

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
from tests.test_mcf_1_1_1_migration import _CLASSIFIED_TABLES, _indexes, _rows
from tests.test_mcf_1_1_1_migration import _fixture as _fixture_0040

pytestmark = pytest.mark.real_migrations

_SOURCE = "0042_review_audio_padding"
_MIGRATION = "scanner.persistence.migrations.versions.0043_mcf_immodesty"
_LINKS_MIGRATION = "scanner.persistence.migrations.versions.0044_finding_links"


def _fixture(path):
    _fixture_0040(path)
    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.begin() as connection:
            upgrade_connection(connection, _SOURCE)
    finally:
        engine.dispose()
    with sqlite3.connect(path) as db:
        db.execute("UPDATE scan_findings SET category = 'sex', subcategory = 'sexualRape'")
        db.execute("UPDATE review_filters SET category = 'nudity', subcategory = 'toplessness'")
        db.execute("UPDATE scan_mcf_documents SET source_version = '1.1.1'")
        db.execute("UPDATE mcf_severity_defaults SET severity = 'high' WHERE subcategory = 'gore'")
        db.execute(
            "UPDATE user_filter_copy_severities SET severity = 'low' WHERE subcategory = 'gore'"
        )


def _ordered(db, table):
    return db.execute(f"SELECT * FROM {table} ORDER BY position").fetchall()


def test_upgrade_preserves_0042_rows_backup_and_accepts_immodesty(tmp_path):
    path = tmp_path / "scanner.db"
    _fixture(path)
    with sqlite3.connect(path) as db:
        original, indexes = _rows(db), _indexes(db)
        old_defaults = _ordered(db, "mcf_severity_defaults")
        old_copy = _ordered(db, "user_filter_copy_severities")

    generation = adoption.upgrade_existing_database(path, tmp_path)
    validate_safety_snapshot(generation)
    recovered = adoption.export_upgrade_recovery(path, tmp_path, tmp_path / "recovered.db")
    assert adoption._inspect_database(recovered) == _SOURCE
    with sqlite3.connect(recovered) as db:
        assert _rows(db) == original
        assert _ordered(db, "mcf_severity_defaults") == old_defaults

    assert adoption._inspect_database(path) == adoption.HEAD_REVISION
    with sqlite3.connect(path) as db:
        assert _rows(db) == original
        assert _indexes(db) == indexes
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert _ordered(db, "mcf_severity_defaults") == old_defaults + [
            (1, "immodesty", len(old_defaults), "medium")
        ]
        assert _ordered(db, "user_filter_copy_severities") == old_copy + [
            (1, "immodesty", len(old_copy), "medium")
        ]
        for table in _CLASSIFIED_TABLES:
            statement = f"UPDATE {table} SET category = ?, subcategory = ?"
            assert db.execute(statement, ("nudity", "immodesty")).rowcount == 1
            with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
                db.execute(statement, ("sex", "immodesty"))


def _downgrade(path):
    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.begin() as db, Operations.context(MigrationContext.configure(db)):
            import_module(_LINKS_MIGRATION).downgrade()
            import_module(_MIGRATION).downgrade()
            verify_versioned_schema(db, _SOURCE)
    finally:
        engine.dispose()


def test_downgrade_removes_unused_immodesty_defaults(tmp_path):
    path = tmp_path / "scanner.db"
    _fixture(path)
    with sqlite3.connect(path) as db:
        before = _rows(db), _ordered(db, "mcf_severity_defaults")
    adoption.upgrade_existing_database(path, tmp_path)

    _downgrade(path)

    with sqlite3.connect(path) as db:
        assert (_rows(db), _ordered(db, "mcf_severity_defaults")) == before
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            db.execute("UPDATE scan_findings SET category = 'nudity', subcategory = 'immodesty'")


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE scan_findings SET category = 'nudity', subcategory = 'immodesty'",
        "UPDATE filter_selection_rules SET category = 'nudity', subcategory = 'immodesty'",
        "UPDATE mcf_severity_defaults SET severity = 'high' WHERE subcategory = 'immodesty'",
        "INSERT INTO user_filter_severity_overrides VALUES (1, 'immodesty', 'low')",
    ],
)
def test_downgrade_refuses_when_immodesty_is_in_use(tmp_path, statement):
    path = tmp_path / "scanner.db"
    _fixture(path)
    adoption.upgrade_existing_database(path, tmp_path)
    with sqlite3.connect(path) as db:
        db.execute(statement)
        before = _rows(db), _ordered(db, "mcf_severity_defaults")

    with pytest.raises(RuntimeError, match="Restore a backup"):
        _downgrade(path)

    with sqlite3.connect(path) as db:
        assert (_rows(db), _ordered(db, "mcf_severity_defaults")) == before
