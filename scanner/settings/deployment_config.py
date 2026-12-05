"""Persist and resolve the deployment address independently of authentication settings.

The deployment file deliberately contains only explicit operator overrides.  Its
derived effective URL is never written back, so a port-only save cannot accidentally
turn an environment seed (or the localhost default) into a permanent override.
"""

from __future__ import annotations

import json
import os
from contextlib import ExitStack
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import RLock
from typing import Literal, Mapping, cast

from scanner.runtime.durability import atomic_write_bytes
from scanner.runtime.maintenance import DatabaseMaintenance
from scanner.runtime.runtime_paths import ensure_user_private_directory

from .deployment_codec import _decode_overrides, _encode_overrides
from .deployment_values import (
    ALL_INTERFACES_HOST,
    DEFAULT_LISTENING_PORT,
    LOOPBACK_HOST,
    CookieScope,
    DeploymentConfigurationError,
    DeploymentConfigurationUnavailable,
    DeploymentOverrides,
    DeploymentSnapshot,
    ParsedBaseURL,
    _canonical_prefix,
    parse_base_url,
    validate_port,
)

try:  # POSIX is a supported deployment target; keep imports usable on Windows tests.
    import fcntl
except ImportError:  # pragma: no cover - exercised only on non-POSIX platforms
    fcntl = None  # type: ignore[assignment]

__all__ = [
    "DEFAULT_LISTENING_PORT",
    "CookieScope",
    "DeploymentConfigurationError",
    "DeploymentConfigurationUnavailable",
    "DeploymentOverrides",
    "DeploymentSnapshot",
    "DeploymentStore",
    "ParsedBaseURL",
    "parse_base_url",
    "resolve_deployment_snapshot",
    "validate_port",
]

_FILENAME = "deployment.json"
_LOCK_FILENAME = "deployment.json.lock"
_UNSET = object()


