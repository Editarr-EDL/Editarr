"""Clip links survive scan persistence, review creation, saves, and duplication."""

import uuid

from scanner import repository
from scanner.db import MediaItemRow, ScanRow
from scanner.models import (
    FindingCreate,
    McfCategoryFamily,
    NewManualReviewFilter,
    ReviewCreate,
    ReviewDuplicate,
    ReviewSave,
    ReviewScanMembership,
)
from tests.review_repository_support import review_db

LINK = "4f0c2d0e-8a1f-4d8e-9a55-0e7f1c2b3a4d"


def _visual(subcategory, start, link_id=None):
    return FindingCreate(
        video_id="scan",
        category=McfCategoryFamily.VIOLENCE,
        subcategory=subcategory,
        start_seconds=start,
        end_seconds=start + 2,
        confidence=0.9,
        source="visual",
        link_id=link_id,
    )


def _prepared(db, tmp_path, monkeypatch):
    media_path = tmp_path / "movie.mkv"
    media_path.write_bytes(b"video")
    db.get(MediaItemRow, "media").path = str(media_path)
    scan = db.get(ScanRow, "scan")
    scan.source_path = scan.resolved_local_path = str(media_path)
    scan.scan_video = True
    db.commit()
    monkeypatch.setattr(repository, "get_video_duration", lambda _path: 100.0)
    repository.create_scan_findings_batch(
        db,
        "scan",
        [_visual("gore", 10, LINK), _visual("choking", 10, LINK), _visual("punching", 30)],
    )


def test_links_round_trip_from_scan_findings_to_review_responses(tmp_path, monkeypatch):
    with review_db() as db:
        _prepared(db, tmp_path, monkeypatch)
        findings = repository.get_scan_findings(db, "scan").model_dump(mode="json")["findings"]
        assert {item["subcategory"]: item["link_id"] for item in findings} == {
            "swearing": None,
            "gore": LINK,
            "choking": LINK,
            "punching": None,
        }

        manual = NewManualReviewFilter(
            id=str(uuid.uuid4()),
            source="visual",
            category="violence",
            subcategory="kicking",
            start_seconds=50,
            end_seconds=51,
            edit_action="skip",
            label="manual",
            details=None,
            group_key=None,
        )
        review = repository.create_saved_review(
            db,
            media_item_id="media",
            media_source_id=None,
            data=ReviewCreate(
                name="Linked review",
                memberships=[ReviewScanMembership(scan_id="scan", role="both")],
                new_manual_filters=[manual],
            ),
        )
        response = review.model_dump(mode="json")["filters"]
        assert {item["subcategory"]: item["link_id"] for item in response} == {
            "swearing": None,
            "gore": LINK,
            "choking": LINK,
            "punching": None,
            "kicking": None,
        }

        # Clients need not echo links, and cannot forge one; an edit keeps the link.
        echoed = []
        for value in review.filters:
            data = value.model_dump(exclude={"link_id"})
            if data["subcategory"] == "gore":
                data["start_seconds"] = 10.5
            if data["subcategory"] == "punching":
                data["link_id"] = "forged"
            echoed.append(data)
        saved = repository.save_saved_review(
            db,
            review.id,
            ReviewSave(
                revision=review.revision,
                name=review.name,
                memberships=review.memberships,
                filters=echoed,
                mcf_document=review.mcf_document,
                synchronization=review.synchronization,
                policy_owner_id=review.policy_owner_id,
                policy_revision=review.policy_revision,
            ),
        )
        links = {value.subcategory.value: value.link_id for value in saved.filters}
        assert links == {
            "swearing": None,
            "gore": LINK,
            "choking": LINK,
            "punching": None,
            "kicking": None,
        }

        copied = repository.duplicate_saved_review(
            db,
            saved.id,
            ReviewDuplicate(
                name="Copy",
                revision=saved.revision,
                policy_revision=saved.policy_revision,
                policy_owner_id=saved.policy_owner_id,
            ),
        )
        assert {value.subcategory.value: value.link_id for value in copied.filters} == links
