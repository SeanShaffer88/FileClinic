"""Command-line interface for FileClinic.

Usage:
    python -m fileclinic --cli photo.jpg
    python -m fileclinic --cli photo.jpg --save-copy
    python -m fileclinic --cli photo.jpg --show

Without ``--cli`` (or with no arguments) the graphical window is launched.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .actions import show_in_folder
from .diagnosis import Verdict, diagnose
from .safe_copy import propose_destination, save_copy


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fileclinic",
        description="Explain why a file will not open and offer a safe next step. The original is never modified.",
    )
    parser.add_argument("file", nargs="?", help="Path to the file to diagnose.")
    parser.add_argument("--cli", action="store_true", help="Run in text mode instead of opening the window.")
    parser.add_argument(
        "--save-copy", action="store_true", help="Offer to save a copy with the true extension (CLI mode)."
    )
    parser.add_argument("--show", action="store_true", help="Reveal the file in the OS file manager (CLI mode).")
    parser.add_argument("--yes", action="store_true", help="Skip the confirmation prompt in CLI mode.")
    parser.add_argument("--version", action="version", version=f"fileclinic {__version__}")
    return parser


def run_cli(
    path: str, save_copy_requested: bool = False, show_requested: bool = False, assume_yes: bool = False
) -> int:
    file_path = Path(path)
    if file_path.is_dir():
        print(f"Error: {file_path} is a folder, not a file.")
        return 2
    if not file_path.is_file():
        print(f"Error: no such file: {file_path}")
        return 2

    try:
        result = diagnose(file_path)
    except OSError as exc:
        print(f"Error: could not read file: {exc}")
        return 2
    print(result.message)
    print(f"Size: {result.file_size} bytes")
    print(f"SHA-256: {result.sha256}")

    show_failed = False
    if show_requested:
        try:
            show_in_folder(file_path)
        except OSError as exc:
            print(f"Error: could not show in folder: {exc}")
            show_failed = True

    if result.verdict is not Verdict.MISMATCH or result.safe_action is None:
        return 1 if show_failed else 0

    if not save_copy_requested:
        print(f"Safe next step available: {result.safe_action}. Re-run with --save-copy to proceed.")
        return 1 if show_failed else 0

    destination = propose_destination(file_path, result.actual_format.extension)
    print(f"Proposed destination: {destination}")
    if not assume_yes:
        try:
            answer = input("Save the copy to this destination? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("Aborted. Original untouched.")
            return 1
        if answer not in {"y", "yes"}:
            print("Aborted. Original untouched.")
            return 1

    try:
        outcome = save_copy(file_path, destination)
    except (ValueError, OSError) as exc:
        print(f"Error: copy not completed: {exc}")
        return 1
    print(f"Verified copy saved (SHA-256 match: {outcome.sha256}).")
    print(f"New file: {outcome.destination}")
    print("Original untouched.")
    return 1 if show_failed else 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cli:
        if not args.file:
            print("Error: --cli requires a file path.")
            return 2
        return run_cli(args.file, args.save_copy, args.show, args.yes)
    try:
        if args.file:
            launch_gui(args.file)
        else:
            launch_gui()
    except ImportError as exc:
        print(f"Error: graphical interface unavailable: {exc}")
        return 2
    except Exception as exc:  # e.g. tkinter.TclError when no display is available
        print(f"Error: could not open graphical interface: {exc}")
        return 2
    return 0


def launch_gui(initial_file: str | None = None) -> None:
    from .app import run_app

    run_app(initial_file)


if __name__ == "__main__":
    sys.exit(main())
