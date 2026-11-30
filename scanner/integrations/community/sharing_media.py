"""Resolve a sharing association from the authorized source item only."""

from dataclasses import replace
from typing import Literal

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.orm import Session

from scanner.modeling.community_work_identity import WorkIdentityRequired, work_identity
from scanner.modeling.media_identity import MediaIdentity
from scanner.modeling.model_catalog import JellyfinMediaItem

from .find_targets import bound_jellyfin_item
from .transport import CommunityFailure

_MEDIA_IDENTITY = TypeAdapter(MediaIdentity)
AssociationSource = Literal["confirmed", "jellyfin"]


def catalog_item(db: Session, media: dict) -> JellyfinMediaItem | None:
    """Load the source item on the configured Jellyfin server, when available."""
    try:
        item = bound_jellyfin_item(db, media["server_id"], media["jellyfin_id"])
    except CommunityFailure as error:
        if error.code not in {"invalid_target", "target_unavailable"}:
            raise
        return None
    finally:
        db.rollback()
    if item is not None and item.item_type.casefold() == media["item_type"].casefold():
        return item
    return None


def _shareable_identity(
    media: dict,
    identity: MediaIdentity | None,
    *,
    provenance: str,
    title: str,
) -> MediaIdentity | None:
    if (
        identity is None
        or identity.input_requirement is not None
        or identity.entity_type != media["item_type"].casefold()
    ):
        return None
    expected_type = "series" if identity.entity_type == "episode" else "movie"
    candidates = identity.series_identifiers if expected_type == "series" else identity.identifiers
    providers = {}
    for alias in candidates:
        if not (
            alias.entity_type == expected_type
            and alias.provenance == provenance
            and len(alias.value) <= 12
            and alias.value.isascii()
            and alias.value.isdigit()
            and int(alias.value) > 0
        ):
            continue
        if alias.provider in providers and providers[alias.provider] != alias:
            return None
        providers[alias.provider] = alias
    aliases = tuple(providers.values())
    result = replace(
        identity,
        identifiers=aliases if expected_type == "movie" else (),
        series_identifiers=aliases if expected_type == "series" else (),
    )
    try:
        work_identity(result, title=title, year=None)
    except WorkIdentityRequired:
        return None
    return result


def confirmed_association(media: dict) -> MediaIdentity | None:
    """Read a valid, explicitly confirmed association stored on the source item."""
    stored = media.get("confirmed_identity_json")
    if not stored:
        return None
    try:
        identity = _MEDIA_IDENTITY.validate_json(stored)
    except ValidationError:
        return None
    return _shareable_identity(media, identity, provenance="user_confirmed", title=media["name"])


def catalog_association(media: dict, item: JellyfinMediaItem | None) -> MediaIdentity | None:
    """Use Jellyfin movie IDs or a matched series ID with aired episode numbering."""
    if item is None:
        return None
    provenance = "jellyfin.series" if item.item_type.casefold() == "episode" else "jellyfin.item"
    return _shareable_identity(media, item.media_identity, provenance=provenance, title=item.name)


def suggested_association(
    db: Session,
    media: dict,
) -> tuple[MediaIdentity | None, AssociationSource | None]:
    """Return the preferred association without persisting or publishing it."""
    saved = confirmed_association(media)
    if saved is not None:
        return saved, "confirmed"
    matched = catalog_association(media, catalog_item(db, media))
    return (matched, "jellyfin") if matched is not None else (None, None)
