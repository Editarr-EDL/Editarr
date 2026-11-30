"""Resolve draft preview padding from the scan's or saved cue's timing basis."""

from sqlalchemy import select

from scanner.db import ReviewFilterRow
from scanner.persistence.repository.review_audio_padding import can_pad_audio_finding


def draft_padding(db, review_id, scan, finding, requested_padding: float) -> float:
    """Keep the saved timing basis for an existing cue, even if its scan changed later."""
    if review_id is not None:
        stored = db.scalar(
            select(ReviewFilterRow.audio_padding_eligible).where(
                ReviewFilterRow.review_id == review_id,
                ReviewFilterRow.source_scan_id == scan.id,
                ReviewFilterRow.source_finding_id == finding.id,
            )
        )
        if stored is not None:
            return requested_padding if stored else 0.0
    return requested_padding if can_pad_audio_finding(scan, finding) else 0.0
