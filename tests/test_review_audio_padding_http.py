"""Review audio padding through authenticated preview, save and download routes."""

import json

import pytest

from scanner import repository
from scanner.db import CommunityImportRow, CommunityImportTargetRow, ScanFindingRow, ScanRow
from scanner.formats.videoskip import parse_videoskip
from scanner.mcf import parse_mcf_content
from scanner.models import JellyfinMediaItem
from scanner.security.access.capability_ids import Capability as C
from scanner.security.access.overrides import OverrideEffect
from tests.multi_user_access_support import USER
from tests.test_review_access_http import app as app


def _create_review(app, *, raw: bool):
    """Create a public-route review with audio cues near both playback boundaries."""
    scan_id, _ = app.seed_scan(USER, "padding-review", status="complete")
    with app.accounts.factory() as db:
        scan = db.get(ScanRow, scan_id)
        scan.scan_audio = True
        scan.audio_findings_unpadded = raw
        scan.duration_seconds = 60
        item = scan.media_item
        item_id = item.jellyfin_id
        app.items[item_id] = JellyfinMediaItem(
            id=item_id,
            library_id=item.library_id,
            name=item.name,
            item_type="Movie",
            path=scan.source_path,
            duration_seconds=60,
        )
        for start, end, source, edited in (
            (0.05, 0.2, "audio", False),
            (10, 11, "visual", False),
            (20, 20.5, "audio", True),
            (59.8, 59.85, "audio", False),
        ):
            audio = source == "audio"
            db.add(
                ScanFindingRow(
                    scan_id=scan_id,
                    source=source,
                    start_seconds=start,
                    end_seconds=end,
                    category="language" if audio else "violence",
                    subcategory="swearing" if audio else "violence",
                    severity="medium",
                    edit_action="mute" if audio else "skip",
                    manually_edited=edited,
                    selected=True,
                )
            )
        db.commit()
    target = f"/api/library-items/{item_id}/reviews"
    response = app.send(
        "POST",
        target,
        app.accounts.unsafe_cookie(USER),
        {
            "name": "Padding Review",
            "memberships": [{"scan_id": scan_id, "role": "both"}],
            "audio_padding_seconds": 0.1,
        },
    )
    assert response.status_code == 201, response.text
    return target, scan_id, response.json()


def _save_body(review):
    """Build the save request from the stored unpadded review draft."""
    fields = ("revision", "name", "memberships", "mcf_document", "synchronization")
    return {key: review[key] for key in fields} | {
        "filters": review["base_filters"],
        "filter_basis": "base",
    }


def _draft_preview(review, cue, padding):
    fields = (
        "source_scan_id",
        "source_finding_id",
        "source",
        "edit_action",
        "start_seconds",
        "end_seconds",
    )
    return {key: cue[key] for key in fields} | {
        "review_id": review["id"],
        "audio_padding_seconds": padding,
    }


@pytest.fixture
def mute_renders(monkeypatch):
    """Record the range received by the renderer behind the preview endpoints."""
    rendered = []

    def render(_media, start, end, **_options):
        rendered.append((start, end))
        return b"audio"

    monkeypatch.setattr(repository, "render_mute_preview", render)
    return rendered


def test_padding_clamps_audio_preview_and_export_at_the_same_bounds(app, mute_renders):
    from scanner.http import review_export_api

    app.client.app.include_router(review_export_api.router)
    target, scan_id, review = _create_review(app, raw=True)
    route = f"/api/reviews/{review['id']}"
    headers = app.accounts.unsafe_cookie(USER)
    assert [cue["audio_padding_eligible"] for cue in review["base_filters"]] == [
        True,
        False,
        False,
        True,
    ]
    unchanged = [(cue["start_seconds"], cue["end_seconds"]) for cue in review["base_filters"]]
    assert unchanged == [(0.05, 0.2), (10, 11), (20, 20.5), (59.8, 59.85)]

    for padding, expected in (
        (0.45, [(0, 0.65), (10, 11), (20, 20.5), (59.35, 60)]),
        (0, unchanged),
    ):
        early, late = review["base_filters"][0], review["base_filters"][-1]
        for cue, interval in ((early, expected[0]), (late, expected[-1])):
            draft = app.send(
                "POST", target + "/preview", headers, _draft_preview(review, cue, padding)
            )
            assert draft.status_code == 200, draft.text
            assert mute_renders[-1] == pytest.approx(interval)
        previous = review
        save = _save_body(review)
        save["mcf_document"] = review["mcf_document"] | {"material_end_seconds": 60}
        saved = app.send("PUT", route, headers, save | {"audio_padding_seconds": padding})
        assert saved.status_code == 200, saved.text
        review = saved.json()
        assert review["audio_padding_seconds"] == padding
        for key in ("revision", "edl_content_revision", "mcf_content_revision"):
            assert review[key] == previous[key] + 1
        assert [
            (cue["start_seconds"], cue["end_seconds"]) for cue in review["base_filters"]
        ] == unchanged

        for cue, interval in ((early, expected[0]), (late, expected[-1])):
            preview = app.send("GET", route + f"/filters/{cue['id']}/mute-preview", headers)
            assert preview.status_code == 200, preview.text
            assert mute_renders[-1] == pytest.approx(interval)

        edl = app.send(
            "POST", route + "/exports/edl/download", headers, {"revision": review["revision"]}
        )
        assert edl.status_code == 200, edl.text
        assert [line for line in edl.text.splitlines() if not line.startswith("#")] == [
            f"{start:.3f} {end:.3f} {action}"
            for (start, end), action in zip(expected, [1, 3, 1, 1], strict=True)
        ]
        for kind, parse in (("mcf", parse_mcf_content), ("videoskip", parse_videoskip)):
            response = app.send(
                "POST",
                route + f"/exports/{kind}/download",
                headers,
                {"revision": review["revision"]},
            )
            assert response.status_code == 200, response.text
            document = parse(response.content)
            cues = document.entries if kind == "mcf" else document.cues
            assert [(cue.start_seconds, cue.end_seconds) for cue in cues] == expected

    scan = app.send("GET", f"/api/scans/{scan_id}/findings", headers)
    assert scan.status_code == 200, scan.text
    assert [
        (cue["start_seconds"], cue["end_seconds"]) for cue in scan.json()["findings"]
    ] == unchanged


