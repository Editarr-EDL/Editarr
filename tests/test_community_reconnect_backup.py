"""Portable backups preserve staged and newly activated Discord reconnects."""

import base64
import json
import sqlite3
import tarfile

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from scanner.backup.archive import export_backup
from scanner.integrations.community.client import CommunityClient
from scanner.integrations.community.transport import CommunityTransport, ServiceEndpoint
from scanner.persistence.repository.repository_community import load_local_identity
from scanner.security.community_identity import MANIFEST_FILE
from scanner.security.community_key_recovery import prepare_recovery
from scanner.security.community_reconnect import (
    HISTORY_FILE,
    activate_reconnect,
    candidate_identity,
    new_reconnect,
    save_reconnect,
)
from tests.community_identity_support import identity_home
from tests.test_backup_activation import _enroll_community, _fixture, _restore
from tests.test_community_client import profile


@pytest.mark.parametrize("activate", [False, True], ids=["confirmation", "projection"])
def test_backup_round_trips_reconnect_before_and_after_key_activation(tmp_path, activate):
    archive, target = _fixture(tmp_path)
    source = tmp_path / "source"
    home = identity_home(source)
    endpoint = ServiceEndpoint("https://community.example", "community.example")
    original = _enroll_community(source, "original-contributor", endpoint.url)
    before = prepare_recovery(home, endpoint.audience, original.key_id)
    old_manifest = json.loads((home.root / MANIFEST_FILE).read_bytes())
    old_key = base64.b64decode((home.root / original.key_file).read_bytes())
    handoff = "a" * 64
    record = new_reconnect(endpoint.audience, now=1000) | {"stateId": handoff}
    staged = save_reconnect(home, before, record)
    expected = staged
    if activate:
        # Model a crash after local activation and before the connection row's commit.
        new_profile = profile(candidate_identity(record))
        expected = activate_reconnect(home, staged, new_profile)

    export_backup(source / "scanner.db", source, archive)
    history_member = "secrets/community/" + HISTORY_FILE
    with tarfile.open(archive) as exported:
        assert (history_member in exported.getnames()) == activate
    _restore(archive, target)
    restored_home = identity_home(target)
    engine = create_engine(f"sqlite:///{target / 'scanner.db'}")
    try:
        with Session(engine) as db:
            restored = load_local_identity(db, restored_home)
            assert (restored.installation_id, restored.key_id) == (
                expected.installation_id, expected.key_id,
            )
            if not activate:
                assert restored.reconnect == staged.reconnect
                assert restored.recovery == before.recovery
                return
            client = CommunityClient(db, restored_home, CommunityTransport(endpoint))
            status = client.status()
            assert status["pendingReconnect"] is None
            assert status["profile"] == new_profile
    finally:
        engine.dispose()

    with sqlite3.connect(target / "scanner.db") as db:
        assert db.execute(
            "SELECT contributor_id, installation_id, key_id FROM community_connections"
        ).fetchall() == [(expected.contributor_id, expected.installation_id, expected.key_id)]
    history = json.loads((restored_home.root / HISTORY_FILE).read_bytes())
    entry = history[original.installation_id]
    assert entry["manifest"] == old_manifest
    assert base64.b64decode(entry["privateKey"]) == old_key
