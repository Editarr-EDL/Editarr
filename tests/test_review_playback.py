"""Interactive review playback proxies its owner's Jellyfin HLS stream without the API key."""

import json
import re
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote

import httpx
import pytest
from sqlalchemy import event

import scanner.api  # noqa: F401 - load the application before its route modules
from scanner import __version__
from scanner.db import SavedReviewRow, get_db
from scanner.http import review_playback_api
from scanner.integrations import jellyfin_playback
from scanner.integrations.jellyfin_hls import StreamPathRejected, rewrite_playlist
from scanner.persistence.repository import repository_settings
from scanner.persistence.repository.media_identity_store import (
    bind_review_version,
    observe_sampled_version,
)
from scanner.runtime.media_fingerprints import sampled_media_fingerprint
from scanner.runtime.review_playback_sessions import IDLE_SECONDS, registry
from scanner.runtime.review_playback_sweeper import ReviewPlaybackSweeper
from scanner.security.access.capability_ids import Capability as C
from scanner.security.access.overrides import OverrideEffect
from tests.multi_user_access_support import ADMIN, PEER_USER, USER
from tests.scan_access_http import LIBRARY_B
from tests.test_review_access_http import app as review_app  # noqa: F401
from tests.test_review_access_http import seeded_review

SECRET = "SECRET-KEY"
DEVICE = f"editarr-review-{'a' * 32}"


def identity(request: httpx.Request) -> dict[str, str]:
    """The fields of a request's `MediaBrowser` authorization header."""
    scheme, _, fields = request.headers["authorization"].partition(" ")
    assert scheme == "MediaBrowser"
    return {name: unquote(value) for name, value in re.findall(r'(\w+)="([^"]*)"', fields)}


class JellyfinCalls(list):
    """Requests the stand-in Jellyfin received, with hooks run inside each request and
    while a segment's body streams."""

    on_request = staticmethod(lambda _request: None)
    on_stream = staticmethod(lambda _request: None)


@pytest.fixture
def jellyfin(monkeypatch):
    calls = JellyfinCalls()

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        calls.on_request(request)
        path = request.url.path
        if path.endswith("/PlaybackInfo"):
            item = path.split("/")[2]
            dashed = f"{item[:8]}-{item[8:12]}-{item[12:16]}-{item[16:20]}-{item[20:]}"
            audio = json.loads(request.content).get("AudioStreamIndex", 1)
            # Jellyfin names the transcode after the device in the authorization header.
            device = identity(request)["DeviceId"]
            query = (
                f"DeviceId={device}&MediaSourceId=src&AudioStreamIndex={audio}"
                f"&PlaySessionId=ps1&api_key={SECRET}"
            )
            url = f"/videos/{dashed}/master.m3u8?{query}"
            streams = [
                {"Type": "Video", "Index": 0},
                {
                    "Type": "Audio",
                    "Index": 1,
                    "Language": "eng",
                    "DisplayTitle": "English - AC3 5.1",
                    "IsDefault": True,
                },
                {"Type": "Audio", "Index": 2, "Language": "spa", "DisplayTitle": "Spanish - AAC"},
            ]
            source = {
                "Id": "src",
                "RunTimeTicks": 600_000_000,
                "TranscodingUrl": url,
                "MediaStreams": streams,
                "DefaultAudioStreamIndex": 1,
            }
            return httpx.Response(200, json={"PlaySessionId": "ps1", "MediaSources": [source]})
        if path.endswith("/master.m3u8"):
            child = f"main.m3u8?PlaySessionId=ps1&api_key={SECRET}"
            body = f"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\n{child}\n"
            return httpx.Response(200, text=body, headers={"content-type": "application/x-mpegURL"})
        if path.endswith("/main.m3u8"):
            body = (
                f'#EXTM3U\n#EXT-X-MAP:URI="hls1/main/-1.mp4?ApiKey={SECRET}"\n'
                f"#EXTINF:3,\nhls1/main/0.ts?api_key={SECRET}&runtimeTicks=0\n"
            )
            return httpx.Response(200, text=body, headers={"content-type": "application/x-mpegURL"})
        if path.endswith("/hls1/main/0.ts"):

            def segment():
                yield b"segment-"
                calls.on_stream(request)
                yield b"bytes"

            return httpx.Response(200, content=segment(), headers={"content-type": "video/mp2t"})
        return httpx.Response(204)

    original = jellyfin_playback.JellyfinPlayback

    def factory(server_url, api_key, device_id):
        return original(
            server_url,
            api_key,
            device_id,
            client=httpx.Client(transport=httpx.MockTransport(handle)),
        )

    monkeypatch.setattr(review_playback_api, "JellyfinPlayback", factory)
    monkeypatch.setattr(
        review_playback_api.root, "get_jellyfin_credentials", lambda _db: ("http://jf.test", SECRET)
    )
    # Accounts here are not linked to a Jellyfin server; give each a stand-in Jellyfin user.
    linked = {USER: "a" * 32, ADMIN: "b" * 32}
    monkeypatch.setattr(
        review_playback_api,
        "_jellyfin_user_id",
        lambda caller: linked.get(int(caller.access.principal.user_id)),
    )
    registry._sessions.clear()
    yield calls
    registry._sessions.clear()


