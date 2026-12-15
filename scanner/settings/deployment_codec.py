"""Encode, decode, and merge persisted deployment overrides."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

from .deployment_model import (
    CookieScope,
    DeploymentConfigurationError,
    DeploymentOverrides,
    _canonical_prefix,
    parse_base_url,
    validate_port,
)

_VERSION = 1


def _decode_overrides(raw: object) -> DeploymentOverrides:
    """Validate persisted deployment overrides before applying them."""
    if not isinstance(raw, dict) or set(raw) - {
        "version",
        "base_url",
        "port",
        "network_access",
        "cookie_scope",
    }:
        raise DeploymentConfigurationError("deployment configuration has an invalid schema")
    if raw.get("version") != _VERSION:
        raise DeploymentConfigurationError("deployment configuration has an unsupported version")
    base_url = raw.get("base_url")
    if "base_url" in raw and not isinstance(base_url, str):
        raise DeploymentConfigurationError("deployment configuration base_url must be a string")
    if base_url is not None:
        base_url = parse_base_url(base_url).base_url
    port = raw.get("port")
    if "port" in raw and port is None:
        raise DeploymentConfigurationError("deployment configuration port must be an integer")
    if port is not None:
        port = validate_port(port)
    # Absent in files written before this setting existed; that means "off".
    network_access = raw.get("network_access")
    if "network_access" in raw and not isinstance(network_access, bool):
        raise DeploymentConfigurationError(
            "deployment configuration network_access must be boolean"
        )
    cookie_scope_raw = raw.get("cookie_scope")
    cookie_scope = _decode_cookie_scope(cookie_scope_raw)
    return DeploymentOverrides(
        base_url=base_url,
        port=port,
        network_access=network_access or None,
        cookie_scope=cookie_scope,
    )


def _decode_cookie_scope(raw: object) -> CookieScope:
    """Decode and validate the persisted cookie path scope."""
    if raw is None:
        return CookieScope()
    if not isinstance(raw, dict) or set(raw) - {
        "not_before",
        "legacy_paths",
        "pending_previous_path",
        "activated_base_url",
        "activated_local_default",
    }:
        raise DeploymentConfigurationError("deployment configuration cookie_scope is invalid")
    legacy_paths_raw = raw.get("legacy_paths")
    if not isinstance(legacy_paths_raw, list) or not all(
        isinstance(path, str) for path in legacy_paths_raw
    ):
        raise DeploymentConfigurationError("deployment configuration legacy_paths is invalid")
    legacy_paths = tuple(_canonical_prefix(path) for path in legacy_paths_raw)
    if len(set(legacy_paths)) != len(legacy_paths):
        raise DeploymentConfigurationError(
            "deployment configuration legacy_paths contains duplicates"
        )
    pending = raw.get("pending_previous_path")
    if pending is not None and not isinstance(pending, str):
        raise DeploymentConfigurationError(
            "deployment configuration pending_previous_path is invalid"
        )
    not_before_raw = raw.get("not_before")
    if not_before_raw is not None and not isinstance(not_before_raw, str):
        raise DeploymentConfigurationError("deployment configuration not_before is invalid")
    not_before = _parse_timestamp(not_before_raw) if not_before_raw is not None else None
    activated = raw.get("activated_base_url")
    if activated is not None:
        activated = parse_base_url(activated).base_url
    local_default = raw.get("activated_local_default", False)
    if not isinstance(local_default, bool):
        raise DeploymentConfigurationError("activated_local_default must be boolean")
    return CookieScope(
        activated_base_url=activated,
        activated_local_default=local_default,
        not_before=not_before,
        legacy_paths=legacy_paths,
        pending_previous_path=_canonical_prefix(pending) if pending is not None else None,
    )


def _parse_timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise DeploymentConfigurationError(
            "deployment configuration not_before is not RFC3339"
        ) from error
    if parsed.tzinfo is None:
        raise DeploymentConfigurationError(
            "deployment configuration not_before must include a timezone"
        )
    return parsed.astimezone(UTC)


def _merge_cookie_scope(current: CookieScope, proposed: CookieScope) -> CookieScope:
    """Normalize transition metadata and prevent a cutoff from moving backward."""

    not_before = proposed.not_before
    if not_before is not None:
        if not isinstance(not_before, datetime) or not_before.tzinfo is None:
            raise DeploymentConfigurationError(
                "cookie scope not_before must be a timezone-aware datetime"
            )
        not_before = not_before.astimezone(UTC)
    if current.not_before is not None:
        if not_before is None:
            not_before = current.not_before
        elif not_before < current.not_before:
            raise DeploymentConfigurationError("cookie scope not_before must not move backward")
    legacy_paths: list[str] = []
    for path in proposed.legacy_paths:
        if not isinstance(path, str):
            raise DeploymentConfigurationError("cookie scope legacy paths must be strings")
        canonical_path = _canonical_prefix(path)
        if canonical_path not in legacy_paths:
            legacy_paths.append(canonical_path)
    pending = proposed.pending_previous_path
    if pending is not None:
        if not isinstance(pending, str):
            raise DeploymentConfigurationError("cookie scope pending previous path is invalid")
        pending = _canonical_prefix(pending)
    return replace(
        proposed,
        not_before=not_before,
        legacy_paths=tuple(legacy_paths),
        pending_previous_path=pending,
    )


def _encode_overrides(overrides: DeploymentOverrides) -> dict[str, object]:
    """Serialize deployment overrides into the persisted configuration shape."""
    payload: dict[str, object] = {"version": _VERSION}
    if overrides.base_url is not None:
        payload["base_url"] = overrides.base_url
    if overrides.port is not None:
        payload["port"] = overrides.port
    # Older versions reject unknown keys, so only an enabled setting is written.
    if overrides.network_access:
        payload["network_access"] = True
    scope = overrides.cookie_scope
    if scope != CookieScope():
        cookie_scope: dict[str, object] = {"legacy_paths": list(scope.legacy_paths)}
        if scope.not_before is not None:
            cookie_scope["not_before"] = (
                scope.not_before.astimezone(UTC).isoformat().replace("+00:00", "Z")
            )
        if scope.pending_previous_path is not None:
            cookie_scope["pending_previous_path"] = scope.pending_previous_path
        if scope.activated_base_url is not None:
            cookie_scope["activated_base_url"] = scope.activated_base_url
            cookie_scope["activated_local_default"] = scope.activated_local_default
        payload["cookie_scope"] = cookie_scope
    return payload
