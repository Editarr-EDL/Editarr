"""Queued Community submissions and sharing consent stay bound to their installer."""

from contextlib import contextmanager

import pytest

from scanner.db import CommunityOperationRow, CommunityPublicationRow
from scanner.integrations.community import publications
from scanner.integrations.community.client import CommunityClient
from scanner.integrations.community.publications import PublicationOutbox
from scanner.integrations.community.sharing import previews
from scanner.integrations.community.transport import CommunityFailure
from scanner.persistence.repository.repository_community import identity_connection
from tests.community_identity_users_support import SERVICE, transport
from tests.multi_user_access_support import USER
from tests.test_community_activity_access import activities as activities
from tests.test_community_activity_http import community as community
from tests.test_community_activity_http import preview, queue
from tests.test_stream_fingerprints import generated_streams as generated_streams


def test_reconnect_keeps_prior_submissions_and_cannot_restore_stale_sharing_consent(
    community, monkeypatch,
):
    app, service, homes, _scan, review = community
    _, queued = queue(app, USER, review)
    previous_operation = queued["operationId"]
    contributor = queued["contributorId"]
    preview_response = preview(app, USER, "review", review)
    assert preview_response.status_code == 200, preview_response.text
    old_approval = previews.records[preview_response.json()["previewId"]]
    home = homes[USER]

    def previous_publication(db):
        operation = db.get(CommunityOperationRow, previous_operation)
        evidence = db.get(CommunityPublicationRow, previous_operation)
        return (
            operation.installation_id, operation.state, operation.receipt, evidence.artifact_bytes,
            evidence.manifest_bytes, evidence.signature_bytes, evidence.error_code,
        )

    with app.accounts.factory() as db:
        original = previous_publication(db)
        assert identity_connection(db, home.credential_ref, SERVICE).sharing_enabled

    write_lock = publications.write_lock

    @contextmanager
    def projection_wins(db):
        # The old approval read the old signer before reconnect committed its connection row.
        started = app.ok("POST", "/api/community/reconnect/start", USER, {"confirmed": True})
        candidate_id = service.authorize(started["authorizationUrl"])
        service.contributors[candidate_id] = contributor
        app.ok(
            "POST", "/api/community/reconnect/complete", USER,
            {"confirmed": True, "state_id": "d" * 64},
        )
        with write_lock(db):
            yield

    monkeypatch.setattr(publications, "write_lock", projection_wins)
    with app.accounts.factory() as db:
        client = CommunityClient(db, home, transport(service))
        outbox = PublicationOutbox(client, request_bytes=3_000_000)
        with pytest.raises(CommunityFailure, match="identity_conflict"):
            outbox.queue(
                old_approval.prepared,
                consent_token=old_approval.prepared.consent_token,
                consent_version="original consent",
                operation_id=old_approval.operation_id,
                record_consent=True,
            )
        assert db.get(CommunityOperationRow, old_approval.operation_id) is None
        connection = identity_connection(db, home.credential_ref, SERVICE)
        assert connection.installation_id != original[0]
        assert connection.contributor_id == contributor
        assert not connection.sharing_enabled
        assert connection.consented_at is None and connection.consent_version is None

    context = app.ok("GET", f"/api/community/sharing/sources/review/{review}", USER)
    assert context["accessVerified"] is True
    (held,) = context["jobs"]
    assert (held["operationId"], held["contributorId"]) == (previous_operation, contributor)
    assert (held["state"], held["phase"], held["errorCode"]) == (
        "paused", "pending", "publication_installation_mismatch",
    )
    publication = f"/api/community/publications/{previous_operation}"
    assert app.ok("GET", publication, USER) == held
    assert app.ok("POST", publication + "/check", USER) == held
    assert app.ok("POST", publication + "/retry", USER, {"confirmed": True}) == held
    assert service.posts == []
    with app.accounts.factory() as db:
        assert previous_publication(db) == original
