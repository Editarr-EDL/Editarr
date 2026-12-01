"""Reconcile an uncertain reconnect with candidate signatures and local confirmation."""

import asyncio

import pytest

from scanner.integrations.community.client import CommunityClient
from scanner.integrations.community.reconnect import CommunityReconnect
from scanner.integrations.community.transport import CommunityFailure
from scanner.security.community_reconnect import RECONNECT_BOUND_SECONDS
from tests.community_identity_support import identity_home
from tests.community_identity_users_support import MockService, transport
from tests.test_community_rotation import context as context

FIRST = "a" * 64
NEW = "b" * 64
ENROLLMENT = "/v1/enrollments/complete"
PROFILE = "/v1/identity"


def _reconnect(context):
    db, root = context
    clock = [1000]
    service = MockService()
    client = CommunityClient(db, identity_home(root), transport(service), clock=lambda: clock[0])
    return CommunityReconnect(client), service, clock


def test_rejected_reference_accepts_fresh_discord_confirmation_for_the_same_candidate(context):
    reconnect, service, _ = _reconnect(context)
    first = reconnect.start()
    candidate = service.authorize(first["authorizationUrl"])
    original_id = first["identity"]["installationId"]
    service.reject = {
        ENROLLMENT: (400, "invalid_enrollment_proof"), PROFILE: (401, "key_inactive"),
    }

    with pytest.raises(CommunityFailure, match="enrollment_expired"):
        asyncio.run(reconnect.complete(FIRST))

    retry = reconnect.start()
    assert retry["identity"]["installationId"] == original_id
    assert retry["pendingReconnect"]["stateId"] == FIRST
    assert retry["pendingReconnect"]["canReauthorize"] is True
    assert retry["authorizationUrl"] == first["authorizationUrl"]
    assert service.authorize(retry["authorizationUrl"]) == candidate
    service.reject.pop(ENROLLMENT)
    result = asyncio.run(reconnect.complete(NEW))
    assert result["identity"]["installationId"] == candidate
    assert result["pendingReconnect"] is None


def test_expired_committed_reconnect_requires_retry_of_the_original_confirmation(context):
    reconnect, service, clock = _reconnect(context)
    first = reconnect.start()
    candidate = service.authorize(first["authorizationUrl"])
    service.lose.add(ENROLLMENT)
    with pytest.raises(CommunityFailure, match="network_unavailable"):
        asyncio.run(reconnect.complete(FIRST))
    clock[0] += RECONNECT_BOUND_SECONDS + 1
    assert reconnect.start()["pendingReconnect"]["canReauthorize"] is True

    with pytest.raises(CommunityFailure, match="handoff_conflict"):
        asyncio.run(reconnect.complete(NEW))

    unchanged = reconnect.client.status()
    assert unchanged["identity"] == first["identity"]
    assert unchanged["pendingReconnect"]["stateId"] == FIRST
    assert service.requests[-1] == (PROFILE, candidate, "")
    result = asyncio.run(reconnect.complete(FIRST))
    assert result["identity"]["installationId"] == candidate
    assert result["pendingReconnect"] is None
    assert service.requests[-1] == (PROFILE, candidate, "")


def test_reconnect_requires_a_connected_identity_and_blocks_detach_while_pending(context):
    reconnect, service, _ = _reconnect(context)
    reconnect.start()
    with pytest.raises(CommunityFailure, match="reconnect_pending"):
        reconnect.client.disconnect()
    assert reconnect.cancel()["connected"] is True

    assert reconnect.client.disconnect()["connected"] is False
    with pytest.raises(CommunityFailure, match="not_connected"):
        reconnect.start()
    assert service.requests == []
