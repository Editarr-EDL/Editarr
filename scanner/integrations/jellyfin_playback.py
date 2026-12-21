"""Start, stream, report, and stop a Jellyfin playback session for in-browser review.

Editarr asks Jellyfin for an HLS transcode that every browser can play (H.264
video, stereo AAC audio) at a chosen maximum height, then proxies the stream so
the API key stays on the server. Session reports let Jellyfin track and clean up
the transcode like any other client's playback.

Every request names Editarr's review device in the `MediaBrowser` authorization,
which is how Jellyfin builds its session list. With an API key, Jellyfin shows the
key's name as the client and attributes the session to no user, so review seeking
never changes the user's watch state; the device ID names the linked user instead.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from urllib.parse import parse_qsl, quote

import httpx

from scanner import __version__

from .jellyfin import media_browser_authorization
from .jellyfin_errors import JellyfinError
from .jellyfin_hls import StreamPathRejected, item_prefix, split_stream_url
from .jellyfin_server_url import normalize_server_url

logger = logging.getLogger(__name__)

TICKS_PER_SECOND = 10_000_000
# Jellyfin's stream index meaning "no subtitle track".
NO_SUBTITLES = -1
CLIENT_NAME = "Editarr"
DEVICE_NAME = "Editarr Interactive Review"
# Maximum bitrate for each offered height; None keeps the source resolution.
QUALITY_BITRATES: dict[int | None, int] = {
    None: 140_000_000,
    1080: 12_000_000,
    720: 5_000_000,
    480: 2_000_000,
}


@dataclass(frozen=True)
class AudioTrack:
    """One audio stream Jellyfin can play for a media version, by its stream index."""

    index: int
    label: str
    language: str | None
    default: bool


def audio_tracks(source: dict[str, object]) -> tuple[AudioTrack, ...]:
    """The audio streams a PlaybackInfo media source lists, in Jellyfin's order."""
    tracks = []
    for stream in source.get("MediaStreams") or []:
        if not isinstance(stream, dict) or stream.get("Type") != "Audio":
            continue
        index = stream.get("Index")
        if not isinstance(index, int) or isinstance(index, bool):
            continue
        language = stream.get("Language") if isinstance(stream.get("Language"), str) else None
        label = next(
            (
                value
                for value in (stream.get("DisplayTitle"), stream.get("Title"), language)
                if isinstance(value, str) and value.strip()
            ),
            f"Track {index}",
        )
        tracks.append(AudioTrack(index, label.strip(), language, stream.get("IsDefault") is True))
    return tuple(tracks)


@dataclass(frozen=True)
class PlaybackStream:
    """A started Jellyfin transcode: where its master playlist lives and how to stop it."""

    play_session_id: str
    media_source_id: str | None
    playlist_path: str
    playlist_query: str
    duration_seconds: float | None
    # Jellyfin keys the transcode by the device it names in the stream URL.
    encoding_device_id: str | None = None
    audio_tracks: tuple[AudioTrack, ...] = ()
    audio_stream_index: int | None = None


def review_device_id(jellyfin_user_id: str) -> str:
    """The stable Jellyfin device ID of one linked user's interactive review playback."""
    return f"editarr-review-{jellyfin_user_id.replace('-', '').lower()}"


def _condition(prop: str, condition: str, value: str) -> dict[str, object]:
    return {"Condition": condition, "Property": prop, "Value": value, "IsRequired": True}


def device_profile(max_height: int | None, bitrate: int) -> dict[str, object]:
    """Describe a browser that plays only HLS with 8-bit H.264 and stereo AAC.

    The H.264 profile and bit-depth limits keep Jellyfin from copying a stream that
    browsers cannot decode, such as High 4:4:4 or 10-bit video.
    """
    video = [
        _condition("VideoProfile", "EqualsAny", "high|main|baseline|constrained baseline"),
        _condition("VideoBitDepth", "LessThanEqual", "8"),
    ]
    if max_height is not None:
        video.append(_condition("Height", "LessThanEqual", str(max_height)))
    return {
        "Name": DEVICE_NAME,
        "MaxStreamingBitrate": bitrate,
        "MaxStaticBitrate": bitrate,
        "DirectPlayProfiles": [],
        "TranscodingProfiles": [
            {
                "Container": "ts",
                "Type": "Video",
                "VideoCodec": "h264",
                "AudioCodec": "aac",
                "Protocol": "hls",
                "Context": "Streaming",
                "MaxAudioChannels": "2",
                "MinSegments": 1,
                "BreakOnNonKeyFrames": True,
            }
        ],
        "ContainerProfiles": [],
        "SubtitleProfiles": [],
        "CodecProfiles": [
            {"Type": "Video", "Codec": "h264", "Conditions": video},
            {
                "Type": "VideoAudio",
                "Conditions": [_condition("AudioChannels", "LessThanEqual", "2")],
            },
        ],
    }


