"""The suite never uses the installed app's per-user Editarr locations."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from scanner.runtime import native_lifecycle, process_control
from scanner.runtime.ipc_root import IpcRootConfigurationError, ipc_root
from scanner.runtime.runtime_paths import get_runtime_paths
from scanner.settings.config import settings
from tests.conftest import CLEARED_VARIABLES, IPC_DIR_ENV, ISOLATED_LOCATIONS, REAL_HOME_ENV


def _root() -> Path:
    return Path(os.environ["HOME"]).resolve().parent


def test_user_location_variables_point_into_the_scratch_root():
    root = _root()
    for name, child in ISOLATED_LOCATIONS.items():
        assert Path(os.environ[name]).resolve() == (root / child).resolve(), name
    for name in CLEARED_VARIABLES:
        assert name not in os.environ, name
    assert not Path(os.environ[REAL_HOME_ENV]).resolve().is_relative_to(root)


def _editarr_dirs(home: Path) -> list[Path]:
    """The installed app's per-user folders under a real home, on every platform."""
    return [
        home / "Library" / "Application Support" / "Editarr",
        home / "Library" / "Caches" / "Editarr",
        home / "Library" / "Logs" / "Editarr",
        home / "AppData" / "Local" / "Editarr",
        home / ".local" / "share" / "editarr",
        home / ".local" / "state" / "editarr",
        home / ".config" / "editarr",
        home / ".cache" / "editarr",
    ]


def isolation_problem(path: Path, root: Path, real_home: Path) -> str | None:
    """Why `path` escapes the scratch root, or None. The root itself may sit beneath the
    real home (Windows keeps %TEMP% under the profile), so only containment counts."""
    path = path.resolve()
    if path.is_relative_to(root):
        return None
    if any(path.is_relative_to(app) for app in _editarr_dirs(real_home)):
        return "inside the installed app's folders"
    return "outside the scratch root"


def test_isolation_allows_a_scratch_root_beneath_the_real_home(tmp_path):
    home = tmp_path / "Users" / "ada"
    root = home / "AppData" / "Local" / "Temp" / "editarr-tests-x"
    inside = root / "home" / "AppData" / "Local" / "Editarr" / "Logs"
    assert isolation_problem(inside, root, home) is None
    real_logs = home / "AppData" / "Local" / "Editarr" / "Logs"
    assert isolation_problem(real_logs, root, home) == "inside the installed app's folders"
    assert isolation_problem(tmp_path / "elsewhere", root, home) == "outside the scratch root"


def test_settings_resolve_inside_the_scratch_root():
    root = _root()
    real_home = Path(os.environ[REAL_HOME_ENV]).resolve()
    paths = get_runtime_paths()
    for path in (
        settings.data_dir, settings.log_dir, settings.cache_dir, settings.model_cache,
        paths.data_dir, paths.log_dir, paths.cache_dir, paths.config_dir,
    ):
        assert isolation_problem(Path(path), root, real_home) is None, path


@pytest.mark.skipif(os.name != "posix", reason="POSIX control sockets only")
def test_control_sockets_use_the_test_owned_ipc_root():
    owned = Path(os.environ[IPC_DIR_ENV]).resolve()
    production = Path("/tmp", f"editarr-ipc-{os.getuid()}").resolve()
    assert not owned.is_relative_to(production)
    assert ipc_root().resolve() == owned
    endpoints = (
        process_control.worker_control_path("12345678-scan", "token"),
        process_control.controller_control_path(),
        native_lifecycle._endpoint(get_runtime_paths(), "token"),
    )
    for endpoint in endpoints:
        path = Path(endpoint).resolve()
        assert path.is_relative_to(owned), path
        assert not path.is_relative_to(production), path


@pytest.mark.skipif(os.name != "posix", reason="POSIX control sockets only")
def test_ipc_root_override_must_be_short_absolute_and_private(tmp_path, monkeypatch):
    owned = Path(os.environ[IPC_DIR_ENV])
    for value in ("relative/eipc", "/tmp/" + "x" * 40):
        monkeypatch.setenv(IPC_DIR_ENV, value)
        with pytest.raises(IpcRootConfigurationError):
            ipc_root()
    shared = owned / "shared"
    shared.mkdir(mode=0o755)
    shared.chmod(0o755)
    monkeypatch.setenv(IPC_DIR_ENV, str(shared))
    with pytest.raises(IpcRootConfigurationError, match="0700"):
        ipc_root()
    link = owned / "link"
    link.symlink_to(tmp_path)
    monkeypatch.setenv(IPC_DIR_ENV, str(link))
    with pytest.raises(IpcRootConfigurationError, match="real directory"):
        ipc_root()
    created = owned / "new"
    monkeypatch.setenv(IPC_DIR_ENV, str(created))
    assert ipc_root() == created
    assert created.stat().st_mode & 0o777 == 0o700
    monkeypatch.delenv(IPC_DIR_ENV)
    assert ipc_root() == Path("/tmp", f"editarr-ipc-{os.getuid()}")
