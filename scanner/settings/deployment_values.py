"""Deployment value types and strict parsers shared by the store, codec, and resolver."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from scanner.security.auth_origin import OriginParseError, PublicOrigin, parse_public_origin

_PATH_SEGMENT = re.compile(r"[A-Za-z0-9._~-]+\Z")
DEFAULT_LISTENING_PORT = 3348
LOOPBACK_HOST = "127.0.0.1"
ALL_INTERFACES_HOST = "0.0.0.0"


class DeploymentConfigurationError(ValueError):
    """A deployment value is invalid or the persisted configuration is corrupt."""


class DeploymentConfigurationUnavailable(RuntimeError):
    """The deployment configuration cannot safely be read or atomically written."""


@dataclass(frozen=True, slots=True)
class ParsedBaseURL:
    """One canonical public URL, its origin tuple, and its mounted path prefix."""

    base_url: str
    public_origin: PublicOrigin
    prefix: str


@dataclass(frozen=True, slots=True)
class CookieScope:
    """Non-secret session-transition metadata, activated by the restart controller."""

    not_before: datetime | None = None
    legacy_paths: tuple[str, ...] = ()
    pending_previous_path: str | None = None
    activated_base_url: str | None = None
    activated_local_default: bool = False


@dataclass(frozen=True, slots=True)
class DeploymentOverrides:
    """Only fields explicitly saved by the operator, never effective fallbacks."""

    base_url: str | None = None
    port: int | None = None
    cookie_scope: CookieScope = CookieScope()
    # True listens on all interfaces, False on loopback only; None keeps the default.
    network_access: bool | None = None


@dataclass(frozen=True, slots=True)
class DeploymentSnapshot:
    """Immutable configuration for a single HTTP-service generation."""

    base_url: str
    public_origin: PublicOrigin
    prefix: str
    listening_port: int
    base_url_source: Literal["saved", "environment", "local_default"]
    port_source: Literal["cli", "saved", "default"]
    cli_port_override: int | None
    cookie_secure: bool
    session_not_before: datetime | None
    legacy_cookie_paths: tuple[str, ...]
    bind_host: str = LOOPBACK_HOST
    bind_host_source: Literal["cli", "saved", "default"] = "default"


def parse_base_url(value: str) -> ParsedBaseURL:
    """Strictly parse an absolute HTTP(S) Base URL without changing Origin grammar."""

    if not isinstance(value, str) or not value:
        raise DeploymentConfigurationError("Base URL is required")
    if any(
        ord(character) <= 32 or ord(character) == 127 or character == "\\" for character in value
    ):
        raise DeploymentConfigurationError("Base URL contains whitespace, controls, or a backslash")
    try:
        parsed = urlsplit(value)
        # Accessing port makes urlsplit reject malformed and out-of-range ports.
        _ = parsed.port
    except ValueError as error:
        raise DeploymentConfigurationError("Base URL has an invalid host or port") from error
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise DeploymentConfigurationError("Base URL must use HTTP(S) and include a host")
    if parsed.username is not None or parsed.password is not None:
        raise DeploymentConfigurationError("Base URL must not contain userinfo")
    if "?" in value or "#" in value:
        raise DeploymentConfigurationError("Base URL must not contain a query or fragment")
    try:
        origin = parse_public_origin(f"{parsed.scheme}://{parsed.netloc}")
    except OriginParseError as error:
        raise DeploymentConfigurationError(f"Base URL origin is invalid: {error}") from error
    prefix = _canonical_prefix(parsed.path)
    return ParsedBaseURL(
        base_url=origin.serialized if prefix == "/" else f"{origin.serialized}{prefix}",
        public_origin=origin,
        prefix=prefix,
    )


def validate_port(value: int) -> int:
    """Validate a listening-port override without accepting bool as an integer."""

    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 65535:
        raise DeploymentConfigurationError("port must be an integer in 1..65535")
    return value


def _canonical_prefix(path: str) -> str:
    """Normalize a URL path prefix and reject malformed or unsafe segments."""
    if not path or path == "/":
        return "/"
    segments = path.split("/")
    if not path.startswith("/") or any(segment == "" for segment in segments[1:-1]):
        raise DeploymentConfigurationError("Base URL path must not contain empty path segments")
    canonical_segments = segments[1:-1] if segments[-1] == "" else segments[1:]
    if any(segment in {".", ".."} for segment in canonical_segments):
        raise DeploymentConfigurationError("Base URL path must not contain traversal segments")
    if any(_PATH_SEGMENT.fullmatch(segment) is None for segment in canonical_segments):
        raise DeploymentConfigurationError(
            "Base URL path segments may contain only ASCII letters, digits, -, ., _, or ~; "
            "percent escapes and other characters are unsupported"
        )
    return path.rstrip("/") or "/"