@pytest.fixture
def mixed_cut_review(app):
    """Save a review with a 50-second import approved for the local 60-second cut."""
    from scanner.http import review_export_api

    app.client.app.include_router(review_export_api.router)
    target, local_id, review = _create_review(app, raw=True)
    imported_id, _ = app.seed_scan(USER, "shorter-community-cut", status="complete")
    with app.accounts.factory() as db:
        local = db.get(ScanRow, local_id)
        imported = db.get(ScanRow, imported_id)
        imported.media_item_id = local.media_item_id
        imported.scan_number = 2
        imported.origin = "imported"
        imported.duration_seconds = 50
        approved = CommunityImportRow(
            id="shorter-import", scan_id=imported_id, service_url="https://community.example",
            contribution_id="contribution", revision_id="revision", digest="sha256:" + "a" * 64,
            author_id="author", artifact_type="mcf", artifact_bytes=b"artifact",
            manifest_bytes=b"manifest", signature_bytes=b"signature",
        )
        db.add(approved)
        db.flush()
        db.add(CommunityImportTargetRow(
            import_id=approved.id, media_item_id=local.media_item_id, media_source_id="",
            resolved_local_path=local.resolved_local_path, review_required=False,
            target_evidence_json=json.dumps({
                "selected_channels": ["video"],
                "media": {"release": {"duration": {"source": "file_probe", "seconds": 60}}},
            }),
        ))
        db.commit()

    route = f"/api/reviews/{review['id']}"
    headers = app.accounts.unsafe_cookie(USER)
    save = _save_body(review) | {"audio_padding_seconds": 0.45}
    save["memberships"] = [*review["memberships"], {"scan_id": imported_id, "role": "video"}]
    save["mcf_document"] = review["mcf_document"] | {"material_end_seconds": 60}
    saved = app.send("PUT", route, headers, save)
    assert saved.status_code == 200, saved.text
    return target, imported_id, saved.json()


def test_padding_uses_approved_playback_runtime_for_mixed_review(
    app, mute_renders, mixed_cut_review
):
    target, imported_id, review = mixed_cut_review
    route = f"/api/reviews/{review['id']}"
    headers = app.accounts.unsafe_cookie(USER)
    late = review["base_filters"][-1]
    assert (late["start_seconds"], late["end_seconds"]) == (59.8, 59.85)
    assert late["audio_padding_eligible"]

    for method, path, payload in (
        ("POST", target + "/preview", _draft_preview(review, late, 0.45)),
        ("GET", route + f"/filters/{late['id']}/mute-preview", None),
    ):
        preview = app.send(method, path, headers, payload)
        assert preview.status_code == 200, preview.text
        assert mute_renders[-1] == pytest.approx((59.35, 60))

    edl = app.send(
        "POST", route + "/exports/edl/download", headers, {"revision": review["revision"]}
    )
    assert edl.status_code == 200, edl.text
    assert "59.350 60.000 1" in edl.text.splitlines()
    for kind, parse in (("mcf", parse_mcf_content), ("videoskip", parse_videoskip)):
        result = app.send(
            "POST", route + f"/exports/{kind}/download", headers, {"revision": review["revision"]}
        )
        assert result.status_code == 200, result.text
        document = parse(result.content)
        cues = document.entries if kind == "mcf" else document.cues
        assert (cues[-1].start_seconds, cues[-1].end_seconds) == (59.35, 60)

    with app.accounts.factory() as db:
        assert db.get(ScanRow, imported_id).duration_seconds == 50


