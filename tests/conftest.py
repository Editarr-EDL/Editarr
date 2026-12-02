"""Shared pytest configuration for the Python suite."""

import atexit
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from tests.subprocess_environment import IPC_DIR_ENV

REAL_HOME_ENV = "EDITARR_TESTS_REAL_HOME"
# Per-user locations redirected into the scratch root (relative paths). HOME covers
# POSIX; USERPROFILE, APPDATA and LOCALAPPDATA cover Windows, where Path.home() reads
# USERPROFILE, matching the Windows lifecycle harness in scripts/build_release.py.
ISOLATED_LOCATIONS = {
    "HOME": "home",
    "USERPROFILE": "home",
    "APPDATA": "home/AppData/Roaming",
    "LOCALAPPDATA": "home/AppData/Local",
    "XDG_DATA_HOME": "xdg/data",
    "XDG_CONFIG_HOME": "xdg/config",
    "XDG_STATE_HOME": "xdg/state",
    "XDG_CACHE_HOME": "xdg/cache",
}
# Cleared so nothing falls back to the real profile or app folders.
CLEARED_VARIABLES = (
    "HOMEDRIVE", "HOMEPATH", "EDITARR_DATA_DIR", "EDITARR_LOG_DIR", "EDITARR_MODEL_CACHE",
    "EDITARR_DECISION_MODELS_DIR",
)


def _keep_real_uv_cache() -> None:
    """Pin uv's shared package cache before HOME and XDG_CACHE_HOME are redirected.

    The cache holds no Editarr data; packaging tests run `uv build --offline` and need
    the cached build backend, which an empty scratch cache cannot provide.
    """
    if os.environ.get("UV_CACHE_DIR") or not (uv := shutil.which("uv")):
        return
    try:
        cache = subprocess.run(
            [uv, "cache", "dir"], check=True, capture_output=True, text=True, timeout=30
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return
    if cache:
        os.environ["UV_CACHE_DIR"] = cache


def _isolate_user_locations() -> Path:
    """Point every per-user Editarr location at a private scratch root.

    Runs before any `scanner` import, because settings resolve the data, log and cache
    directories from the home and app-data roots at import time. Without this the
    suite, and the subprocesses it starts, would use and log into the installed app's
    directories. The EDITARR_* path overrides are cleared rather than set, so the
    default-path logic under test resolves inside the scratch home. The real home is
    kept in EDITARR_TESTS_REAL_HOME for tools such as docker that need their config.
    EDITARR_IPC_DIR is always replaced with a private short directory for sockets.
    """
    root = Path(tempfile.mkdtemp(prefix="editarr-tests-"))
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    os.environ.setdefault(REAL_HOME_ENV, str(Path.home()))
    _keep_real_uv_cache()
    locations = dict(ISOLATED_LOCATIONS)
    if os.name == "nt":
        locations.update(TEMP="tmp", TMP="tmp")
    for name, child in locations.items():
        path = root / child
        path.mkdir(parents=True, exist_ok=True)
        os.environ[name] = str(path)
    for name in CLEARED_VARIABLES:
        os.environ.pop(name, None)
    os.environ[IPC_DIR_ENV] = _private_ipc_directory()
    return root


def _private_ipc_directory() -> str:
    """Create this process's short, owner-only control-socket root under /tmp.

    Without it, worker, controller and launcher sockets would share the installed
    app's /tmp/editarr-ipc-<uid> namespace. Each pytest process (including every
    xdist worker) replaces any inherited value with its own directory, and
    subprocesses inherit it through os.environ.
    """
    ipc = tempfile.mkdtemp(prefix="eipc-", dir="/tmp" if os.name == "posix" else None)
    atexit.register(shutil.rmtree, ipc, ignore_errors=True)
    return ipc


ISOLATED_ROOT = _isolate_user_locations()
IPC_ROOT = os.environ[IPC_DIR_ENV]

import pytest  # noqa: E402

from scanner.persistence.migrations import preflight, runner  # noqa: E402
from scanner.runtime.maintenance import DatabaseMaintenance  # noqa: E402

_real_migrate_fresh_database = runner.migrate_fresh_database
_template: bytes | None = None
_use_real_migrations = False


def _template_bytes() -> bytes:
    """Migrate one head database per worker process and keep its bytes."""
    global _template
    if _template is None:
        directory = Path(tempfile.mkdtemp(prefix="editarr-template-"))
        try:
            _real_migrate_fresh_database(directory / "scanner.db", directory)
            _template = (directory / "scanner.db").read_bytes()
        finally:
            shutil.rmtree(directory, ignore_errors=True)
    return _template


def _migrate_fresh_from_template(
    database_path: Path, data_dir: Path, *, timeout: float = 10.0
) -> None:
    """Copy the head template under the same lock and refusals as the real entry point.

    Tests marked ``real_migrations`` and paths without a parent directory run the
    packaged migrations instead.
    """
    database_path = Path(database_path)
    if _use_real_migrations or not database_path.parent.is_dir():
        _real_migrate_fresh_database(database_path, data_dir, timeout=timeout)
        return
    template = _template_bytes()
    if database_path.exists() or database_path.is_symlink():
        raise FileExistsError("Fresh migration refuses an existing database")
    with DatabaseMaintenance(data_dir).exclusive(timeout=timeout):
        if database_path.exists() or database_path.is_symlink():
            raise FileExistsError("Fresh migration refuses an existing database")
        database_path.write_bytes(template)


# Test modules import this name after conftest loads, so they receive the fast path too.
runner.migrate_fresh_database = _migrate_fresh_from_template
preflight.migrate_fresh_database = _migrate_fresh_from_template


@pytest.fixture(autouse=True)
def _fresh_migration_mode(request):
    global _use_real_migrations
    _use_real_migrations = request.node.get_closest_marker("real_migrations") is not None
    yield
    _use_real_migrations = False


def pytest_unconfigure(config):
    """Remove the socket root even when an xdist worker exits without atexit."""
    shutil.rmtree(IPC_ROOT, ignore_errors=True)
