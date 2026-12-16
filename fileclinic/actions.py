"""Safe, reversible side actions. None of these modify the original file."""

from __future__ import annotations

import platform
import subprocess
from pathlib import Path, PurePosixPath


def build_show_command(path: str | Path, system: str | None = None) -> list[str]:
    """Build the OS command that reveals ``path`` in the file manager.

    The path is resolved in the host filesystem namespace only when the
    command targets this host — a command built for another OS keeps the
    path verbatim, because there is nothing to resolve it against.
    """
    system = system or platform.system()
    raw = str(path)
    if system == platform.system():
        raw = str(Path(raw).resolve())
    if system == "Windows":
        return ["explorer", "/select,", raw]
    if system == "Darwin":
        return ["open", "-R", raw]
    return ["xdg-open", str(PurePosixPath(raw).parent)]


def show_in_folder(path: str | Path) -> None:
    """Open the containing folder with the file selected. Read-only action."""
    subprocess.Popen(build_show_command(path), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
