"""Authorize a review's interactive playback when it starts and while its session lasts."""

from __future__ import annotations

import time

from sqlalchemy.orm import Session

from scanner import api as root
from scanner.db import SavedReviewRow
from scanner.persistence.repository.review_access import (
    PREVIEW,
    VIEW,
    ReviewAccess,
    not_found,
    review_facts,
)
from scanner.persistence.repository.review_version_evidence import review_file_matches
from scanner.runtime.review_playback_sessions import ReviewPlaybackSession
from scanner.security.access.authorization import require
from scanner.security.access.decisions import Allowed
from scanner.security.access.evaluator import decide
from scanner.security.access.grants import PrincipalAccess

# Segment requests are frequent; recheck library access at most this often per session.
# A permission change (new revision) is rechecked on the next request.
REAUTHORIZE_SECONDS = 5.0


def _owner_required():
    return root._review_http_error(
        "review_owner_required", "Only the review's owner can play it interactively", 403
    )


def _version_changed():
    return root._review_http_error(
        "target_changed", "The review's media version has changed or is unavailable", 409
    )


def playback_target(caller: ReviewAccess, review_id: str) -> tuple[str, str | None]:
    """Authorize the owner's preview of the review's bound media version.

    Returns the Jellyfin item and media source to play. The current catalog file must
    still be the review's pinned version, so a replacement that kept its Jellyfin IDs
    cannot play against the original filter times.
    """
    from scanner.repository import get_saved_review

    from .review_targets import capture_target

    user_id = int(caller.access.principal.user_id)
    caller.visible(review_id)
    target = capture_target(caller, get_saved_review(caller.db, review_id).target)
    source = target.source

    def operation(db: Session, source_id: str) -> tuple[str, str | None]:
        row = db.get(SavedReviewRow, source_id)
        if row.owner_id is None or int(row.owner_id) != user_id:
            raise _owner_required()
        if (row.media_item.jellyfin_id, row.media_source_id) != (
            source.item_id,
            source.media_source_id or "",
        ):
            raise not_found()
        if review_file_matches(db, source_id, target.media.resolved_path) is False:
            raise _version_changed()
        return source.item_id, source.media_source_id or None

    return caller.run(
        review_id,
        PREVIEW,
        operation,
        prepared=target,
        capture_review_media=True,
        store_prepared=False,
    )


def reauthorize(db: Session, access: PrincipalAccess, session: ReviewPlaybackSession) -> None:
    """Recheck the owner's preview and media access for a live session.

    Raises the same 404/403 denials as other review routes. Rechecks are cached for
    `REAUTHORIZE_SECONDS` unless the caller's permission revision changed.
    """
    revision = int(access.principal.permission_revision)
    now = time.monotonic()
    if (
        session.authorized_revision == revision
        and now - session.authorized_at < REAUTHORIZE_SECONDS
    ):
        return
    caller = ReviewAccess(db, access, session.login_session_id)
    facts = review_facts(db, session.review_id)
    if (
        facts is None
        or facts.owner is None
        or int(facts.owner.user_id) != session.user_id
        or facts.media.item_key != session.item_id
    ):
        raise not_found()
    target = caller.ref(facts)
    if not isinstance(decide(access, VIEW, target), Allowed):
        raise not_found()
    require(access, PREVIEW, target)
    session.authorized_at, session.authorized_revision = now, revision
