"""Wheel artifacts must not depend on .gitignore to exclude local build state."""

import shutil
import subprocess
import zipfile
from pathlib import Path


def test_wheel_excludes_local_state_without_gitignore(tmp_path):
    root = Path(__file__).parents[1]
    project = tmp_path / "project"
    project.mkdir()
    for name in ("pyproject.toml", "README.md"):
        shutil.copyfile(root / name, project / name)
    (project / "web").mkdir()
    shutil.copyfile(root / "web/package.json", project / "web/package.json")
    shutil.copytree(
        root / "scanner", project / "scanner", ignore=shutil.ignore_patterns("__pycache__")
    )
    shutil.copytree(root / "web/dist", project / "scanner/frontend")
    (project / "scripts").mkdir()
    for name in ("hatch_build.py", "release_assets.py"):
        shutil.copyfile(root / "scripts" / name, project / "scripts" / name)
    local_state = (
        "scanner/pipeline/__pycache__/visual.cpython-311.pyc",
        "scanner/pipeline/stale.pyc",
        "scanner/http/.DS_Store",
    )
    for relative in local_state:
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"local")
    output = tmp_path / "dist"

    subprocess.run(
        ["uv", "build", "--offline", "--wheel", "--out-dir", str(output)],
        cwd=project,
        check=True,
        capture_output=True,
        text=True,
    )

    with zipfile.ZipFile(next(output.glob("*.whl"))) as package:
        names = package.namelist()
    assert not set(local_state) & set(names)
    frontend = [name for name in names if name.startswith("scanner/frontend/")]
    assert len(frontend) == len(set(frontend))
    assert "scanner/frontend/index.html" in frontend