@pytest.fixture
def app(review_app):  # noqa: F811
    review_app.client.app.include_router(review_playback_api.router)
    return review_app


def start(app, user, review_id, max_height=720):
    return app.send(
        "POST",
        f"/api/reviews/{review_id}/playback",
        app.accounts.unsafe_cookie(user),
        {"max_height": max_height},
    )


def test_owner_streams_transcode_without_api_key(app, jellyfin):
    review = seeded_review(app, USER, "playback")
    started = start(app, USER, review.id)
    assert started.status_code == 200, started.text
    payload = started.json()
    assert payload["duration_seconds"] == 60
    assert SECRET not in payload["stream_path"]
    assert payload["stream_path"].startswith(
        f"review-playback/{payload['session_id']}/stream/master.m3u8?"
    )

    info = next(call for call in jellyfin if call.url.path.endswith("/PlaybackInfo"))
    profile = json.loads(info.content)
    assert profile["MaxAudioChannels"] == 2
    assert {
        "Condition": "LessThanEqual",
        "Property": "Height",
        "Value": "720",
        "IsRequired": True,
    } in [
        condition
        for codec in profile["DeviceProfile"]["CodecProfiles"]
        for condition in codec["Conditions"]
    ]
    assert f'Token="{SECRET}"' in info.headers["authorization"]
    assert info.url.params["userId"] == "a" * 32
    # A default or forced track would otherwise be burned in and can stall the transcode.
    assert profile["SubtitleStreamIndex"] == -1
    assert info.url.params["subtitleStreamIndex"] == "-1"

    headers = app.accounts.cookie(USER)
    master = app.send("GET", f"/api/{payload['stream_path']}", headers)
    assert master.status_code == 200, master.text
    assert SECRET not in master.text and "main.m3u8?PlaySessionId=ps1" in master.text
    main = app.send(
        "GET", f"/api/review-playback/{payload['session_id']}/stream/main.m3u8", headers
    )
    assert SECRET not in main.text
    assert 'URI="hls1/main/-1.mp4"' in main.text and "hls1/main/0.ts?runtimeTicks=0" in main.text
    segment = app.send(
        "GET", f"/api/review-playback/{payload['session_id']}/stream/hls1/main/0.ts", headers
    )
    assert segment.status_code == 200 and segment.content == b"segment-bytes"
    upstream = [call for call in jellyfin if call.url.path.endswith(".ts")][0]
    assert (
        SECRET not in str(upstream.url) and f'Token="{SECRET}"' in upstream.headers["authorization"]
    )


def test_every_jellyfin_request_identifies_editarr_review_playback(app, jellyfin):
    review = seeded_review(app, USER, "identity")
    payload = start(app, USER, review.id).json()
    base = f"/api/review-playback/{payload['session_id']}"
    headers = app.accounts.cookie(USER)
    assert app.send("GET", f"/api/{payload['stream_path']}", headers).status_code == 200
    assert app.send("GET", f"{base}/stream/main.m3u8", headers).status_code == 200
    assert app.send("GET", f"{base}/stream/hls1/main/0.ts", headers).status_code == 200
    progress = app.send(
        "POST",
        f"{base}/progress",
        app.accounts.unsafe_cookie(USER),
        {"position_seconds": 2, "paused": False},
    )
    assert progress.status_code == 204, progress.text
    stopped = app.send("DELETE", base, app.accounts.unsafe_cookie(USER))
    assert stopped.status_code == 204, stopped.text

    requests = {(call.method, call.url.path.rsplit("/", 1)[-1]): call for call in jellyfin}
    assert set(requests) == {
        ("POST", "PlaybackInfo"),
        ("GET", "master.m3u8"),
        ("GET", "main.m3u8"),
        ("GET", "0.ts"),
        ("POST", "Playing"),
        ("POST", "Progress"),
        ("POST", "Stopped"),
        ("DELETE", "ActiveEncodings"),
    }
    expected = {
        "Client": "Editarr",
        "Device": "Editarr Interactive Review",
        "DeviceId": DEVICE,
        "Version": __version__,
        "Token": SECRET,
    }
    for call in requests.values():
        assert identity(call) == expected, call.url
        assert "x-emby-token" not in call.headers and SECRET not in str(call.url)
    stream = requests["GET", "master.m3u8"]
    assert stream.url.params["DeviceId"] == DEVICE
    assert requests["DELETE", "ActiveEncodings"].url.params["deviceId"] == DEVICE


