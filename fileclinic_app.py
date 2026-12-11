"""PyInstaller entry point for the FileClinic.exe build."""

import sys

from fileclinic.cli import main

if __name__ == "__main__":
    sys.exit(main())
