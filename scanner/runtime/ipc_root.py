"""Resolve the owner-private POSIX directory that holds Editarr control sockets.

Worker, controller and native-launcher control endpoints are AF_UNIX sockets. macOS
limits a socket pathname to 103 bytes, so they use the runtime temp directory only
when it is short and otherwise a short namespace, ``/tmp/editarr-ipc-<uid>`` by
default. An absolute ``EDITARR_IPC_DIR`` replaces that namespace for every control
socket, which lets test suites and side-by-side instances avoid the installed
app's sockets. Keep the override short (at most ``MAX_IPC_ROOT_BYTES``) so the
longest endpoint still fits; it must be a real directory owned by the current
user with no group or other access, and is created with mode 0700 when missing.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from scanner.runtime.runtime_paths import (
    USER_PRIVATE_DIRECTORY_MODE,
    ensure_user_private_directory,
)

IPC_DIR_ENV = "EDITARR_IPC_DIR"
# Longest relative endpoint: "/editarr-launcher-control/instance-<32 hex>.sock" (72
# bytes); 103 usable sun_path bytes on macOS leave 31 for the root.
MAX_IPC_ROOT_BYTES = 31
# Runtime temp directories longer than this fall back to the short namespace.
_MAX_TEMP_SOCKET_ROOT_BYTES = 55


class IpcRootConfigurationError(ValueError):
    """``EDITARR_IPC_DIR`` is relative, too long, or not an owner-private directory."""


def _override_root(value: str) -> Path:
    root = Path(value)
    if not root.is_absolute():
        raise IpcRootConfigurationError(f"{IPC_DIR_ENV} must be an absolute path; got {value!r}")
    if len(os.fsencode(value)) > MAX_IPC_ROOT_BYTES:
        raise IpcRootConfigurationError(
            f"{IPC_DIR_ENV} must be at most {MAX_IPC_ROOT_BYTES} bytes so control "
            f"socket paths fit the AF_UNIX limit; got {value!r}"
        )
    try:
        root.mkdir(mode=USER_PRIVATE_DIRECTORY_MODE)
    except FileExistsError:
        pass
    info = root.lstat()
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise IpcRootConfigurationError(f"{IPC_DIR_ENV} must be a real directory: {value!r}")
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise IpcRootConfigurationError(
            f"{IPC_DIR_ENV} must be owned by the current user with mode 0700: {value!r}"
        )
    return root


def ipc_root() -> Path:
    """Return the short socket namespace: ``EDITARR_IPC_DIR`` or ``/tmp/editarr-ipc-<uid>``.

    Only call this on POSIX. The override is validated (and created) on every call
    so a replaced or loosened directory is refused before a socket is placed in it.
    """

    override = os.environ.get(IPC_DIR_ENV, "")
    if override:
        return _override_root(override)
    return Path("/tmp") / f"editarr-ipc-{os.getuid()}"


def control_socket_directory(temp_dir: Path, name: str) -> Path:
    """Create and return the owner-private directory ``name`` for control sockets.

    ``temp_dir`` is the runtime temp root, used when ``EDITARR_IPC_DIR`` is unset and
    ``temp_dir / name`` is short enough for an AF_UNIX path; otherwise the
    directory lives under :func:`ipc_root`.
    """

    candidate = Path(temp_dir) / name
    if os.name == "posix" and (
        os.environ.get(IPC_DIR_ENV)
        or len(os.fsencode(str(candidate))) > _MAX_TEMP_SOCKET_ROOT_BYTES
    ):
        candidate = ipc_root() / name
    return ensure_user_private_directory(candidate)
