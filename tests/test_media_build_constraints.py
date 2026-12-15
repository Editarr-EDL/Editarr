"""Pin the reproducible source-built media inputs used by the native releases."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from native_build.media_lock_pins import media_lock_pins

PLATFORMS = ("macos", "linux", "windows")
RECIPES = {
    "macos": "native_build/macos/build_media.sh",
    "linux": "native_build/linux/build_media.sh",
    "windows": "native_build/windows/build_media_wheels.ps1",
}
WORKFLOWS = {
    "macos": ".github/workflows/release.yml",
    "linux": ".github/workflows/native14-linux-package.yml",
    "windows": ".github/workflows/native13-windows-package.yml",
}


def _pins(path: Path) -> dict[str, str]:
    lines = [
        line for line in path.read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    ]
    assert all(re.fullmatch(r"[a-z0-9-]+==[0-9][0-9.]*", line) for line in lines), lines
    return dict(line.split("==") for line in lines)


@pytest.mark.parametrize("platform", PLATFORMS)
def test_every_media_sdist_build_uses_its_exact_build_constraints(platform):
    recipe = Path(RECIPES[platform]).read_text(encoding="utf-8")
    builds = re.findall(r"uv build\b(?:[^\n]*\\\n)*[^\n]*", recipe)

    assert len(builds) == 2
    for build, sdist, constraints in zip(
        builds,
        ("av-18.1.0.tar.gz", "$opencv"),
        ("av-build-constraints.txt", "opencv-build-constraints.txt"),
    ):
        assert sdist in build
        assert "--build-constraints" in build and constraints in build


def test_platforms_share_known_good_opencv_and_pyav_build_pins():
    directory = Path("native_build")
    opencv = {p: _pins(directory / p / "opencv-build-constraints.txt") for p in PLATFORMS}
    av = {p: _pins(directory / p / "av-build-constraints.txt") for p in PLATFORMS}

    assert opencv["macos"] == opencv["linux"] == opencv["windows"]
    assert av["macos"] == av["linux"] == av["windows"]
    # scikit-build 1.0 removed skbuild.cmaker.CMaker, which OpenCV's setup.py calls.
    assert opencv["linux"]["scikit-build"] == "0.19.1"
    # OpenCV adds cmake dynamically when no system CMake is present (macOS, Rocky).
    assert {"cmake", "numpy", "packaging", "pip", "setuptools", "wheel"} <= set(opencv["linux"])
    assert {"cython", "setuptools"} == set(av["linux"])


def test_macos_source_archive_ships_the_recipe_with_its_constraints():
    script = Path("scripts/build_macos_distribution.sh").read_text(encoding="utf-8")

    copy = re.search(r"cp native_build/macos/build_media\.sh[^\n]*\\\n[^\n]*\"\$sources/\"", script)
    assert copy is not None
    assert "av-build-constraints.txt" in copy.group(0)
    assert "opencv-build-constraints.txt" in copy.group(0)


@pytest.mark.parametrize("platform", PLATFORMS)
def test_media_cache_keys_track_build_inputs_but_not_the_whole_lockfile(platform):
    workflow = Path(WORKFLOWS[platform]).read_text(encoding="utf-8")

    assert "uv.lock\" | python" in workflow
    assert "native_build/media_lock_pins.py" in workflow
    assert f"native_build/{platform}/av-build-constraints.txt" in workflow
    assert f"native_build/{platform}/opencv-build-constraints.txt" in workflow
    assert not re.search(r"(rev-parse|\$paths = @\()[^)]*:uv\.lock", workflow)


def _package(name: str, version: str) -> str:
    return f'[[package]]\nname = "{name}"\nversion = "{version}"\nsource = {{ registry = "x" }}\n'


def test_media_lock_pins_ignore_unrelated_lock_changes():
    media = _package("av", "18.1.0") + _package("numpy", "2.4.6") + _package(
        "opencv-python-headless", "5.0.0.93"
    )
    before = _package("httpx2", "2.13.0") + media
    after = (media + _package("model2vec", "0.12.1")).replace("\n", "\r\n")

    assert media_lock_pins(before) == media_lock_pins(after) == [
        "av==18.1.0", "numpy==2.4.6", "opencv-python-headless==5.0.0.93",
    ]
    assert media_lock_pins(media.replace("2.4.6", "2.5.2")) != media_lock_pins(media)


def test_media_lock_pins_reject_a_lock_without_the_media_packages():
    with pytest.raises(ValueError, match="missing"):
        media_lock_pins(_package("numpy", "2.4.6"))


def test_media_lock_pins_reads_the_repository_lock():
    pins = media_lock_pins(Path("uv.lock").read_text(encoding="utf-8"))

    assert "opencv-python-headless==5.0.0.93" in pins
    assert "av==18.1.0" in pins
