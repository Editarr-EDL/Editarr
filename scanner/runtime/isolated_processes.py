"""Isolate short-lived POSIX scan helpers and stop them with their descendants."""

from __future__ import annotations

import os
import signal
from typing import Any


def enter_isolated_visual_worker() -> None:
    """Detach a short-lived POSIX visual worker inside the lifecycle adapter."""

    if os.name != "posix":
        return
    try:
        os.setsid()
    except OSError:
        return


def terminate_isolated_process(process: Any) -> None:
    """Stop a multiprocessing scan helper and its POSIX descendants safely."""

    process_group: int | None = None
    if process.pid and os.name == "posix":
        try:
            candidate = os.getpgid(process.pid)
        except ProcessLookupError:
            candidate = None
        if candidate is not None and candidate != os.getpgrp():
            process_group = candidate
    if process_group is not None:
        try:
            os.killpg(process_group, signal.SIGTERM)
        except ProcessLookupError:
            pass
    else:
        try:
            process.terminate()
        except ProcessLookupError:
            pass
    process.join(timeout=2)
    if process.is_alive():
        if process_group is not None:
            try:
                os.killpg(process_group, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            try:
                process.kill()
            except ProcessLookupError:
                pass
        process.join()
