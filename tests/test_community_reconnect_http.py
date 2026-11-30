"""Reconnect through real local authorization and a signature-checking service fixture."""

import json
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

from scanner.db import CommunityConnectionRow, CommunityOperationRow, CommunityPublicationRow
from scanner.security.access.capability_ids import Capability
from scanner.security.access.overrides import OverrideEffect
from scanner.security.community_identity import MANIFEST_FILE, load_or_create_installation_identity
from scanner.security.community_key_recovery import bind_recovery
from scanner.security.community_reconnect import HISTORY_FILE
from tests.community_identity_users_support import SERVICE
from tests.multi_user_access_support import ADMIN, OWNER, PEER_USER, USER
from tests.test_community_identity_http import _changes, _home, _serve
from tests.test_community_identity_http import accounts as accounts
from tests.test_community_identity_http import app as app
from tests.test_community_identity_http import service as service
from tests.users_api_http_support import code

BASE = "/api/community/reconnect"
OLD_STATE = "a" * 64
NEW_STATE = "b" * 64


def _install(app, service, user=USER):
    start = app.ok("POST", "/api/community/enrollment/start", user)
    service.authorize(start["authorizationUrl"])
    app.ok(
        "POST",
        "/api/community/enrollment/complete",
        user,
        {"state_id": OLD_STATE, "confirmed": True},
    )
    home = _home(app, user)
    return home, load_or_create_installation_identity(home)


def _prepare_lost_key_recovery(app, identity, *, bound=False):
    app.ok(
        "POST",
        "/api/community/keys/recovery/start",
        USER,
        {"old_key_id": identity.key_id, "confirmed": True},
    )
    if bound:
        bind_recovery(_home(app, USER), OLD_STATE)


def _seed_prior_publications(app, home, original):
    """Give the old identity consent and both completed and pending signed operations."""
    with app.accounts.factory() as db:
        connection = db.get(CommunityConnectionRow, (home.credential_ref, SERVICE))
        connection.sharing_enabled = True
        connection.consent_version = "old-policy"
        connection.consented_at = "2026-11-28T12:00:00+00:00"
        for operation, state in (("old-published", "acknowledged"), ("old-pending", "pending")):
            db.add(
                CommunityOperationRow(
                    operation_id=operation,
                    service_url=SERVICE,
                    kind="submission",
                    state=state,
                    owner_id=USER,
                    actor_id=USER,
                    contributor_id=original.contributor_id,
                    installation_id=original.installation_id,
                    updated_at="2026-11-28T12:00:00+00:00",
                    receipt=f"receipt-{operation}",
                )
            )
            db.flush()
            db.add(
                CommunityPublicationRow(
                    operation_id=operation,
                    artifact_bytes=f"artifact-{operation}".encode(),
                    manifest_bytes=b"original manifest",
                    signature_bytes=b"original signature",
                    manifest_digest="a" * 64,
                    signature_digest="b" * 64,
                    preview_digest="c" * 64,
                    consent_token="d" * 64,
                    author_key_id=original.key_id,
                    source_kind="review",
                    source_id="original-review",
                )
            )
        db.commit()


def _publications(app):
    with app.accounts.factory() as db:
        return (
            db.query(
                CommunityOperationRow.operation_id,
                CommunityOperationRow.state,
                CommunityOperationRow.contributor_id,
                CommunityOperationRow.installation_id,
                CommunityOperationRow.receipt,
                CommunityPublicationRow.artifact_bytes,
                CommunityPublicationRow.manifest_bytes,
                CommunityPublicationRow.signature_bytes,
                CommunityPublicationRow.author_key_id,
            )
            .join(CommunityPublicationRow)
            .order_by(CommunityOperationRow.operation_id)
            .all()
        )


def _manifest_digest(manifest):
    """Compare original metadata without exposing private recovery values in failure output."""
    return sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()


def _registration(home):
    manifest = json.loads((home.root / MANIFEST_FILE).read_bytes())
    manifest.pop("reconnect", None)
    return _manifest_digest(manifest)