def test_owner_chooses_the_audio_track(app, jellyfin):
    review = seeded_review(app, USER, "audio")
    default = start(app, USER, review.id).json()
    assert [
        (track["index"], track["language"], track["is_default"])
        for track in default["audio_tracks"]
    ] == [
        (1, "eng", True),
        (2, "spa", False),
    ]
    assert default["audio_stream_index"] == 1
    assert "AudioStreamIndex" not in json.loads(jellyfin[0].content)

    chosen = app.send(
        "POST",
        f"/api/reviews/{review.id}/playback",
        app.accounts.unsafe_cookie(USER),
        {"max_height": 720, "audio_stream_index": 2},
    )
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["audio_stream_index"] == 2
    info = [call for call in jellyfin if call.url.path.endswith("/PlaybackInfo")][-1]
    assert json.loads(info.content)["AudioStreamIndex"] == 2
    assert info.url.params["audioStreamIndex"] == "2"


def test_only_the_owner_may_start_or_use_a_session(app, jellyfin):
    review = seeded_review(app, USER, "owner-only")
    denied = start(app, ADMIN, review.id)
    assert denied.status_code == 403, denied.text
    assert denied.json()["detail"]["code"] == "review_owner_required"

    session = start(app, USER, review.id).json()["session_id"]
    foreign = app.send(
        "GET", f"/api/review-playback/{session}/stream/master.m3u8", app.accounts.cookie(ADMIN)
    )
    assert foreign.status_code == 404
    outside = app.send(
        "GET", f"/api/review-playback/{session}/stream/stream.mkv", app.accounts.cookie(USER)
    )
    assert outside.status_code == 404


def test_playback_needs_a_linked_jellyfin_account(app, jellyfin):
    review = seeded_review(app, PEER_USER, "unlinked")
    refused = start(app, PEER_USER, review.id)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["code"] == "playback_requires_jellyfin_account"
    assert not any(call.url.path.endswith("/PlaybackInfo") for call in jellyfin)


def test_stop_ends_the_jellyfin_transcode(app, jellyfin):
    review = seeded_review(app, USER, "stop")
    session = start(app, USER, review.id).json()["session_id"]
    stopped = app.send(
        "DELETE", f"/api/review-playback/{session}", app.accounts.unsafe_cookie(USER)
    )
    assert stopped.status_code == 204, stopped.text
    ended = [call for call in jellyfin if call.method == "DELETE"]
    assert ended and ended[0].url.params["playSessionId"] == "ps1"
    assert ended[0].url.params["deviceId"] == DEVICE
    assert any(call.url.path == "/Sessions/Playing/Stopped" for call in jellyfin)
    gone = app.send(
        "GET", f"/api/review-playback/{session}/stream/master.m3u8", app.accounts.cookie(USER)
    )
    assert gone.status_code == 404


@pytest.mark.parametrize(
    "revoke,status",
    [
        (
            lambda app: app.accounts.set_override(USER, C.REVIEWS_PREVIEW_OWN, OverrideEffect.DENY),
            403,
        ),
        (lambda app: app.limit_to_library(USER, LIBRARY_B), 404),
    ],
    ids=["preview", "library"],
)
def test_revoked_access_ends_an_active_session(app, jellyfin, revoke, status):
    review = seeded_review(app, USER, "revoked")
    session = start(app, USER, review.id).json()["session_id"]
    base = f"/api/review-playback/{session}"
    headers = app.accounts.cookie(USER)
    assert app.send("GET", f"{base}/stream/main.m3u8", headers).status_code == 200

    revoke(app)
    refused = app.send("GET", f"{base}/stream/hls1/main/0.ts", headers)
    assert refused.status_code == status, refused.text
    assert not any(call.url.path.endswith(".ts") for call in jellyfin)
    assert any(call.method == "DELETE" for call in jellyfin)
    assert any(call.url.path == "/Sessions/Playing/Stopped" for call in jellyfin)
    assert session not in registry._sessions
    gone = app.send(
        "POST",
        f"{base}/progress",
        app.accounts.unsafe_cookie(USER),
        {"position_seconds": 1, "paused": True},
    )
    assert gone.status_code == 404


