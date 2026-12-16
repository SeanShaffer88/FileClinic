"""Regression tests for bugs found during development.

Covers: CLI exit codes and prompts, signature precedence (WebP vs RIFF
family, QuickTime vs MP4), the verified-copy guarantees end to end, and
the GUI worker error paths (a deferred callback must receive the real
exception, not crash with NameError).
"""

import hashlib
import io
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from fileclinic.cli import run_cli
from fileclinic.signatures import detect_format

# fileclinic.app imports tkinter at module level; stub it when headless
# (same pattern as test_p0_fixes.py) so worker error paths stay testable.
try:
    import tkinter  # noqa: F401
except ImportError:
    _tk = types.ModuleType("tkinter")
    for _sub in ("filedialog", "messagebox", "ttk"):
        _mod = types.ModuleType(f"tkinter.{_sub}")
        setattr(_tk, _sub, _mod)
        sys.modules[f"tkinter.{_sub}"] = _mod
    _tk.Tk = type("Tk", (), {})
    sys.modules["tkinter"] = _tk

try:
    from fileclinic import app as app_module

    _APP_IMPORTABLE = True
except Exception:  # pragma: no cover - defensive skip
    app_module = None
    _APP_IMPORTABLE = False

WEBP = b"RIFF" + (64).to_bytes(4, "little") + b"WEBPVP8 " + b"\x00" * 48
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 48
UNKNOWN = b"\x12\x34\x56\x78" + b"no known signature here" + b"\x00" * 16


class SignaturePrecedenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def test_webp_not_swallowed_by_riff_family(self):
        path = self.write("photo.jpg", WEBP)
        self.assertEqual(detect_format(path).format_name, "WebP")

    def test_wav_not_detected_as_webp(self):
        path = self.write("a.wav", b"RIFF" + b"\x00" * 4 + b"WAVEfmt " + b"\x00" * 16)
        self.assertEqual(detect_format(path).format_name, "WAV")

    def test_quicktime_not_detected_as_mp4(self):
        path = self.write("a.mov", b"\x00\x00\x00\x14ftypqt  " + b"\x00" * 16)
        self.assertEqual(detect_format(path).format_name, "QuickTime")

    def test_mp3_frame_sync_not_detected_as_jpeg(self):
        path = self.write("a.mp3", b"\xff\xfb\x90\x44" + b"\x00" * 32)
        self.assertEqual(detect_format(path).format_name, "MP3")


class CliRegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def run_cli_capture(self, *args, **kwargs):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = run_cli(*args, **kwargs)
        return code, buffer.getvalue()

    def test_missing_file_returns_2(self):
        code, out = self.run_cli_capture(str(self.dir / "nope.jpg"))
        self.assertEqual(code, 2)
        self.assertIn("no such file", out)

    def test_diagnose_only_offers_action_without_copying(self):
        source = self.write("photo.jpg", WEBP)
        code, out = self.run_cli_capture(str(source))
        self.assertEqual(code, 0)
        self.assertIn("contents are WebP", out)
        self.assertIn("Save a WebP copy", out)
        self.assertIn("SHA-256: " + hashlib.sha256(WEBP).hexdigest(), out)
        self.assertFalse((self.dir / "photo.webp").exists())

    def test_save_copy_declined_creates_nothing(self):
        source = self.write("photo.jpg", WEBP)
        with mock.patch("builtins.input", return_value="n"):
            code, out = self.run_cli_capture(str(source), save_copy_requested=True)
        self.assertEqual(code, 1)
        self.assertIn("Aborted", out)
        self.assertFalse((self.dir / "photo.webp").exists())
        self.assertEqual(source.read_bytes(), WEBP)

    def test_save_copy_creates_verified_copy(self):
        source = self.write("photo.jpg", WEBP)
        code, out = self.run_cli_capture(str(source), save_copy_requested=True, assume_yes=True)
        self.assertEqual(code, 0)
        copy = self.dir / "photo.webp"
        self.assertTrue(copy.exists())
        self.assertEqual(copy.read_bytes(), WEBP)
        self.assertEqual(source.read_bytes(), WEBP)
        self.assertIn("Verified copy saved", out)

    def test_unknown_content_says_not_enough_evidence(self):
        source = self.write("mystery.bin", UNKNOWN)
        code, out = self.run_cli_capture(str(source), save_copy_requested=True, assume_yes=True)
        self.assertEqual(code, 0)
        self.assertIn("Not enough evidence. Cannot diagnose.", out)
        self.assertNotIn("Verified copy saved", out)

    def test_matching_file_has_no_action(self):
        source = self.write("real.jpg", JPEG)
        code, out = self.run_cli_capture(str(source), save_copy_requested=True, assume_yes=True)
        self.assertEqual(code, 0)
        self.assertIn("No mismatch detected", out)
        self.assertNotIn("Verified copy saved", out)


@unittest.skipUnless(_APP_IMPORTABLE, "fileclinic.app not importable in this environment")
class GuiWorkerErrorPathTests(unittest.TestCase):
    """Exceptions in the worker threads must reach the error dialog.

    Regression: the except blocks referenced an unbound ``exc`` inside a
    lambda dispatched to the Tk thread, so any OSError raised by
    diagnose()/save_copy() crashed with NameError instead of showing
    "Could not read file" / "Copy not completed".
    """

    def _bare_app(self):
        app_obj = app_module.FileClinicApp.__new__(app_module.FileClinicApp)
        app_obj._load_seq = 1
        app_obj._copy_running = True
        app_obj.current_file = None
        app_obj.current_diagnosis = None
        app_obj.root = types.SimpleNamespace(after=lambda _ms, callback: callback())
        app_obj.diagnosis_text = mock.MagicMock()
        app_obj.destination_var = mock.MagicMock()
        app_obj.action_button = mock.MagicMock()
        app_obj.show_button = mock.MagicMock()
        return app_obj

    def test_diagnose_oserror_reaches_the_error_dialog(self):
        app_obj = self._bare_app()
        with (
            mock.patch.object(app_module, "diagnose", side_effect=OSError("unreadable")),
            mock.patch.object(app_module, "messagebox") as messagebox_mock,
        ):
            app_obj._diagnose_worker(Path("photo.jpg"), seq=1)
        messagebox_mock.showerror.assert_called_once()
        self.assertIn("Could not read file: unreadable", messagebox_mock.showerror.call_args[0][1])

    def test_copy_oserror_reaches_the_error_dialog(self):
        app_obj = self._bare_app()
        with (
            mock.patch.object(app_module, "save_copy", side_effect=OSError("disk full")),
            mock.patch.object(app_module, "messagebox") as messagebox_mock,
        ):
            app_obj._copy_worker(Path("photo.jpg"), Path("photo.webp"), mock.MagicMock())
        messagebox_mock.showerror.assert_called_once()
        self.assertIn("Copy not completed: disk full", messagebox_mock.showerror.call_args[0][1])
        self.assertFalse(app_obj._copy_running)
        app_obj.action_button.configure.assert_any_call(state="normal")


if __name__ == "__main__":
    unittest.main()