@pytest.mark.parametrize("kind", ["edl", "mcf"])
def test_retained_padding_uses_captured_playback_runtime(app, mixed_cut_review, kind):
    from scanner.db import MediaItemExportRow
    from scanner.persistence.repository.export_retained import prepare_retained_export

    _target, _imported_id, review = mixed_cut_review
    published = app.send(
        "POST", f"/api/reviews/{review['id']}/exports/{kind}", app.accounts.unsafe_cookie(USER),
        {"revision": review["revision"]},
    )
    assert published.status_code == 200, published.text
    with app.accounts.factory() as db:
        row = db.get(MediaItemExportRow, published.json()["id"])
        snapshot = json.loads(row.snapshot_json)
        assert snapshot["duration_seconds"] == 60
        assert {entry["scan"]["duration_seconds"] for entry in snapshot["review"]["scans"]} == {
            50,
            60,
        }
        assert prepare_retained_export(db, row, snapshot) == row.content_bytes


def test_padding_edits_require_timing_permission(app, mute_renders):
    target, _scan_id, review = _create_review(app, raw=True)
    route = f"/api/reviews/{review['id']}"
    for capability in (C.REVIEWS_TIMING_EDIT_OWN, C.REVIEWS_FILTERS_EDIT_OWN):
        app.accounts.set_override(USER, capability, OverrideEffect.DENY)
    headers = app.accounts.unsafe_cookie(USER)
    cue = review["base_filters"][0]

    preview = app.send("POST", target + "/preview", headers, _draft_preview(review, cue, 0.1))
    assert preview.status_code == 200, preview.text
    assert mute_renders == [pytest.approx((0, 0.3))]
    preview_edit = app.send("POST", target + "/preview", headers, _draft_preview(review, cue, 0.45))
    assert preview_edit.status_code == 403, preview_edit.text
    assert len(mute_renders) == 1

    unchanged = app.send("PUT", route, headers, _save_body(review))
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["revision"] == review["revision"]
    change = app.send("PUT", route, headers, _save_body(review) | {"audio_padding_seconds": 0})
    assert change.status_code == 403, change.text
    assert app.send("GET", route, headers).json()["audio_padding_seconds"] == 0.1

    defaults = app.send("GET", "/api/review-defaults/audio-padding", headers)
    assert defaults.status_code == 200, defaults.text
    default_padding = defaults.json()["audio_padding_seconds"]
    explicit = app.send(
        "POST", target, headers, {"name": "Custom", "audio_padding_seconds": default_padding + 1}
    )
    assert explicit.status_code == 403, explicit.text
    inherited = app.send("POST", target, headers, {"name": "Inherited"})
    assert inherited.status_code == 201, inherited.text
    assert inherited.json()["audio_padding_seconds"] == default_padding


def test_padding_only_previews_use_saved_retimed_cues_with_timing_permission(app, mute_renders):
    target, _scan_id, review = _create_review(app, raw=True)
    route = f"/api/reviews/{review['id']}"
    headers = app.accounts.unsafe_cookie(USER)
    save = _save_body(review)
    save["filters"][0] |= {"start_seconds": 0.5, "end_seconds": 0.6}
    saved = app.send("PUT", route, headers, save)
    assert saved.status_code == 200, saved.text
    review = saved.json()
    cue = review["filters"][0]
    assert cue["audio_padding_eligible"]

    app.accounts.set_override(USER, C.REVIEWS_CUES_EDIT_OWN, OverrideEffect.DENY)
    changed_padding = _draft_preview(review, cue, 0.3)
    preview = app.send("POST", target + "/preview", headers, changed_padding)
    assert preview.status_code == 200, preview.text
    assert mute_renders == [pytest.approx((0.2, 0.9))]

    edited_cue = app.send(
        "POST", target + "/preview", headers, changed_padding | {"start_seconds": 0.4}
    )
    assert edited_cue.status_code == 403, edited_cue.text
    app.accounts.set_override(USER, C.REVIEWS_TIMING_EDIT_OWN, OverrideEffect.DENY)
    denied = app.send("POST", target + "/preview", headers, changed_padding)
    assert denied.status_code == 403, denied.text
    assert len(mute_renders) == 1


def test_legacy_review_keeps_its_copied_timing_basis(app, mute_renders):
    target, scan_id, review = _create_review(app, raw=False)
    with app.accounts.factory() as db:
        db.get(ScanRow, scan_id).audio_findings_unpadded = True
        db.commit()
    route = f"/api/reviews/{review['id']}"
    headers = app.accounts.unsafe_cookie(USER)
    cue = review["base_filters"][0]
    assert not cue["audio_padding_eligible"]
    for method, path, payload in (
        ("GET", route + f"/filters/{cue['id']}/mute-preview", None),
        ("POST", target + "/preview", _draft_preview(review, cue, 0.45)),
    ):
        result = app.send(method, path, headers, payload)
        assert result.status_code == 200, result.text
        assert mute_renders[-1] == (0.05, 0.2)
