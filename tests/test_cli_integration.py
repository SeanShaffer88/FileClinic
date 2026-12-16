"""End-to-end CLI tests through a real subprocess.

These exercise the actual ``python -m fileclinic`` entry point — argument
parsing, exit codes, prompt handling on closed stdin, and the verified
copy flow — which the in-process tests otherwise mock.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fileclinic.safe_copy import save_copy

REPO_ROOT = Path(__file__).resolve().parent.parent
WEBP_BYTES = b"RIFF" + (512).to_bytes(4, "little") + b"WEBPVP8 " + b"\x00" * 64
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def run_module(*args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(
        [sys.executable, "-m", "fileclinic", *args],
        cwd=REPO_ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        env=env,
        timeout=60,
    )


class CliSubprocessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_version_flag(self):
        result = run_module("--version")
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"fileclinic", result.stdout)

    def test_cli_without_file_exits_2(self):
        result = run_module("--cli")
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"--cli requires a file path", result.stdout)

    def test_missing_file_exits_2(self):
        result = run_module("--cli", str(self.dir / "nope.jpg"))
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"no such file", result.stdout)

    def test_folder_exits_2_with_friendly_message(self):
        result = run_module("--cli", str(self.dir))
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"is a folder, not a file", result.stdout)

    def test_closed_stdin_aborts_cleanly(self):
        # stdin is DEVNULL and --yes is absent: the y/N prompt must abort
        # with a friendly message, never an EOFError traceback.
        source = self.dir / "photo.jpg"
        source.write_bytes(WEBP_BYTES)
        result = run_module("--cli", "--save-copy", str(source))
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"Aborted. Original untouched.", result.stdout)
        self.assertNotIn(b"Traceback", result.stderr)
        self.assertFalse((self.dir / "photo.webp").exists())
        self.assertEqual(source.read_bytes(), WEBP_BYTES)

    def test_save_copy_end_to_end(self):
        source = self.dir / "photo.jpg"
        source.write_bytes(WEBP_BYTES)
        result = run_module("--cli", "--save-copy", "--yes", str(source))
        self.assertEqual(result.returncode, 0, result.stdout)
        destination = self.dir / "photo.webp"
        self.assertEqual(destination.read_bytes(), WEBP_BYTES)
        self.assertEqual(source.read_bytes(), WEBP_BYTES)
        self.assertIn(b"Verified copy saved", result.stdout)

    def test_unknown_extension_reports_not_enough_evidence(self):
        source = self.dir / "image.xyz"
        source.write_bytes(PNG_BYTES)
        result = run_module("--cli", str(source))
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"Not enough evidence", result.stdout)
        self.assertNotIn(b"No mismatch detected", result.stdout)


class ReadOnlyDestinationTests(unittest.TestCase):
    def test_readonly_destination_fails_without_partial_file(self):
        if os.name == "nt":
            self.skipTest("POSIX permission bits are not enforced on Windows")
        if os.geteuid() == 0:
            self.skipTest("root bypasses directory permissions")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "photo.jpg"
            source.write_bytes(WEBP_BYTES)
            locked = root / "locked"
            locked.mkdir()
            os.chmod(locked, 0o555)
            try:
                with self.assertRaises(OSError):
                    save_copy(source, locked / "photo.webp")
                self.assertFalse((locked / "photo.webp").exists())
                self.assertEqual(source.read_bytes(), WEBP_BYTES)
            finally:
                os.chmod(locked, 0o755)


if __name__ == "__main__":
    unittest.main()
