"""Safe, reversible side actions. None of these modify the original file."""

from __future__ import annotations

import platform
import subprocess
from pathlib import Path


def build_show_command(path: str | Path, system: str | None = None) -> list[str]:
    """Build the OS command that reveals ``path`` in the file manager."""
    system = system or platform.system()
    path = str(Path(path).resolve())
    if system == "Windows":
        return ["explorer", "/select,", path]
    if system == "Darwin":
        return ["open", "-R", path]
    return ["xdg-open", str(Path(path).parent)]


def show_in_folder(path: str | Path) -> None:
    """Open the containing folder with the file selected. Read-only action."""
    subprocess.Popen(build_show_command(path), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
