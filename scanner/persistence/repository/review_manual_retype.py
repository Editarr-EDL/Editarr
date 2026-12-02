"""Let a saved manual filter switch between audio and video.

Detected and community filters keep the source their evidence came from. A manual
filter's source finding may be shared with duplicated reviews, so a type change
gives the filter a new manual finding instead of editing the shared one.
"""

from scanner.db import ScanFindingRow, ScanRow
from scanner.models import ReviewFilterInput, ReviewScanMembership
from scanner.repository import ReviewMembershipError

FIXED_TYPE_MESSAGE = (
    "Review filter provenance is immutable: only manual filters can change between audio and video"
)

_FINDING_FIELDS = (
    "source",
    "category",
    "subcategory",
    "severity",
    "mcf_channel",
    "mcf_comment",
    "label",
    "details",
    "group_key",
    "start_seconds",
    "end_seconds",
    "confidence",
    "edit_action",
    "selected",
)


def is_manual_retype(source_scan: ScanRow, previous, value: ReviewFilterInput) -> bool:
    """Whether `value` only changes the source of the saved manual filter `previous`."""
    return (
        source_scan.origin == "manual"
        and previous.community_source_id is None
        and value.community_source_id is None
        and value.source_scan_id == previous.source_scan_id
        and value.source_finding_id == previous.source_finding_id
        and value.source != previous.source
    )


def manual_retypes(db, review, filters: list[ReviewFilterInput]) -> list[ReviewFilterInput]:
    """Submitted filters that change a saved filter's source.

    Raises ReviewMembershipError when such a filter is not a manual one.
    """
    stored = {row.id: row for row in review.filters}
    changed = []
    for value in filters:
        previous = stored.get(value.id)
        if previous is None or previous.source == value.source:
            continue
        scan = db.get(ScanRow, previous.source_scan_id) if previous.source_scan_id else None
        if scan is None or not is_manual_retype(scan, previous, value):
            raise ReviewMembershipError(FIXED_TYPE_MESSAGE)
        changed.append(value)
    return changed


def with_retyped_memberships(
    db, memberships: list[ReviewScanMembership], retyped: list[ReviewFilterInput]
) -> list[ReviewScanMembership]:
    """Extend each manual scan and its membership to cover the filters' new types."""
    from scanner import repository as root

    for scan_id in dict.fromkeys(value.source_scan_id for value in retyped):
        values = [value for value in retyped if value.source_scan_id == scan_id]
        scan = db.get(ScanRow, scan_id)
        scan.scan_audio = scan.scan_audio or any(value.source == "audio" for value in values)
        scan.scan_video = scan.scan_video or any(value.source == "visual" for value in values)
        memberships = root._with_manual_membership(memberships, scan_id, values)
    return memberships


def unsaved_retyped_finding(source_scan: ScanRow, value: ReviewFilterInput) -> ScanFindingRow:
    """Build, without adding to the session, the manual finding a save would store."""
    values = value.model_dump(include=set(_FINDING_FIELDS))
    values["edit_action"] = value.edit_action.value
    return ScanFindingRow(
        scan_id=source_scan.id, manually_added=True, manually_edited=False, **values
    )


def retyped_manual_finding(db, source_scan: ScanRow, value: ReviewFilterInput) -> ScanFindingRow:
    """Store a new manual finding for a retyped filter, leaving shared findings intact.

    Only saves call this; previews validate with `unsaved_retyped_finding`.
    """
    finding = unsaved_retyped_finding(source_scan, value)
    db.add(finding)
    db.flush()
    return finding


def checked_provenance(db, source_scan: ScanRow, previous, value: ReviewFilterInput, validate_only):
    """Reject provenance changes other than a manual filter's type change.

    Returns the value to store and, for a previewed type change, the unsaved finding to
    validate against. A save instead stores the new finding and points `value` at it.
    """
    from .review_filter_tracking import cue_provenance

    if previous is None or (value.source_scan_id, value.source_finding_id, value.source) == (
        previous.source_scan_id,
        previous.source_finding_id,
        previous.source,
    ):
        return value, None
    if is_manual_retype(source_scan, previous, value):
        if validate_only:
            return value, unsaved_retyped_finding(source_scan, value)
        finding = retyped_manual_finding(db, source_scan, value)
        return value.model_copy(update={"source_finding_id": finding.id}), None
    if (value.source_scan_id, value.source_finding_id) == cue_provenance(previous):
        raise ReviewMembershipError(FIXED_TYPE_MESSAGE)
    raise ReviewMembershipError("Review filter provenance is immutable")
