"""Copy the static audio viewer into `_results/audio/` next to the data it reads."""

from __future__ import annotations

from pathlib import Path

from scanner.evaluation.folder_eval.paths import Layout
from scanner.evaluation.folder_eval.viewer_install import install_viewer as _install

from .paths import AudioLayout

VIEWER_SOURCE = Path(__file__).with_name("viewer")


class _ResultsLayout(Layout):
    """The folder installer's layout pointed at the audio results folder."""

    def __init__(self, layout: AudioLayout) -> None:
        super().__init__(layout.data_root)
        self.results = layout.results


def install_viewer(layout: AudioLayout) -> list[str]:
    return _install(_ResultsLayout(layout), VIEWER_SOURCE)
