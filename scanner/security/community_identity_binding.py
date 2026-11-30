"""Whether a database's community connection belongs to a signing identity."""

from .community_identity import InstallationIdentity


def previous_reconnect_binding(
    identity: InstallationIdentity,
    *,
    installation_id: str | None,
    contributor_id: str | None,
    service_url: str,
    key_id: str | None,
) -> bool:
    """Recognize the exact old row while projecting an activated reconnect."""
    previous = identity.reconnected_from
    return bool(
        previous
        and service_url == identity.service_url
        and (installation_id, key_id, contributor_id) == (
            previous["installation_id"], previous["key_id"], previous["contributor_id"],
        )
    )


def projects_identity(
    identity: InstallationIdentity,
    *,
    installation_id: str | None,
    contributor_id: str | None,
    service_url: str,
    key_id: str | None,
) -> bool:
    """Whether an enrolled connection row records `identity`.

    The row may still name the old key of a completed rotation or recovery whose
    new key it has not yet recorded. Any other key is a different generation.
    """
    if previous_reconnect_binding(
        identity, installation_id=installation_id, contributor_id=contributor_id,
        service_url=service_url, key_id=key_id,
    ):
        return True
    if (installation_id, service_url) != (
        identity.installation_id,
        identity.service_url or (service_url if identity.contributor_id is None else None),
    ) or contributor_id not in {None, identity.contributor_id}:
        return False
    change = identity.rotation or identity.recovery
    return key_id == identity.key_id or bool(
        change
        and change["state"] == "completed"
        and key_id == change.get("localOldKeyId", change["oldKeyId"])
    )
