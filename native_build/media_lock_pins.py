"""Print the uv.lock pins that affect the source-built media, for cache keys.

The media recipes build PyAV and OpenCV against the locked NumPy headers and
replace the locked PyAV and OpenCV wheels. Other lockfile changes do not affect
those outputs, so release workflows key their media caches on these pins plus
the recipes and build constraints instead of the whole lockfile.

Usage: ``git show REVISION:uv.lock | python native_build/media_lock_pins.py``
"""

from __future__ import annotations

import re
import sys

MEDIA_PACKAGES = frozenset({"av", "numpy", "opencv-python", "opencv-python-headless"})
# uv writes each package table as [[package]], then its name, then its version.
_PACKAGE = re.compile(r'^\[\[package\]\]\nname = "([^"]+)"\nversion = "([^"]+)"$', re.MULTILINE)


def media_lock_pins(lock_text: str) -> list[str]:
    """Return sorted ``name==version`` lines for the media-relevant locked packages."""
    pins = {
        f"{name}=={version}"
        for name, version in _PACKAGE.findall(lock_text.replace("\r\n", "\n"))
        if name in MEDIA_PACKAGES
    }
    if not {pin.split("==", 1)[0] for pin in pins} >= {"av", "numpy", "opencv-python-headless"}:
        raise ValueError("uv.lock is missing a locked PyAV, NumPy, or headless OpenCV version")
    return sorted(pins)


def main() -> None:
    sys.stdout.write("".join(f"{pin}\n" for pin in media_lock_pins(sys.stdin.read())))


if __name__ == "__main__":
    main()
