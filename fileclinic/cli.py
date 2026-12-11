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
    return parser


def run_cli(
    path: str, save_copy_requested: bool = False, show_requested: bool = False, assume_yes: bool = False
) -> int:
    file_path = Path(path)
    if not file_path.is_file():
        print(f"Error: no such file: {file_path}")
        return 2

    result = diagnose(file_path)
    print(result.message)
    print(f"Size: {result.file_size} bytes")
    print(f"SHA-256: {result.sha256}")

    if show_requested:
        show_in_folder(file_path)

    if result.verdict is not Verdict.MISMATCH or result.safe_action is None:
        return 0

    if not save_copy_requested:
        print(f"Safe next step available: {result.safe_action}. Re-run with --save-copy to proceed.")
        return 0

    destination = propose_destination(file_path, result.actual_format.extension)
    print(f"Proposed destination: {destination}")
    if not assume_yes:
        answer = input("Save the copy to this destination? [y/N] ").strip().lower()
        if answer not in {"y", "yes"}:
            print("Aborted. Original untouched.")
            return 1

    outcome = save_copy(file_path, destination)
    print(f"Verified copy saved (SHA-256 match: {outcome.sha256}).")
    print(f"New file: {outcome.destination}")
    print("Original untouched.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cli:
        if not args.file:
            print("Error: --cli requires a file path.")
            return 2
        return run_cli(args.file, args.save_copy, args.show, args.yes)
    if args.file:
        launch_gui(args.file)
        return 0
    launch_gui()
    return 0


def launch_gui(initial_file: str | None = None) -> None:
    from .app import run_app

    run_app(initial_file)


if __name__ == "__main__":
    sys.exit(main())
