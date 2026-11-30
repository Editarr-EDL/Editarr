"""User-confirmed Discord reenrollment and lost-response reconciliation."""

import copy
import re
from contextlib import contextmanager

from scanner.persistence.repository.repository_community import load_local_identity
from scanner.runtime.maintenance import DatabaseMaintenance
from scanner.security.community_reconnect import (
    RECONNECT_BOUND_SECONDS,
    RECONNECT_GRANT_SECONDS,
    activate_reconnect,
    candidate_identity,
    new_reconnect,
    save_reconnect,
)
from scanner.security.private_identity_files import locked, private_directory

from .enrollment import enrollment_authorization, signed_enrollment_body
from .transport import CommunityFailure

_REAUTH_ERRORS = {"enrollment_conflict", "invalid_enrollment", "invalid_enrollment_proof"}


def public_reconnect(identity, now: int) -> dict | None:
    record = identity.reconnect
    if record is None:
        return None
    return {
        "installationId": record["installationId"],
        "keyId": candidate_identity(record).key_id,
        "stateId": record["stateId"],
        "expiresAt": record["expiresAt"],
        "canReauthorize": record["stateId"] is not None and record["expiresAt"] <= now,
    }


@contextmanager
def reconnect_lock(home):
    """Serialize reconnect and detachment with key operations for this identity."""
    root = private_directory(home)
    with (
        DatabaseMaintenance(home.data_dir).worker_lease(),
        locked(root, lock_name="rotation.lock", blocking=False),
    ):
        yield


class CommunityReconnect:
    def __init__(self, client):
        self.client = client
        self.endpoint = client.transport.endpoint

    def _identity(self):
        identity = load_local_identity(self.client.db, self.client.home, recovery=True)
        if not identity.service_url or not identity.contributor_id or self.client.disconnected():
            raise CommunityFailure("not_connected")
        if identity.service_url != self.endpoint.url:
            raise CommunityFailure("wrong_service")
        if identity.pending_replacement is not None:
            raise CommunityFailure("rotation_pending")
        recovery = identity.recovery
        if recovery and recovery["state"] == "pending" and recovery["stateId"]:
            raise CommunityFailure("recovery_pending")
        state = identity.client_state or {}
        pending = state.get("pending")
        if pending and pending["expires_at"] > int(self.client.clock()):
            raise CommunityFailure("operation_conflict")
        return identity

    def start(self) -> dict:
        """Prepare a fresh signing key, or reopen its hosted Discord enrollment."""
        with reconnect_lock(self.client.home):
            identity = self._identity()
            now = int(self.client.clock())
            if identity.reconnect is None:
                # Finish any prior filesystem-to-database projection before journaling another.
                self.client._project(identity)
                identity = save_reconnect(
                    self.client.home, identity, new_reconnect(self.endpoint.audience, now)
                )
            record = identity.reconnect
            if record["stateId"] is not None and record["expiresAt"] > now:
                return self.client.status()
            if record["stateId"] is None and record["expiresAt"] <= now:
                record = record | {"expiresAt": now + RECONNECT_GRANT_SECONDS}
                identity = save_reconnect(self.client.home, identity, record)
            return self.client.status() | {
                "authorizationUrl": enrollment_authorization(
                    self.endpoint, candidate_identity(record), record["secret"]
                )
            }

    def cancel(self) -> dict:
        """Abandon a candidate before sending a signed confirmation."""
        with reconnect_lock(self.client.home):
            identity = self._identity()
            record = identity.reconnect
            if record is None:
                raise CommunityFailure("reconnect_not_pending")
            if record["stateId"] is not None:
                raise CommunityFailure("reconnect_confirmation_pending")
            save_reconnect(self.client.home, identity, None)
            return self.client.status()

    def _transport(self, identity):
        transport = copy.copy(self.client.transport)

        def before_send():
            current = self._identity()
            if current.reconnect != identity.reconnect:
                raise CommunityFailure("reconnect_not_pending")

        transport.before_send = before_send
        return transport

    async def _probe(self, identity):
        try:
            return await self._transport(identity).request(
                "GET", "/v1/identity", identity=candidate_identity(identity.reconnect),
            )
        except CommunityFailure as error:
            if error.code != "key_inactive":
                raise
            return None

    def _accept(self, identity, profile):
        active = activate_reconnect(self.client.home, identity, profile)
        self.client._project(active)
        return self.client.status()

    async def complete(self, state_id: str) -> dict:
        """Verify Discord ownership and enroll, or recover a committed lost response."""
        if not isinstance(state_id, str) or not re.fullmatch(r"[0-9a-f]{64}", state_id):
            raise CommunityFailure("invalid_handoff")
        with reconnect_lock(self.client.home):
            identity = self._identity()
            record = identity.reconnect
            if record is None:
                if (identity.reconnected_from or {}).get("state_id") == state_id:
                    return self.client.status()
                raise CommunityFailure("reconnect_not_pending")
            now = int(self.client.clock())
            previous_state = record["stateId"]
            if previous_state is None and record["expiresAt"] <= now:
                raise CommunityFailure("enrollment_expired")
            if previous_state and record["expiresAt"] <= now:
                profile = await self._probe(identity)
                if profile is not None:
                    if previous_state != state_id:
                        raise CommunityFailure("handoff_conflict")
                    return self._accept(identity, profile)
                if previous_state == state_id:
                    raise CommunityFailure("enrollment_expired")
            elif previous_state not in {None, state_id}:
                raise CommunityFailure("handoff_conflict")
            if previous_state != state_id:
                record = record | {"stateId": state_id, "expiresAt": now + RECONNECT_BOUND_SECONDS}
                identity = save_reconnect(self.client.home, identity, record)
            candidate = candidate_identity(record)
            try:
                response = await self._transport(identity).request(
                    "POST", "/v1/enrollments/complete", identity=candidate,
                    body=signed_enrollment_body(candidate, state_id, record["secret"]),
                    operation_id=state_id,
                )
            except CommunityFailure as error:
                if error.code not in _REAUTH_ERRORS:
                    raise
                profile = await self._probe(identity)
                if profile is not None:
                    return self._accept(identity, profile)
                # An authorized new handoff can reuse this candidate; never discard one sent.
                save_reconnect(self.client.home, identity, record | {"expiresAt": now})
                raise CommunityFailure("enrollment_expired") from error
            return self._accept(identity, response)
