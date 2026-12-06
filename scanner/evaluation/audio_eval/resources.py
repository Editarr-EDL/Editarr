"""Measure wall time, CPU time and memory for one model run in its own process.

On macOS `lifetime_max_phys_footprint` (from `proc_pid_rusage`) is the process's peak
physical footprint, which also counts Metal and other unified-memory allocations that
resident-set size misses; elsewhere it is None and `peak_rss_mb` is the best figure.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import platform
import time
from typing import Any

from scanner.evaluation.folder_eval.run_meta import process_peak_rss_mb

_RUSAGE_INFO_V4 = 4
# rusage_info_v4: a 16-byte uuid followed by uint64 fields; the indices used below.
_FIELDS = 35
_PHYS_FOOTPRINT, _LIFETIME_MAX_FOOTPRINT = 7, 28


def _rusage_info() -> list[int] | None:
    if platform.system() != "Darwin":
        return None
    try:
        library = ctypes.CDLL(ctypes.util.find_library("proc") or "libproc.dylib")
    except OSError:
        return None

    class RusageInfo(ctypes.Structure):
        _fields_ = [("uuid", ctypes.c_uint8 * 16), ("values", ctypes.c_uint64 * _FIELDS)]

    info = RusageInfo()
    if library.proc_pid_rusage(os.getpid(), _RUSAGE_INFO_V4, ctypes.byref(info)) != 0:
        return None
    return list(info.values)


def footprint_mb() -> tuple[float | None, float | None]:
    """Current and lifetime-peak physical footprint in MiB (None when unavailable)."""
    values = _rusage_info()
    if values is None:
        return None, None
    return (round(values[_PHYS_FOOTPRINT] / 2**20, 1),
            round(values[_LIFETIME_MAX_FOOTPRINT] / 2**20, 1))


class RunTracker:
    """Collects timings for a load phase and per-film inference."""

    def __init__(self) -> None:
        self.started = time.perf_counter()
        self.cpu_started = os.times()
        self.baseline_footprint_mb, _ = footprint_mb()
        self.baseline_rss_mb = process_peak_rss_mb()
        self.load_s: float | None = None

    def stats(self) -> dict[str, Any]:
        cpu = os.times()
        wall = time.perf_counter() - self.started
        user = cpu.user - self.cpu_started.user
        system = cpu.system - self.cpu_started.system
        _, peak_footprint = footprint_mb()
        return {
            "wall_s": round(wall, 2),
            "load_s": None if self.load_s is None else round(self.load_s, 2),
            "cpu_user_s": round(user, 2),
            "cpu_system_s": round(system, 2),
            "avg_cpu_cores": round((user + system) / wall, 2) if wall else None,
            "baseline_rss_mb": self.baseline_rss_mb,
            "peak_rss_mb": process_peak_rss_mb(),
            "baseline_footprint_mb": self.baseline_footprint_mb,
            "peak_footprint_mb": peak_footprint,
            "cpu_count": os.cpu_count(),
            "machine": f"{platform.system()} {platform.release()} {platform.machine()}",
        }