def _selected_audio(query: str, source: dict[str, object]) -> int | None:
    """The audio stream the transcode plays, from its URL or the source's default."""
    value = _query_value(query, "audiostreamindex")
    if value is not None and value.isdigit():
        return int(value)
    default = source.get("DefaultAudioStreamIndex")
    return default if isinstance(default, int) and not isinstance(default, bool) else None


def _query_value(query: str, name: str) -> str | None:
    return next((value for key, value in parse_qsl(query) if key.lower() == name and value), None)


class JellyfinPlayback:
    """Server-side Jellyfin client for one Editarr review playback device."""

    def __init__(
        self, server_url: str, api_key: str, device_id: str, client: httpx.Client | None = None
    ):
        if not api_key.strip():
            raise JellyfinError("Enter a Jellyfin API key")
        self.server_url = normalize_server_url(server_url)
        self.api_key = api_key.strip()
        self.device_id = device_id
        self._client = client or httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0))
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> JellyfinPlayback:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def headers(self, accept: str = "application/json") -> dict[str, str]:
        return {
            "Authorization": media_browser_authorization(
                Client=CLIENT_NAME,
                Device=DEVICE_NAME,
                DeviceId=self.device_id,
                Version=__version__,
                Token=self.api_key,
            ),
            "Accept": accept,
        }

    def start(
        self,
        item_id: str,
        media_source_id: str | None,
        max_height: int | None,
        user_id: str,
        audio_stream_index: int | None = None,
    ) -> PlaybackStream:
        """Ask Jellyfin to prepare an HLS transcode of one item version for a Jellyfin user.

        Jellyfin requires a user for playback and applies that user's library access.
        Without `audio_stream_index`, Jellyfin picks the audio by the user's language
        preference and the default track. Subtitles are always off: Jellyfin would
        otherwise pick a default or forced track and burn it into the video, which can
        stall or fail the transcode, especially for 4K sources.
        """
        bitrate = QUALITY_BITRATES.get(max_height, QUALITY_BITRATES[None])
        body = {
            "DeviceProfile": device_profile(max_height, bitrate),
            "MaxStreamingBitrate": bitrate,
            "MaxAudioChannels": 2,
            "StartTimeTicks": 0,
            "EnableDirectPlay": False,
            "EnableDirectStream": False,
            "EnableTranscoding": True,
            "AllowVideoStreamCopy": True,
            "AllowAudioStreamCopy": True,
            "AutoOpenLiveStream": True,
            "SubtitleStreamIndex": NO_SUBTITLES,
        }
        params = {"userId": user_id, "subtitleStreamIndex": str(NO_SUBTITLES)}
        if media_source_id:
            body["MediaSourceId"] = media_source_id
        if audio_stream_index is not None:
            body["AudioStreamIndex"] = audio_stream_index
            params["audioStreamIndex"] = str(audio_stream_index)
        payload = self._post_json(
            f"/Items/{quote(item_id, safe='')}/PlaybackInfo", body, params=params
        )
        if not isinstance(payload, dict):
            raise JellyfinError("Jellyfin returned an invalid playback response")
        if payload.get("ErrorCode"):
            raise JellyfinError(f"Jellyfin refused playback ({payload['ErrorCode']})")
        sources = [
            source for source in payload.get("MediaSources") or [] if isinstance(source, dict)
        ]
        source = (
            next((value for value in sources if value.get("Id") == media_source_id), None)
            if media_source_id
            else None
        )
        source = source or (sources[0] if sources else None)
        url = source.get("TranscodingUrl") if source else None
        if not isinstance(url, str) or not url:
            raise JellyfinError("Jellyfin did not offer a browser stream for this media")
        try:
            path, query = split_stream_url(url, item_id)
        except StreamPathRejected as exc:
            raise JellyfinError(str(exc)) from exc
        ticks = source.get("RunTimeTicks")
        return PlaybackStream(
            play_session_id=str(payload.get("PlaySessionId") or uuid.uuid4().hex),
            media_source_id=source.get("Id")
            if isinstance(source.get("Id"), str)
            else media_source_id,
            playlist_path=path,
            playlist_query=query,
            duration_seconds=ticks / TICKS_PER_SECOND
            if isinstance(ticks, int | float) and ticks > 0
            else None,
            encoding_device_id=_query_value(query, "deviceid"),
            audio_tracks=audio_tracks(source),
            audio_stream_index=_selected_audio(query, source),
        )

    def open_stream(self, item_id: str, path: str, query: str) -> httpx.Response:
        """Open one playlist or segment response; the caller must close it."""
        url = f"{self.server_url}{item_prefix(item_id)}{path}" + (f"?{query}" if query else "")
        request = self._client.build_request("GET", url, headers=self.headers("*/*"))
        try:
            response = self._client.send(request, stream=True)
        except httpx.TimeoutException as exc:
            raise JellyfinError("Timed out waiting for the Jellyfin stream") from exc
        except httpx.HTTPError as exc:
            raise JellyfinError("Unable to reach the Jellyfin stream") from exc
        if response.status_code >= 400:
            response.close()
            raise JellyfinError(f"Jellyfin stream request failed ({response.status_code})")
        return response

    def report(
        self,
        event: str,
        item_id: str,
        stream: PlaybackStream,
        position_seconds: float,
        paused: bool,
    ) -> None:
        """Report playback start, progress, or stop; failures only affect Jellyfin's dashboard."""
        path = {
            "start": "/Sessions/Playing",
            "progress": "/Sessions/Playing/Progress",
            "stopped": "/Sessions/Playing/Stopped",
        }[event]
        body = {
            "ItemId": item_id,
            "MediaSourceId": stream.media_source_id,
            "PlaySessionId": stream.play_session_id,
            "PositionTicks": int(max(0.0, position_seconds) * TICKS_PER_SECOND),
            "IsPaused": paused,
            "CanSeek": True,
            "PlayMethod": "Transcode",
        }
        try:
            self._post_json(path, body, expect_json=False)
        except JellyfinError:
            logger.info("Jellyfin did not accept a review playback %s report", event)

    def stop(self, item_id: str, stream: PlaybackStream, position_seconds: float) -> None:
        """Report the stop and end the transcode so Jellyfin frees its resources."""
        self.report("stopped", item_id, stream, position_seconds, True)
        try:
            response = self._client.delete(
                f"{self.server_url}/Videos/ActiveEncodings",
                params={
                    "deviceId": stream.encoding_device_id or self.device_id,
                    "playSessionId": stream.play_session_id,
                },
                headers=self.headers(),
            )
            if response.status_code >= 400:
                logger.info("Jellyfin did not end a review transcode (%s)", response.status_code)
        except httpx.HTTPError:
            logger.info("Unable to reach Jellyfin to end a review transcode")

    def _post_json(
        self,
        path: str,
        body: dict[str, object],
        *,
        expect_json: bool = True,
        params: dict[str, str] | None = None,
    ) -> object:
        try:
            response = self._client.post(
                f"{self.server_url}{path}", json=body, params=params, headers=self.headers()
            )
        except httpx.TimeoutException as exc:
            raise JellyfinError("Timed out connecting to Jellyfin") from exc
        except httpx.HTTPError as exc:
            raise JellyfinError("Unable to connect to Jellyfin") from exc
        if response.status_code in {401, 403}:
            raise JellyfinError("Jellyfin rejected the configured API key")
        if response.status_code >= 400:
            logger.warning(
                "Jellyfin refused %s (%s): %s", path, response.status_code, response.text[:300]
            )
            raise JellyfinError(f"Jellyfin request failed ({response.status_code})")
        if not expect_json:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise JellyfinError("Jellyfin returned an invalid response") from exc