class DeploymentStore:
    """Read and atomically update `${data_dir}/deployment.json` under a file lock."""

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = Path(data_dir)
        self._path = self._data_dir / _FILENAME
        self._lock_path = self._data_dir / _LOCK_FILENAME
        self._thread_lock = RLock()

    @property
    def path(self) -> Path:
        return self._path

    def read(self) -> DeploymentOverrides:
        if not self._data_dir.exists():
            return DeploymentOverrides()
        if not self._data_dir.is_dir():
            raise DeploymentConfigurationUnavailable(
                "Deployment configuration directory is not a directory"
            )
        with self._locked(create_directory=False):
            return self._read_unlocked()

    def update(
        self,
        *,
        base_url: str | None | object = _UNSET,
        port: int | None | object = _UNSET,
        cookie_scope: CookieScope | object = _UNSET,
        network_access: bool | None | object = _UNSET,
    ) -> DeploymentOverrides:
        """Validate a merged update then replace the file atomically.

        Omitted fields are retained.  ``None`` clears a saved base URL, port, or
        network-access choice; callers cannot select a persistence location.
        """

        with self._locked(create_directory=True):
            current = self._read_unlocked()
            proposed = self._proposed_overrides(
                current,
                base_url=base_url,
                port=port,
                cookie_scope=cookie_scope,
                network_access=network_access,
            )
            self._write_unlocked(proposed)
            return proposed

    def activate(self, snapshot: DeploymentSnapshot) -> DeploymentSnapshot:
        """Commit scope after startup/bind succeeds, before serving requests.

        Remember the last activated scope for offline edits and environment changes.
        Port-only changes between implicit local scopes retain sessions.
        """
        with self._locked(create_directory=True):
            current = self._read_unlocked()
            scope = current.cookie_scope
            previous = (
                parse_base_url(scope.activated_base_url)
                if scope.activated_base_url is not None else None
            )
            changed = (
                previous is not None
                and (previous.public_origin != snapshot.public_origin
                     or previous.prefix != snapshot.prefix)
                and not (scope.activated_local_default
                         and snapshot.base_url_source == "local_default")
            )
            changed = changed or (previous is None and scope.pending_previous_path is not None)
            cutoff = scope.not_before
            paths = list(scope.legacy_paths)
            if changed:
                cutoff = (
                    max(datetime.now(UTC), cutoff + timedelta(microseconds=1))
                    if cutoff else datetime.now(UTC)
                )
                old_path = previous.prefix if previous else scope.pending_previous_path
                if old_path is not None and old_path not in paths:
                    paths.append(old_path)
            activated = replace(
                scope, not_before=cutoff, legacy_paths=tuple(paths),
                pending_previous_path=None, activated_base_url=snapshot.base_url,
                activated_local_default=snapshot.base_url_source == "local_default",
            )
            self._write_unlocked(replace(current, cookie_scope=activated))
            return replace(snapshot, session_not_before=cutoff, legacy_cookie_paths=tuple(paths))

    def preview_update(
        self,
        current: DeploymentOverrides,
        *,
        base_url: str | None | object = _UNSET,
        port: int | None | object = _UNSET,
        cookie_scope: CookieScope | object = _UNSET,
        network_access: bool | None | object = _UNSET,
    ) -> DeploymentOverrides:
        """Validate and merge an update without touching the deployment file.

        Settings uses this to resolve the complete next-start configuration before
        persisting anything.  Keeping it beside ``update`` means callers do not
        recreate field semantics or URL parsing just to reject an invalid combined
        change atomically.
        """

        if not isinstance(current, DeploymentOverrides):
            raise TypeError("current must be DeploymentOverrides")
        return self._proposed_overrides(
            current,
            base_url=base_url,
            port=port,
            cookie_scope=cookie_scope,
            network_access=network_access,
        )

    @staticmethod
    def _proposed_overrides(
        current: DeploymentOverrides,
        *,
        base_url: str | None | object,
        port: int | None | object,
        cookie_scope: CookieScope | object,
        network_access: bool | None | object = _UNSET,
    ) -> DeploymentOverrides:
        """Return one validated merged override object for preview or persistence."""

        if base_url is not _UNSET and base_url is not None:
            if not isinstance(base_url, str) or not base_url:
                raise DeploymentConfigurationError("Base URL must be a non-empty string or null")
            base_url = parse_base_url(base_url).base_url
        if port is not _UNSET and port is not None:
            port = validate_port(cast(int, port))
        if cookie_scope is not _UNSET and not isinstance(cookie_scope, CookieScope):
            raise DeploymentConfigurationError("cookie scope is invalid")
        if network_access is not _UNSET and network_access is not None:
            if not isinstance(network_access, bool):
                raise DeploymentConfigurationError("network access must be a boolean or null")
        return DeploymentOverrides(
            base_url=current.base_url if base_url is _UNSET else cast(str | None, base_url),
            port=current.port if port is _UNSET else cast(int | None, port),
            cookie_scope=(
                current.cookie_scope
                if cookie_scope is _UNSET
                else _merge_cookie_scope(current.cookie_scope, cast(CookieScope, cookie_scope))
            ),
            network_access=(
                current.network_access
                if network_access is _UNSET
                else cast(bool | None, network_access)
            ),
        )

    def _read_unlocked(self) -> DeploymentOverrides:
        try:
            with self._path.open("r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except FileNotFoundError:
            return DeploymentOverrides()
        except (OSError, json.JSONDecodeError) as error:
            raise DeploymentConfigurationUnavailable(
                f"Unable to read deployment configuration: {error}"
            ) from error
        return _decode_overrides(raw)

    def _write_unlocked(self, overrides: DeploymentOverrides) -> None:
        """Atomically replace the deployment configuration while the lock is held."""
        payload = _encode_overrides(overrides)
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        try:
            atomic_write_bytes(
                self._path, encoded.encode("utf-8"), prefix=".deployment-", suffix=".tmp"
            )
            try:
                self._path.chmod(0o600)
            except OSError:
                pass
        except OSError as error:
            raise DeploymentConfigurationUnavailable(
                f"Unable to write deployment configuration: {error}"
            ) from error

    class _Lock:
        def __init__(self, store: "DeploymentStore", *, create_directory: bool) -> None:
            self._store = store
            self._create_directory = create_directory
            self._handle = None
            self._lease = ExitStack()

        def __enter__(self) -> None:
            """Acquire the deployment configuration lock for a read or update transaction."""
            self._lease.enter_context(DatabaseMaintenance(self._store._data_dir).worker_lease())
            acquired = False
            try:
                self._store._thread_lock.acquire()
                acquired = True
                if self._create_directory:
                    ensure_user_private_directory(self._store._data_dir)
                self._handle = self._store._lock_path.open("a+", encoding="utf-8")
                try:
                    self._store._lock_path.chmod(0o600)
                except OSError:
                    pass
                if fcntl is not None:
                    fcntl.flock(self._handle.fileno(), fcntl.LOCK_EX)
            except BaseException as error:
                if acquired:
                    self._store._thread_lock.release()
                self._lease.close()
                if isinstance(error, OSError):
                    raise DeploymentConfigurationUnavailable(
                        f"Unable to lock deployment configuration: {error}"
                    ) from error
                raise

        def __exit__(self, *_: object) -> None:
            try:
                if self._handle is not None:
                    if fcntl is not None:
                        fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
                    self._handle.close()
            finally:
                try:
                    self._store._thread_lock.release()
                finally:
                    self._lease.close()

    def _locked(self, *, create_directory: bool) -> "DeploymentStore._Lock":
        return self._Lock(self, create_directory=create_directory)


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


def resolve_deployment_snapshot(
    *,
    store: DeploymentStore,
    overrides: DeploymentOverrides | None = None,
    cli_port_override: int | None = None,
    environment: Mapping[str, str] | None = None,
    bind_host: str | None = None,
    auth_cookie_secure: bool = True,
    auth_cookie_secure_overridden: bool = False,
) -> DeploymentSnapshot:
    """Resolve one next-start snapshot without mutating Settings or the saved file.

    ``bind_host`` is an explicit ``--host`` override; when omitted, the saved
    network-access choice selects all interfaces or loopback.
    """

    overrides = store.read() if overrides is None else overrides
    bind_host_source: Literal["cli", "saved", "default"]
    if bind_host is not None:
        bind_host_source = "cli"
    elif overrides.network_access is not None:
        bind_host = ALL_INTERFACES_HOST if overrides.network_access else LOOPBACK_HOST
        bind_host_source = "saved"
    else:
        bind_host = LOOPBACK_HOST
        bind_host_source = "default"
    if cli_port_override is not None:
        port = validate_port(cli_port_override)
        port_source: Literal["cli", "saved", "default"] = "cli"
    elif overrides.port is not None:
        port = overrides.port
        port_source = "saved"
    else:
        port = DEFAULT_LISTENING_PORT
        port_source = "default"

    if overrides.base_url is not None:
        parsed = parse_base_url(overrides.base_url)
        base_url_source: Literal["saved", "environment", "local_default"] = "saved"
    else:
        environment_seed = _environment_value(
            environment if environment is not None else os.environ, "EDITARR_BASE_URL"
        )
        if environment_seed is not None:
            parsed = parse_base_url(environment_seed)
            base_url_source = "environment"
        else:
            if bind_host not in {LOOPBACK_HOST, ALL_INTERFACES_HOST, "::"}:
                raise DeploymentConfigurationError(
                    "A Base URL is required unless binding to loopback or all interfaces"
                )
            parsed = parse_base_url(f"http://localhost:{port}/")
            base_url_source = "local_default"

    if base_url_source == "local_default":
        if auth_cookie_secure_overridden and auth_cookie_secure:
            raise DeploymentConfigurationError(
                "EDITARR_AUTH_COOKIE_SECURE=true conflicts with local HTTP deployment"
            )
        cookie_secure = False
    elif parsed.public_origin.scheme == "http":
        if auth_cookie_secure or not auth_cookie_secure_overridden:
            raise DeploymentConfigurationError(
                "An HTTP Base URL requires EDITARR_AUTH_COOKIE_SECURE=false"
            )
        cookie_secure = False
    else:
        cookie_secure = True

    return DeploymentSnapshot(
        base_url=parsed.base_url,
        public_origin=parsed.public_origin,
        prefix=parsed.prefix,
        listening_port=port,
        base_url_source=base_url_source,
        port_source=port_source,
        cli_port_override=cli_port_override,
        cookie_secure=cookie_secure,
        session_not_before=overrides.cookie_scope.not_before,
        legacy_cookie_paths=overrides.cookie_scope.legacy_paths,
        bind_host=bind_host,
        bind_host_source=bind_host_source,
    )


def _environment_value(environment: Mapping[str, str], name: str) -> str | None:
    normalized = name.casefold()
    for key, value in environment.items():
        if key.casefold() == normalized:
            return value
    return None