def test_unbound_recovery_reconnect_survives_response_loss_and_restart(
    app,
    accounts,
    service,
    monkeypatch,
):
    home, old = _install(app, service)
    service.reject["/v1/identity"] = (401, "key_inactive")
    assert code(app.send("GET", "/api/community/connection", USER)) == (409, "key_inactive")
    _prepare_lost_key_recovery(app, old)
    _seed_prior_publications(app, home, old)
    prior_rows = _publications(app)
    old_manifest = _registration(home)
    old_key_digest = sha256((home.root / old.key_file).read_bytes()).hexdigest()

    started = app.ok("POST", BASE + "/start", USER, {"confirmed": True})
    pending = started["pendingReconnect"]
    assert pending["installationId"] != old.installation_id
    assert pending["keyId"] != old.key_id
    assert pending["stateId"] is None
    assert started["profile"]["contributorId"] == old.contributor_id
    authorization = started["authorizationUrl"]
    assert urlsplit(authorization).path == "/v1/discord/start"
    assert parse_qs(urlsplit(authorization).query)["installationId"] == [pending["installationId"]]
    installation = service.authorize(authorization)
    service.contributors[installation] = "existing-contributor-on-restored-service"
    assert app.ok("POST", BASE + "/start", USER, {"confirmed": True}) == started
    assert _registration(home) == old_manifest

    body = {"state_id": NEW_STATE, "confirmed": True}
    service.lose.add("/v1/enrollments/complete")
    result = app.send("POST", BASE + "/complete", USER, body)
    assert code(result) == (503, "network_unavailable")
    assert result.json()["retryable"] is True
    assert app.ok("GET", BASE, USER)["pendingReconnect"]["stateId"] == NEW_STATE
    assert app.send("DELETE", BASE, USER).status_code == 409
    assert _registration(home) == old_manifest
    assert _publications(app) == prior_rows

    successor = _serve(monkeypatch, accounts, service)
    try:
        assert successor.ok("GET", BASE, USER)["pendingReconnect"]["keyId"] == pending["keyId"]
        assert (
            successor.send(
                "POST", BASE + "/complete", USER, body | {"state_id": "c" * 64}
            ).status_code
            == 409
        )
        service.lose.clear()
        service.reject.clear()
        complete = successor.ok("POST", BASE + "/complete", USER, body)
        assert complete["pendingReconnect"] is None and complete["connected"] is True
        profile = complete["profile"]
        assert profile["contributorId"] == service.contributors[installation]
        assert profile["installationId"] == pending["installationId"]
        assert profile["keyId"] == pending["keyId"]
        assert successor.ok("GET", "/api/community/connection", USER)["profile"] == profile
        enrollment = [
            body
            for path, signer, body in service.requests
            if path == "/v1/enrollments/complete" and signer == installation
        ]
        assert len(enrollment) >= 2 and len(set(enrollment)) == 1
        secret = json.loads(enrollment[-1])["confirmationSecret"]
        assert secret not in json.dumps(started) and secret not in json.dumps(complete)
    finally:
        successor.client.close()

    assert _publications(app) == prior_rows
    archive = json.loads((home.root / HISTORY_FILE).read_bytes())[old.installation_id]
    assert _manifest_digest(archive["manifest"]) == old_manifest
    archived_key_digest = sha256((archive["privateKey"] + "\n").encode("ascii")).hexdigest()
    assert archived_key_digest == old_key_digest
    with accounts.factory() as db:
        active = db.get(CommunityConnectionRow, (home.credential_ref, SERVICE))
        assert not active.sharing_enabled and active.consent_version is None


