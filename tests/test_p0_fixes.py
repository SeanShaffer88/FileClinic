"""Regression tests for the P0 hardening pass.

Covers the three P0 findings from the audit:
1. ``save_copy`` must not leave a partial destination behind on any failure.
2. CLI/GUI must report unreadable files, closed stdin, and GUI launch
   failures as friendly errors instead of tracebacks.
3. ZIP brand refinement must see beyond the first 128 bytes (head window
   plus central-directory tail) so real DOCX/XLSX files are not
   misdiagnosed as plain ZIPs.
"""

import io
import sys
import tempfile
import types
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from fileclinic import cli
from fileclinic.safe_copy import save_copy, sha256_of
from fileclinic.signatures import detect_format

WEBP_BYTES = b"RIFF" + (512).to_bytes(4, "little") + b"WEBPVP8 " + b"\x00" * 64

# fileclinic.app imports tkinter at module level. In headless environments
# without tkinter, install a minimal stub first so the GUI error-handling
# code paths can still be unit-tested (no Tk root is ever created).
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


class PartialCopyCleanupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def test_mid_copy_failure_removes_partial_destination(self):
        source = self.write("photo.jpg", WEBP_BYTES * 4)
        original = source.read_bytes()
        destination = self.dir / "photo.webp"

        def failing_copy(src, dst, length):
            dst.write(src.read(16))
            raise OSError("disk full")

        with mock.patch("fileclinic.safe_copy.shutil.copyfileobj", side_effect=failing_copy):
            with self.assertRaises(OSError):
                save_copy(source, destination)

        self.assertFalse(destination.exists())
        self.assertEqual(source.read_bytes(), original)

    def test_source_vanishing_mid_copy_removes_partial_destination(self):
        # Simulates the file disappearing between the pre-hash and the copy:
        # the destination handle is already open and must be closed and
        # unlinked (Windows cannot unlink an open file).
        source = self.write("photo.jpg", WEBP_BYTES)
        destination = self.dir / "photo.webp"
        real_sha = sha256_of

        def hash_then_delete(path):
            digest = real_sha(path)
            Path(path).unlink()
            return digest

        with mock.patch("fileclinic.safe_copy.sha256_of", side_effect=hash_then_delete):
            with self.assertRaises(FileNotFoundError):
                save_copy(source, destination)

        self.assertFalse(destination.exists())

    def test_verification_failure_removes_destination(self):
        source = self.write("photo.jpg", WEBP_BYTES)
        destination = self.dir / "photo.webp"
        real_sha = sha256_of
        calls = []

        def fake_sha(path):
            calls.append(Path(path))
            if len(calls) == 1:
                return real_sha(path)
            return "0" * 64

        with mock.patch("fileclinic.safe_copy.sha256_of", side_effect=fake_sha):
            with self.assertRaises(IOError):
                save_copy(source, destination)

        self.assertFalse(destination.exists())


class CliResilienceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        # WebP content under a .jpg name -> MISMATCH with a safe action.
        self.mismatch = self.dir / "photo.jpg"
        self.mismatch.write_bytes(WEBP_BYTES)
        self.match = self.dir / "real.webp"
        self.match.write_bytes(WEBP_BYTES)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *args, **kwargs):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.run_cli(*args, **kwargs)
        return code, buf.getvalue()

    def _main(self, argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.main(argv)
        return code, buf.getvalue()

    def test_unreadable_file_returns_2_without_traceback(self):
        with mock.patch(
            "fileclinic.cli.diagnose",
            side_effect=PermissionError(13, "Permission denied"),
        ):
            code, out = self._run(str(self.mismatch))
        self.assertEqual(code, 2)
        self.assertIn("could not read file", out)

    def test_closed_stdin_aborts_without_traceback(self):
        with mock.patch("builtins.input", side_effect=EOFError):
            code, out = self._run(str(self.mismatch), save_copy_requested=True)
        self.assertEqual(code, 1)
        self.assertIn("Aborted. Original untouched.", out)
        self.assertFalse((self.dir / "photo.webp").exists())

    def test_ctrl_c_at_prompt_aborts_without_traceback(self):
        with mock.patch("builtins.input", side_effect=KeyboardInterrupt):
            code, out = self._run(str(self.mismatch), save_copy_requested=True)
        self.assertEqual(code, 1)
        self.assertIn("Aborted. Original untouched.", out)
        self.assertFalse((self.dir / "photo.webp").exists())

    def test_save_copy_failure_reported_not_raised(self):
        with mock.patch("fileclinic.cli.save_copy", side_effect=OSError("disk full")):
            code, out = self._run(str(self.mismatch), save_copy_requested=True, assume_yes=True)
        self.assertEqual(code, 1)
        self.assertIn("copy not completed", out)

    def test_show_failure_returns_nonzero(self):
        with mock.patch("fileclinic.cli.show_in_folder", side_effect=OSError("no xdg-open")):
            code, out = self._run(str(self.match), show_requested=True)
        self.assertEqual(code, 1)
        self.assertIn("could not show in folder", out)

    def test_gui_launch_import_error_returns_2(self):
        with mock.patch(
            "fileclinic.cli.launch_gui",
            side_effect=ImportError("No module named 'tkinter'"),
        ):
            code, out = self._main([])
        self.assertEqual(code, 2)
        self.assertIn("graphical interface unavailable", out)

    def test_gui_launch_crash_returns_2(self):
        with mock.patch(
            "fileclinic.cli.launch_gui",
            side_effect=RuntimeError("TclError: no display name"),
        ):
            code, out = self._main([])
        self.assertEqual(code, 2)
        self.assertIn("could not open graphical interface", out)

    def test_save_copy_end_to_end_still_works(self):
        code, out = self._run(str(self.mismatch), save_copy_requested=True, assume_yes=True)
        self.assertEqual(code, 0)
        destination = self.dir / "photo.webp"
        self.assertTrue(destination.exists())
        self.assertIn("Verified copy saved", out)
        self.assertEqual(destination.read_bytes(), self.mismatch.read_bytes())


class ZipRefinementTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_docx_marker_beyond_old_128_byte_window(self):
        path = self.dir / "report.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("payload/" + "a" * 200 + ".bin", b"x" * 50)
            archive.writestr("word/document.xml", "<w:document/>")
        raw = path.read_bytes()
        self.assertGreater(raw.find(b"word/"), 128)
        self.assertEqual(detect_format(path).format_name, "DOCX")

    def test_docx_marker_only_in_central_directory(self):
        # First entry is 100 KB stored, so "word/" sits beyond the 64 KB head
        # window; only the central-directory tail scan can find it.
        path = self.dir / "big.docx"
        with zipfile.ZipFile(path, "w") as archive:
            info = zipfile.ZipInfo("blob.bin")
            info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, b"y" * (100 * 1024))
            archive.writestr("word/document.xml", "<w:document/>")
        raw = path.read_bytes()
        self.assertGreater(raw.find(b"word/"), 64 * 1024)
        self.assertEqual(detect_format(path).format_name, "DOCX")

    def test_xlsx_marker_detected_in_wide_window(self):
        path = self.dir / "book.xlsx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("xl/workbook.xml", "<workbook/>")
        self.assertEqual(detect_format(path).format_name, "XLSX")

    def test_plain_zip_not_overrefined(self):
        path = self.dir / "archive.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("docs/readme.txt", "hello")
        self.assertEqual(detect_format(path).format_name, "ZIP")


@unittest.skipUnless(_APP_IMPORTABLE, "fileclinic.app not importable")
class GuiLoadFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "photo.jpg"
        self.path.write_bytes(WEBP_BYTES)

    def tearDown(self):
        self.tmp.cleanup()

    def _bare_app(self):
        app_obj = app_module.FileClinicApp.__new__(app_module.FileClinicApp)
        app_obj.current_file = None
        app_obj.current_diagnosis = None
        app_obj._load_seq = 0
        app_obj._copy_running = False
        app_obj.diagnosis_text = mock.MagicMock()
        # Headless stand-in for the Tk root: dispatch runs the callback inline.
        app_obj.root = types.SimpleNamespace(after=lambda _ms, callback: callback())
        return app_obj

    def test_unreadable_file_shows_dialog_instead_of_crashing(self):
        app_obj = self._bare_app()
        with (
            mock.patch.object(app_module, "diagnose", side_effect=PermissionError(13, "denied")),
            mock.patch.object(app_module, "messagebox") as messagebox_mock,
        ):
            worker = app_obj.load_file(self.path)
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive())
        messagebox_mock.showerror.assert_called_once()
        self.assertIsNone(app_obj.current_file)
        self.assertIsNone(app_obj.current_diagnosis)

    def test_show_in_folder_failure_shows_dialog_instead_of_crashing(self):
        app_obj = app_module.FileClinicApp.__new__(app_module.FileClinicApp)
        app_obj.current_file = self.path
        with (
            mock.patch.object(app_module, "show_in_folder", side_effect=OSError("no xdg-open")),
            mock.patch.object(app_module, "messagebox") as messagebox_mock,
        ):
            app_obj.run_show_in_folder()
        messagebox_mock.showerror.assert_called_once()


if __name__ == "__main__":
    unittest.main()
