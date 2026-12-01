"""Upgrade previously saved edits without treating legacy timings as raw."""

import sqlite3

import pytest
from sqlalchemy import create_engine

from scanner.backup.snapshots import validate_safety_snapshot
from scanner.persistence.migrations import adoption
from scanner.persistence.migrations.runner import upgrade_connection
from tests.test_mcf_1_1_1_migration import _fixture

pytestmark = pytest.mark.real_migrations


def test_0041_upgrade_preserves_legacy_audio_review_and_recovery(tmp_path):
    path = tmp_path / "scanner.db"
    _fixture(path)
    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.begin() as connection:
            upgrade_connection(connection, adoption.MCF_1_1_1_REVISION)
    finally:
        engine.dispose()
    with sqlite3.connect(path) as db:
        db.execute("UPDATE scans SET scan_audio=1")
        db.execute("UPDATE scan_findings SET source='audio', edit_action='mute'")
        db.execute(
            "UPDATE review_filters SET source='audio', edit_action='mute', start_seconds=4.5"
        )
        db.execute("UPDATE saved_reviews SET revision=8, edl_content_revision=5")

    generation = adoption.upgrade_existing_database(path, tmp_path)
    validate_safety_snapshot(generation)
    recovered = adoption.export_upgrade_recovery(path, tmp_path, tmp_path / "recovered.db")
    assert adoption._inspect_database(recovered) == adoption.MCF_1_1_1_REVISION
    with sqlite3.connect(recovered) as db:
        times = db.execute("SELECT start_seconds, end_seconds FROM review_filters").fetchone()
        assert times == (4.5, 6)

    assert adoption._inspect_database(path) == adoption.REVIEW_AUDIO_PADDING_REVISION
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT audio_findings_unpadded FROM scans").fetchone() == (None,)
        times = db.execute("SELECT start_seconds, end_seconds FROM scan_findings").fetchone()
        assert times == (5, 6)
        assert db.execute(
            "SELECT start_seconds,end_seconds,audio_padding_eligible FROM review_filters"
        ).fetchone() == (4.5, 6, 0)
        assert db.execute(
            "SELECT revision,edl_content_revision,audio_padding_seconds FROM saved_reviews"
        ).fetchone() == (8, 5, 0)
