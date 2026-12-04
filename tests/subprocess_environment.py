"""Environment helpers for Editarr subprocesses started by tests."""

from __future__ import annotations

import os
from collections.abc import Mapping

IPC_DIR_ENV = "EDITARR_IPC_DIR"


def environment_without_editarr_settings(
    environ: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Copy ``environ`` without EDITARR_* settings, keeping the test-owned IPC root.

    Children must still place control sockets in the suite's private directory, never
    the installed app's default namespace.
    """
    source = os.environ if environ is None else environ
    return {
        key: value
        for key, value in source.items()
        if not key.upper().startswith("EDITARR_") or key == IPC_DIR_ENV
    }
