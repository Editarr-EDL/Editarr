"""Video-filter previews retain browser-playable audio from the reviewed file."""

import io
import json
import subprocess
from dataclasses import replace
from pathlib import Path

import av
import pytest

from scanner.db import ScanFindingRow, ScanRow
from scanner.http import review_preview_api
from scanner.modeling.model_audio_tracks import AudioSelection
from scanner.models import JellyfinMediaItem
from scanner.pipeline.audio_tracks import probe_audio_tracks
from scanner.runtime.mute_preview import render_video_preview
from scanner.runtime.runtime_support import resolve_ffmpeg
from scanner.runtime.scan_version import ScanVersionChanged
from tests.multi_user_access_support import USER
from tests.scan_access_http import LIBRARY_A, guid
from tests.test_review_access_http import app  # noqa: F401


@pytest.fixture
def preview_media(tmp_path):
    source = tmp_path / "surround-and-alternate.mkv"
    subprocess.run(
        [
            resolve_ffmpeg(), "-nostdin", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=64x64:rate=25:duration=3",
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000:duration=3",
            "-f", "lavfi", "-i", "aevalsrc=0.12*sin(2*PI*440*t):s=48000:d=3",
            "-map", "0:v", "-map", "1:a", "-map", "2:a",
            "-c:v", "libx264", "-c:a", "pcm_s16le", "-ac:a:1", "6",
            "-disposition:a:0", "0", "-disposition:a:1", "default", str(source),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    return source


def _audio_peak(preview: bytes) -> float:
    with av.open(io.BytesIO(preview)) as clip:
        assert clip.streams.video[0].codec_context.name == "h264"
        assert len(clip.streams.audio) == 1
        audio = clip.streams.audio[0].codec_context
        assert audio.name == "aac"
        assert audio.channels == 2
        assert audio.sample_rate == 48_000
        frames = [abs(frame.to_ndarray()).max() for frame in clip.decode(audio=0)]
        return float(max(frames, default=0))


@pytest.mark.parametrize("saved", [False, True], ids=["draft", "saved"])
def test_video_filter_preview_uses_audible_default_audio(app, preview_media, saved):  # noqa: F811
    item_id = app.jellyfin_item(guid("video-preview-audio"), LIBRARY_A)
    Path(app.items[item_id].path).write_bytes(preview_media.read_bytes())
    if saved:
        imported = app.client.post(
            "/api/edl-imports/upload",
            headers=app.accounts.unsafe_cookie(USER),
            data={"options": json.dumps({
                "target": {"source": "jellyfin", "item_id": item_id}, "name": "video preview",
            })},
            files={"file": ("preview.edl", b"0.5 1.5 3\n")},
        )
        assert imported.status_code == 201, imported.text
        review = imported.json()["review"]
        filter_id = review["filters"][0]["id"]
        preview = app.send(
            "GET", f"/api/reviews/{review['id']}/filters/{filter_id}/video-preview",
            app.accounts.cookie(USER),
        )
    else:
        preview = app.send(
            "POST",
            f"/api/library-items/{item_id}/reviews/preview",
            app.accounts.unsafe_cookie(USER),
            {"source": "visual", "edit_action": "skip", "start_seconds": 0.5, "end_seconds": 1.5},
        )
    assert preview.status_code == 200, preview.text
    assert preview.headers["content-type"] == "video/mp4"
    assert _audio_peak(preview.content) > 0.02


def test_video_preview_keeps_an_explicit_audio_track(preview_media):
    assert _audio_peak(render_video_preview(preview_media, 0.5, 1.5, audio_stream_index=1)) < 0.001


def test_video_preview_supports_a_source_without_audio(preview_media, tmp_path):
    source = tmp_path / "video-only.mkv"
    subprocess.run(
        [
            resolve_ffmpeg(), "-nostdin", "-v", "error", "-i", str(preview_media),
            "-map", "0:v:0", "-c", "copy", str(source),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    preview = render_video_preview(source, 0.5, 1.5)
    with av.open(io.BytesIO(preview)) as clip:
        assert len(clip.streams.audio) == 0
        assert next(clip.decode(video=0)).width == 64


def _mute_peak(preview):
    with av.open(io.BytesIO(preview)) as clip:
        return max(float(abs(frame.to_ndarray()).max()) for frame in clip.decode(audio=0))


def test_padding_only_draft_preview_keeps_analyzed_audio(app, preview_media, monkeypatch):  # noqa: F811
    app.file("padding-track-review.mkv").write_bytes(preview_media.read_bytes())
    scan_id, _ = app.seed_scan(USER, "padding-track-review", status="complete")
    with app.accounts.factory() as db:
        scan = db.get(ScanRow, scan_id)
        path = Path(scan.resolved_local_path)
        scan.scan_audio = True
        scan.audio_findings_unpadded = True
        scan.duration_seconds = 3
        recorded = probe_audio_tracks(path).select(1)
        scan.analyzed_audio_selection_json = AudioSelection.from_selection(
            recorded
        ).model_dump_json()
        item = scan.media_item
        item_id = item.jellyfin_id
        app.items[item_id] = JellyfinMediaItem(
            id=item_id, library_id=item.library_id, name=item.name,
            item_type="Movie", path=str(path), duration_seconds=3,
        )
        db.add(ScanFindingRow(
            scan_id=scan_id, source="audio", start_seconds=0.5, end_seconds=1.5,
            category="language", subcategory="swearing", severity="medium",
            edit_action="mute", selected=True,
        ))
        db.commit()

    headers = app.accounts.unsafe_cookie(USER)
    target = f"/api/library-items/{item_id}/reviews"
    created = app.send("POST", target, headers, {
        "name": "Track Review", "memberships": [{"scan_id": scan_id, "role": "audio"}],
        "audio_padding_seconds": 0.1,
    })
    assert created.status_code == 201, created.text
    review = created.json()
    cue = review["filters"][0]
    assert cue["audio_padding_eligible"]
    saved = app.send(
        "GET", f"/api/reviews/{review['id']}/filters/{cue['id']}/mute-preview", headers
    )
    assert saved.status_code == 200, saved.text
    assert _mute_peak(saved.content) < 0.001

    payload = {
        key: cue[key] for key in (
            "source_scan_id", "source_finding_id", "source", "edit_action",
            "start_seconds", "end_seconds",
        )
    } | {"review_id": review["id"], "audio_padding_seconds": 0.2}
    preview = app.send("POST", target + "/preview", headers, payload)
    assert preview.status_code == 200, preview.text
    assert _mute_peak(preview.content) < 0.001
    explicit = app.send("POST", target + "/preview", headers, payload | {"audio_track_index": 2})
    assert explicit.status_code == 200, explicit.text
    assert _mute_peak(explicit.content) > 0.02

    def failed_generation(_path):
        raise ScanVersionChanged("Media disappeared before generation capture")

    with monkeypatch.context() as generation_patch:
        generation_patch.setattr(review_preview_api, "file_generation", failed_generation)
        changed_file = app.send("POST", target + "/preview", headers, payload)
    assert changed_file.status_code == 409, changed_file.text
    assert changed_file.json()["detail"]["code"] == "target_changed"

    with app.accounts.factory() as db:
        stale = replace(recorded, track=replace(recorded.track, language="fra"))
        scan = db.get(ScanRow, scan_id)
        scan.analyzed_audio_selection_json = AudioSelection.from_selection(stale).model_dump_json()
        db.commit()
    refused = app.send("POST", target + "/preview", headers, payload)
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["code"] == "review_preview_failed"
