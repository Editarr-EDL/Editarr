"""Pure helpers that keep proxied Jellyfin HLS traffic inside one item's stream.

Jellyfin's HLS playlists name their child playlists and segments with URIs
relative to `/videos/{item_id}/`. Editarr mirrors that layout under its own
stream route, so relative URIs keep resolving in the browser. These helpers
validate the stream paths a browser may request and strip any API key from the
URIs Jellyfin writes into a playlist, so the key never reaches the browser.
"""

from __future__ import annotations

import posixpath
import re
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

PLAYLIST_TYPES = frozenset(
    {"application/vnd.apple.mpegurl", "application/x-mpegurl", "audio/mpegurl"}
)
_PLAYLIST = re.compile(r"^(?:master|main|live)\.m3u8$")
_SEGMENT = re.compile(r"^hls\d*/[A-Za-z0-9_-]{1,128}/-?[A-Za-z0-9_-]{1,128}\.(?:ts|mp4|m4s|aac)$")
_SECRET_PARAMETERS = frozenset({"api_key", "apikey"})
_URI_ATTRIBUTE = re.compile(r'URI="([^"]*)"')
_OPTIONAL_RENDITIONS = ("#EXT-X-IMAGE-STREAM-INF", "#EXT-X-I-FRAME-STREAM-INF", "#EXT-X-MEDIA:")


class StreamPathRejected(ValueError):
    """A requested or rewritten stream path leaves the item's HLS layout."""


def allowed_stream_path(path: str) -> bool:
    """Whether `path`, relative to `/videos/{item_id}/`, names an HLS playlist or segment."""
    return bool(_PLAYLIST.match(path) or _SEGMENT.match(path))


def without_secrets(query: str) -> str:
    """Drop API-key parameters from a query string while keeping every other value."""
    pairs = parse_qsl(query, keep_blank_values=True)
    return urlencode(
        [(name, value) for name, value in pairs if name.lower() not in _SECRET_PARAMETERS]
    )


def item_prefix(item_id: str) -> str:
    """The upstream directory that holds one item's HLS stream."""
    return f"/videos/{quote(item_id, safe='')}/"


def _canonical_id(value: str) -> str:
    # Jellyfin writes item GUIDs with or without dashes depending on the endpoint.
    return value.replace("-", "").lower()


_ITEM_PATH = re.compile(r"/videos/([^/]+)/(.+)$", re.IGNORECASE)


def split_stream_url(url: str, item_id: str) -> tuple[str, str]:
    """Split a Jellyfin stream URL into its path below the item and its key-free query."""
    parts = urlsplit(url)
    match = _ITEM_PATH.search(parts.path)
    if match is None or _canonical_id(match.group(1)) != _canonical_id(item_id):
        raise StreamPathRejected("Jellyfin returned a stream outside the selected item")
    relative = match.group(2)
    if not allowed_stream_path(relative):
        raise StreamPathRejected("Jellyfin returned an unsupported stream")
    return relative, without_secrets(parts.query)


def _rewrite_uri(uri: str, playlist_path: str, item_id: str) -> str:
    parts = urlsplit(uri)
    directory = posixpath.dirname(playlist_path)
    if parts.scheme or parts.netloc or parts.path.startswith("/"):
        relative, query = split_stream_url(uri, item_id)
    else:
        joined = (
            posixpath.normpath(posixpath.join(directory, parts.path))
            if directory
            else posixpath.normpath(parts.path)
        )
        if joined.startswith("../") or not allowed_stream_path(joined):
            raise StreamPathRejected("Jellyfin returned an unsupported stream")
        relative, query = joined, without_secrets(parts.query)
    # Express the target relative to the playlist's own directory so the browser
    # resolves it under Editarr's mirrored stream route.
    target = posixpath.relpath(relative, directory or ".")
    return urlunsplit(("", "", target, query, ""))


def rewrite_playlist(text: str, playlist_path: str, item_id: str) -> str:
    """Rewrite every URI in an HLS playlist to a key-free path inside the item's stream.

    Optional renditions the player does not use, such as Jellyfin's trickplay
    thumbnails, are dropped when they point outside the item's HLS layout.
    """
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            lines.append(line)
        elif stripped.startswith("#"):
            try:
                lines.append(
                    _URI_ATTRIBUTE.sub(
                        lambda match: (
                            f'URI="{_rewrite_uri(match.group(1), playlist_path, item_id)}"'
                        ),
                        line,
                    )
                )
            except StreamPathRejected:
                if not stripped.startswith(_OPTIONAL_RENDITIONS):
                    raise
        else:
            lines.append(_rewrite_uri(stripped, playlist_path, item_id))
    return "\n".join(lines) + "\n"