def _abandon(session_id: str) -> None:
    registry._sessions[session_id].touched -= IDLE_SECONDS + 1


def test_sweeper_ends_abandoned_sessions_without_client_traffic(app, jellyfin, monkeypatch):
    monkeypatch.setattr(
        review_playback_api.root, "get_session_factory", lambda: app.accounts.factory
    )
    review = seeded_review(app, USER, "abandoned")
    idle = start(app, USER, review.id).json()["session_id"]
    live = start(app, ADMIN, seeded_review(app, ADMIN, "live").id).json()["session_id"]
    _abandon(idle)
    sweeper = ReviewPlaybackSweeper(review_playback_api.end_sessions)

    assert [session.id for session in sweeper.tick()] == [idle]
    assert set(registry._sessions) == {live}
    assert [call.url.params["playSessionId"] for call in jellyfin if call.method == "DELETE"] == [
        "ps1"
    ]
    assert sweeper.stop()
    assert registry._sessions == {}
    assert len([call for call in jellyfin if call.method == "DELETE"]) == 2


def test_sweeper_survives_jellyfin_errors(app, jellyfin, monkeypatch):
    monkeypatch.setattr(
        review_playback_api.root, "get_session_factory", lambda: app.accounts.factory
    )
    review = seeded_review(app, USER, "unreachable")
    _abandon(start(app, USER, review.id).json()["session_id"])

    def unreachable(request: httpx.Request) -> None:
        raise httpx.ConnectError("Jellyfin is offline", request=request)

    jellyfin.on_request = unreachable
    assert len(ReviewPlaybackSweeper(review_playback_api.end_sessions).tick()) == 1
    assert registry._sessions == {}


def test_sweeper_keeps_running_after_a_failed_sweep():
    ended = threading.Event()
    attempts = []

    class Sessions:
        def expire(self):
            return ["session"]

        def clear(self):
            return []

    def end_sessions(sessions):
        attempts.append(sessions)
        if len(attempts) == 1:
            raise RuntimeError("database unavailable")
        ended.set()

    sweeper = ReviewPlaybackSweeper(end_sessions, sessions=Sessions(), poll_seconds=0.01)
    sweeper.start()
    try:
        assert ended.wait(5)
    finally:
        assert sweeper.stop()


def test_sweeper_stop_is_bounded_when_jellyfin_hangs():
    hung = threading.Event()
    release = threading.Event()

    class Sessions:
        def expire(self):
            return ["idle"]

        def clear(self):
            return ["remaining"]

    def end_sessions(_sessions):
        hung.set()
        release.wait(30)

    sweeper = ReviewPlaybackSweeper(end_sessions, sessions=Sessions(), poll_seconds=0.01)
    sweeper.start()
    try:
        assert hung.wait(5)
        began = time.monotonic()
        assert sweeper.stop(timeout=0.3) is False
        assert time.monotonic() - began < 1
    finally:
        release.set()


def test_replaced_file_refuses_to_start(app, jellyfin):
    review = seeded_review(app, USER, "replaced")
    with app.accounts.factory() as db:
        scan = db.get(SavedReviewRow, review.id).memberships[0].scan
        media = Path(scan.resolved_local_path)
        version = observe_sampled_version(
            db,
            media=scan.media_item,
            media_source_id=scan.media_source_id,
            source_path=scan.source_path,
            fingerprint=sampled_media_fingerprint(media),
        )
        bind_review_version(db, review.id, version)
        db.commit()
    assert start(app, USER, review.id).status_code == 200
    calls = len(jellyfin)

    media.write_bytes(b"replacement with the same Jellyfin item")
    refused = start(app, USER, review.id)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["code"] == "target_changed"
    assert not any(call.url.path.endswith("/PlaybackInfo") for call in jellyfin[calls:])