def test_reconnect_refuses_wrong_actor_origin_and_unconfirmed_mutations(app, service):
    home, old = _install(app, service)
    owner_home = _home(app, OWNER)
    original = (home.root / MANIFEST_FILE).read_bytes()
    requests = list(service.requests)

    unidentified = app.send("GET", BASE, None)
    assert unidentified.status_code == 401
    absent = app.send("GET", BASE, PEER_USER)
    assert absent.status_code == 200 and absent.headers["Cache-Control"] == "no-store"
    assert absent.json()["pendingReconnect"] is None and _home(app, PEER_USER) is None
    assert code(app.send("POST", BASE + "/start", USER, {"confirmed": False})) == (
        409,
        "confirmation_required",
    )
    assert code(
        app.send("POST", BASE + "/complete", USER, {"state_id": NEW_STATE, "confirmed": False})
    ) == (
        409,
        "confirmation_required",
    )
    assert code(
        app.send(
            "POST",
            BASE + "/start",
            USER,
            {"confirmed": True},
            headers={"Origin": "https://unrelated.example"},
        )
    ) == (403, "origin_failed")
    assert code(
        app.send(
            "POST", BASE + "/start", USER, {"confirmed": True}, headers={"X-CSRF-Token": "wrong"}
        )
    ) == (403, "csrf_failed")
    assert code(
        app.send(
            "POST", f"/api/users/{USER}/community/reconnect/start", PEER_USER, {"confirmed": True}
        )
    ) == (404, "not_found")
    assert code(
        app.send(
            "POST", f"/api/users/{OWNER}/community/reconnect/start", ADMIN, {"confirmed": True}
        )
    ) == (403, "protected_account")
    assert (home.root / MANIFEST_FILE).read_bytes() == original
    assert service.requests == requests

    named = f"/api/users/{USER}/community/reconnect"
    started = app.ok("POST", named + "/start", ADMIN, {"confirmed": True})
    assert started["pendingReconnect"]["keyId"] != old.key_id
    assert app.ok("GET", BASE, USER)["pendingReconnect"] == started["pendingReconnect"]
    cancelled = app.ok("DELETE", named, ADMIN)
    assert cancelled["pendingReconnect"] is None
    assert cancelled["identity"]["keyId"] == old.key_id
    assert (home.root / MANIFEST_FILE).read_bytes() == original
    assert service.requests == requests
    assert _home(app, ADMIN) is None and _home(app, OWNER) == owner_home
    assert ("succeeded", ADMIN, USER, {"change": "reconnect_start"}) in _changes(app)
    assert ("succeeded", ADMIN, USER, {"change": "reconnect_cancel"}) in _changes(app)


def test_each_reconnect_write_requires_both_identity_capabilities(app, accounts, service):
    home, _ = _install(app, service)
    original = _registration(home)
    for capability in (
        Capability.COMMUNITY_IDENTITY_ENROLL_OWN,
        Capability.COMMUNITY_IDENTITY_KEYS_OWN,
    ):
        accounts.set_override(USER, capability, OverrideEffect.DENY)
        assert app.ok("GET", BASE, USER)["pendingReconnect"] is None
        attempts = (
            ("POST", BASE + "/start", {"confirmed": True}),
            ("POST", BASE + "/complete", {"confirmed": True, "state_id": NEW_STATE}),
            ("DELETE", BASE, None),
        )
        for method, route, body in attempts:
            assert app.send(method, route, USER, body).status_code == 403
        accounts.set_override(USER, capability, OverrideEffect.INHERIT)
    assert _registration(home) == original


def test_bound_key_recovery_cannot_be_replaced_by_reconnect(app, service):
    home, old = _install(app, service)
    _prepare_lost_key_recovery(app, old, bound=True)
    original = (home.root / MANIFEST_FILE).read_bytes()
    requests = list(service.requests)

    reply = app.send("POST", BASE + "/start", USER, {"confirmed": True})
    assert reply.status_code == 409
    assert app.ok("GET", BASE, USER)["pendingReconnect"] is None
    assert (home.root / MANIFEST_FILE).read_bytes() == original
    assert service.requests == requests


def test_reconnect_rejects_a_hosted_profile_for_another_installation(app, service, monkeypatch):
    home, old = _install(app, service)
    original = _registration(home)
    started = app.ok("POST", BASE + "/start", USER, {"confirmed": True})
    installation = service.authorize(started["authorizationUrl"])
    proper_profile = service.profile
    monkeypatch.setattr(
        service,
        "profile",
        lambda key: proper_profile(key) | {"installationId": old.installation_id},
    )
    body = {"state_id": NEW_STATE, "confirmed": True}

    assert code(app.send("POST", BASE + "/complete", USER, body)) == (409, "invalid_response")
    assert _registration(home) == original
    assert app.ok("GET", BASE, USER)["profile"]["contributorId"] == old.contributor_id

    monkeypatch.setattr(service, "profile", proper_profile)
    completed = app.ok("POST", BASE + "/complete", USER, body)
    assert completed["profile"]["installationId"] == installation
    assert completed["pendingReconnect"] is None