def test_playback_releases_the_database_before_calling_jellyfin(app, jellyfin, monkeypatch):
    """Routes end their transaction before Jellyfin I/O, so a scan worker can commit.

    The test database uses the production rollback journal, where an open read transaction
    holds a SHARED lock that stops writers committing. pysqlite's legacy mode begins no
    transaction for reads, so each ORM transaction is made a real SQLite transaction here.
    """
    engine = app.accounts.engine
    engine.dispose()
    event.listen(engine, "connect", lambda dbapi, _record: setattr(dbapi, "isolation_level", None))
    event.listen(engine, "begin", lambda connection: connection.exec_driver_sql("BEGIN"))
    path = app.accounts.path
    with closing(sqlite3.connect(path)) as setup, setup:
        assert setup.execute("PRAGMA journal_mode").fetchone() == ("delete",)
        setup.execute("CREATE TABLE playback_writes (path TEXT NOT NULL)")

    def credentials(db):
        assert repository_settings.get_jellyfin_credentials(db) is not None
        return "http://jf.test", SECRET

    monkeypatch.setattr(review_playback_api.root, "get_jellyfin_credentials", credentials)
    route_sessions = []

    def database():
        with app.accounts.factory() as session:
            route_sessions.append(session)
            yield session

    app.client.app.dependency_overrides[get_db] = database
    failures: list[str] = []

    def in_request(request: httpx.Request) -> None:
        if any(session.in_transaction() for session in route_sessions):
            failures.append(f"{request.url.path}: route transaction open")

    def in_stream(request: httpx.Request) -> None:
        in_request(request)
        with closing(sqlite3.connect(path, timeout=0.2, isolation_level=None)) as writer:
            try:
                writer.execute("BEGIN IMMEDIATE")
                writer.execute("INSERT INTO playback_writes VALUES (?)", (request.url.path,))
                writer.execute("COMMIT")
            except sqlite3.OperationalError as exc:
                failures.append(f"{request.url.path} body: {exc}")

    jellyfin.on_request, jellyfin.on_stream = in_request, in_stream
    review = seeded_review(app, USER, "unlocked")
    started = start(app, USER, review.id)
    assert started.status_code == 200, started.text
    base = f"/api/review-playback/{started.json()['session_id']}"
    headers = app.accounts.cookie(USER)
    assert app.send("GET", f"{base}/stream/main.m3u8", headers).status_code == 200
    segment = app.send("GET", f"{base}/stream/hls1/main/0.ts", headers)
    assert segment.content == b"segment-bytes"
    unsafe = app.accounts.unsafe_cookie(USER)
    progress = app.send(
        "POST", f"{base}/progress", unsafe, {"position_seconds": 3, "paused": False}
    )
    assert progress.status_code == 204, progress.text
    assert app.send("DELETE", base, unsafe).status_code == 204

    assert failures == [], "\n".join(failures)
    assert {"PlaybackInfo", "main.m3u8", "0.ts", "Progress", "ActiveEncodings"} <= {
        call.url.path.rsplit("/", 1)[-1] for call in jellyfin
    }
    with closing(sqlite3.connect(path)) as check:
        assert check.execute("SELECT COUNT(*) FROM playback_writes").fetchone() == (1,)


def test_playlist_rewrite_keeps_uris_inside_the_item():
    absolute = "#EXTM3U\nhttp://jf.test/videos/abc/hls1/main/1.ts?api_key=x&a=1\n"
    assert rewrite_playlist(absolute, "main.m3u8", "abc").splitlines()[1] == "hls1/main/1.ts?a=1"
    nested = rewrite_playlist("#EXTM3U\n../../main.m3u8\n", "hls1/main/x.m3u8", "abc")
    assert nested.splitlines()[1] == "../../main.m3u8"
    trickplay = (
        "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nmain.m3u8?a=1\n"
        '#EXT-X-IMAGE-STREAM-INF:BANDWIDTH=6601,URI="Trickplay/320/tiles.m3u8?api_key=x"\n'
    )
    assert rewrite_playlist(trickplay, "master.m3u8", "abc").splitlines()[1:] == [
        "#EXT-X-STREAM-INF:BANDWIDTH=1",
        "main.m3u8?a=1",
    ]
    with pytest.raises(StreamPathRejected):
        rewrite_playlist('#EXTM3U\n#EXT-X-MAP:URI="../other.mp4"\n', "main.m3u8", "abc")
    for escape in ["/videos/other/main.m3u8", "../../../secret.m3u8", "http://jf.test/Users"]:
        with pytest.raises(StreamPathRejected):
            rewrite_playlist(f"#EXTM3U\n{escape}\n", "main.m3u8", "abc")
