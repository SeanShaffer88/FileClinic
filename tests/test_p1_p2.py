"""Regression tests for the P1 correctness fixes and P2 coverage work.

P1:
- 4: bare BM/MZ text no longer detected as BMP/PE executables.
- 5: ZIP brand refinement matches real entry names, not raw substrings.
- 6: known content + unrecognized extension reports "not enough evidence".
- 7: save_copy derives the destination extension from the content.
- 8: multi-file drops are parsed instead of mangled into one path.

P2:
- New formats: SVG, HEIC/HEIF/AVIF, MKV/WebM, TAR, BZ2, XZ, RTF,
  WebAssembly, ISO-9660, legacy OLE Word/Excel/PowerPoint, ODS/ODP.
- M4A wording: .m4a maps to M4A and is compatible with MP4 brands.
- GUI diagnosis/copy run off the main thread.
"""

import io
import tempfile
import threading
import types
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from fileclinic import cli
from fileclinic.diagnosis import Verdict, diagnose, expected_format_for
from fileclinic.safe_copy import save_copy
from fileclinic.signatures import detect_format

WEBP_BYTES = b"RIFF" + (512).to_bytes(4, "little") + b"WEBPVP8 " + b"\x00" * 64
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32

try:
    import tkinter  # noqa: F401
except ImportError:
    import sys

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


def _ftyp(brand: bytes, compat: bytes = b"") -> bytes:
    """Minimal ISO BMFF ftyp box with the given major brand."""
    body = b"ftyp" + brand.ljust(4, b" ")[:4] + b"\x00\x00\x00\x00" + compat
    return (len(body) + 4).to_bytes(4, "big") + body


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path


class SignatureFalsePositiveTests(TempDirTestCase):
    """P1-4: bare BM/MZ text must not be diagnosed as BMP/PE."""

    def test_bmp_requires_dib_header_size(self):
        data = bytearray(58)
        data[0:2] = b"BM"
        data[2:6] = (58).to_bytes(4, "little")
        data[10:14] = (54).to_bytes(4, "little")
        data[14:18] = (40).to_bytes(4, "little")
        path = self.write("real.bmp", bytes(data))
        self.assertEqual(detect_format(path).format_name, "BMP")

    def test_bm_text_is_not_bmp(self):
        path = self.write("bm.txt", b"BMW cars are fast and fun to drive" * 4)
        self.assertIsNone(detect_format(path))

    def test_mz_text_is_not_executable(self):
        path = self.write("mz.txt", b"MZ this file starts with the letters MZ" * 4)
        self.assertIsNone(detect_format(path))

    def test_truncated_mz_without_pe_header_is_none(self):
        path = self.write("stub.exe", b"MZ" + b"\x90" * 30)
        self.assertIsNone(detect_format(path))


class ZipRefinementTests(TempDirTestCase):
    """P1-5: brand markers must match real entry names, not substrings."""

    def test_zip_with_myword_entry_stays_zip(self):
        path = self.dir / "archive.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("myword/notes.txt", "hello")
            archive.writestr("readme.txt", "world")
        self.assertEqual(detect_format(path).format_name, "ZIP")

    def test_zip_with_word_substring_in_content_stays_zip(self):
        path = self.dir / "specs.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("notes.txt", "see word/ and xl/ and mimetype for details")
        self.assertEqual(detect_format(path).format_name, "ZIP")

    def test_ods_detected_from_mimetype_content(self):
        path = self.dir / "sheet.ods"
        with zipfile.ZipFile(path, "w") as archive:
            info = zipfile.ZipInfo("mimetype")
            info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, "application/vnd.oasis.opendocument.spreadsheet")
            archive.writestr("content.xml", "<office:document/>")
        self.assertEqual(detect_format(path).format_name, "OpenDocument spreadsheet")

    def test_odp_detected_from_mimetype_content(self):
        path = self.dir / "deck.odp"
        with zipfile.ZipFile(path, "w") as archive:
            info = zipfile.ZipInfo("mimetype")
            info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, "application/vnd.oasis.opendocument.presentation")
            archive.writestr("content.xml", "<office:document/>")
        self.assertEqual(detect_format(path).format_name, "OpenDocument presentation")

    def test_odt_detected_from_mimetype_content(self):
        path = self.dir / "letter.odt"
        with zipfile.ZipFile(path, "w") as archive:
            info = zipfile.ZipInfo("mimetype")
            info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, "application/vnd.oasis.opendocument.text")
            archive.writestr("content.xml", "<office:document/>")
        self.assertEqual(detect_format(path).format_name, "ODF document")


class UnknownExtensionTests(TempDirTestCase):
    """P1-6: known content + unrecognized extension is not a match."""

    def test_unknown_extension_with_png_content_is_not_enough_evidence(self):
        path = self.write("image.xyz", PNG_BYTES)
        result = diagnose(path)
        self.assertEqual(result.verdict, Verdict.NOT_ENOUGH_EVIDENCE)
        self.assertIn("the extension .xyz is not recognized", result.message)
        self.assertIsNone(result.safe_action)

    def test_no_extension_with_png_content_is_not_enough_evidence(self):
        path = self.write("mystery", PNG_BYTES)
        result = diagnose(path)
        self.assertEqual(result.verdict, Verdict.NOT_ENOUGH_EVIDENCE)
        self.assertIn("the file has no extension", result.message)
        self.assertIsNone(result.safe_action)

    def test_known_extension_with_unknown_content_still_not_enough_evidence(self):
        path = self.write("photo.jpg", b"\x99" * 40)
        result = diagnose(path)
        self.assertEqual(result.verdict, Verdict.NOT_ENOUGH_EVIDENCE)


class SaveCopyExtensionTests(TempDirTestCase):
    """P1-7: save_copy derives the extension from the content, not .webp."""

    def test_default_extension_comes_from_detected_content(self):
        source = self.write("song.bin", b"fLaC" + b"\x00" * 64)
        result = save_copy(source)
        self.assertEqual(result.destination, self.dir / "song.flac")

    def test_correctly_named_source_gets_suffix_not_overwritten(self):
        # Content already matches the name: the copy must never collide
        # with (or replace) the source.
        source = self.write("song.flac", b"fLaC" + b"\x00" * 64)
        original = source.read_bytes()
        result = save_copy(source)
        self.assertNotEqual(result.destination, source)
        self.assertEqual(result.destination, self.dir / "song (1).flac")
        self.assertEqual(source.read_bytes(), original)

    def test_default_extension_for_mismatched_content_uses_actual_format(self):
        source = self.write("photo.jpg", WEBP_BYTES)
        result = save_copy(source)
        self.assertEqual(result.destination, self.dir / "photo.webp")

    def test_undetectable_content_without_extension_raises(self):
        source = self.write("mystery.bin", b"\x01\x02\x03\x04 not a known signature")
        with self.assertRaises(ValueError):
            save_copy(source)

    def test_explicit_extension_still_wins(self):
        source = self.write("song.flac", b"fLaC" + b"\x00" * 64)
        result = save_copy(source, new_extension=".wav")
        self.assertEqual(result.destination, self.dir / "song.wav")


class M4ACompatibilityTests(TempDirTestCase):
    """P2: .m4a wording, and MP4-branded audio is not a false mismatch."""

    def test_m4a_brand_detected_as_m4a(self):
        path = self.write("track.m4a", _ftyp(b"m4a ", b"isom"))
        self.assertEqual(detect_format(path).format_name, "M4A")

    def test_m4a_extension_maps_to_m4a(self):
        self.assertEqual(expected_format_for(".m4a"), "M4A")

    def test_m4a_file_with_m4a_brand_matches(self):
        path = self.write("track.m4a", _ftyp(b"M4A ", b"mp42"))
        self.assertEqual(diagnose(path).verdict, Verdict.MATCH)

    def test_m4a_file_with_mp4_brand_is_still_a_match(self):
        # ffmpeg commonly writes isom-branded .m4a files: same container.
        path = self.write("track.m4a", _ftyp(b"isom", b"m4a "))
        self.assertEqual(diagnose(path).verdict, Verdict.MATCH)

    def test_mp4_file_with_m4a_brand_is_still_a_match(self):
        path = self.write("clip.mp4", _ftyp(b"m4a "))
        self.assertEqual(diagnose(path).verdict, Verdict.MATCH)


class M4BCompatibilityTests(TempDirTestCase):
    """M4B audiobooks share the ISO BMFF container family."""

    def test_m4b_brand_detected(self):
        path = self.write("book.m4b", _ftyp(b"m4b ", b"isom"))
        self.assertEqual(detect_format(path).format_name, "M4B")

    def test_m4b_extension_maps_to_m4b(self):
        self.assertEqual(expected_format_for(".m4b"), "M4B")

    def test_m4b_file_with_m4b_brand_matches(self):
        path = self.write("book.m4b", _ftyp(b"m4b "))
        self.assertEqual(diagnose(path).verdict, Verdict.MATCH)

    def test_m4b_file_with_mp4_brand_matches(self):
        path = self.write("book.m4b", _ftyp(b"isom", b"m4b "))
        self.assertEqual(diagnose(path).verdict, Verdict.MATCH)

    def test_m4a_file_with_m4b_brand_matches(self):
        path = self.write("track.m4a", _ftyp(b"m4b "))
        self.assertEqual(diagnose(path).verdict, Verdict.MATCH)


class NewFormatTests(TempDirTestCase):
    """P2: format coverage additions."""

    def test_svg_with_xml_prolog(self):
        path = self.write("logo.svg", b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg"></svg>')
        self.assertEqual(detect_format(path).format_name, "SVG")

    def test_svg_direct_root(self):
        path = self.write("icon.svg", b'<svg xmlns="http://www.w3.org/2000/svg" width="10"/>')
        self.assertEqual(detect_format(path).format_name, "SVG")

    def test_xml_with_inline_svg_is_not_svg(self):
        path = self.write("page.xml", b'<?xml version="1.0"?>\n<html><body><svg/></body></html>')
        self.assertIsNone(detect_format(path))

    def test_rtf(self):
        path = self.write("memo.rtf", b"{\\rtf1\\ansi Hello}")
        self.assertEqual(detect_format(path).format_name, "RTF")

    def test_heic_major_brand(self):
        path = self.write("photo.heic", _ftyp(b"heic", b"mif1"))
        self.assertEqual(detect_format(path).format_name, "HEIC")

    def test_heic_via_mif1_and_compat_brand(self):
        path = self.write("photo.heic", _ftyp(b"mif1", b"heic"))
        self.assertEqual(detect_format(path).format_name, "HEIC")

    def test_avif_brand(self):
        path = self.write("art.avif", _ftyp(b"avif", b"mif1"))
        self.assertEqual(detect_format(path).format_name, "AVIF")

    def test_avif_via_mif1_compat(self):
        path = self.write("art.avif", _ftyp(b"mif1", b"avif"))
        self.assertEqual(detect_format(path).format_name, "AVIF")

    def test_heif_mif1_only(self):
        path = self.write("photo.heif", _ftyp(b"mif1"))
        self.assertEqual(detect_format(path).format_name, "HEIF")

    def test_heic_content_matches_heic_extension(self):
        path = self.write("photo.heic", _ftyp(b"heic"))
        self.assertEqual(diagnose(path).verdict, Verdict.MATCH)

    def test_webm(self):
        path = self.write("clip.webm", b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01webm" + b"\x00" * 16)
        self.assertEqual(detect_format(path).format_name, "WebM")

    def test_mkv(self):
        path = self.write("clip.mkv", b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01matroska" + b"\x00" * 16)
        self.assertEqual(detect_format(path).format_name, "MKV")

    def test_ebml_without_doctype_is_none(self):
        path = self.write("clip.bin", b"\x1a\x45\xdf\xa3" + b"\x00" * 64)
        self.assertIsNone(detect_format(path))

    def test_tar_posix_magic(self):
        data = bytearray(512)
        data[257:263] = b"ustar\x00"
        path = self.write("bundle.tar", bytes(data))
        self.assertEqual(detect_format(path).format_name, "TAR archive")

    def test_tar_gnu_magic(self):
        data = bytearray(512)
        data[257:263] = b"ustar "
        path = self.write("bundle.tar", bytes(data))
        self.assertEqual(detect_format(path).format_name, "TAR archive")

    def test_bz2(self):
        path = self.write("archive.bz2", b"BZh9" + b"\x00" * 32)
        self.assertEqual(detect_format(path).format_name, "BZ2 archive")

    def test_xz(self):
        path = self.write("archive.xz", b"\xfd7zXZ\x00" + b"\x00" * 32)
        self.assertEqual(detect_format(path).format_name, "XZ archive")

    def test_wasm(self):
        path = self.write("mod.wasm", b"\x00asm\x01\x00\x00\x00" + b"\x00" * 16)
        self.assertEqual(detect_format(path).format_name, "WebAssembly")

    def test_iso9660(self):
        data = bytearray(40 * 1024)
        data[32768] = 1
        data[32769:32774] = b"CD001"
        path = self.write("disc.iso", bytes(data))
        self.assertEqual(detect_format(path).format_name, "ISO-9660 image")

    def test_ole_word(self):
        data = bytearray(1024)
        data[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        marker = "WordDocument".encode("utf-16-le")
        data[512 : 512 + len(marker)] = marker
        path = self.write("legacy.doc", bytes(data))
        self.assertEqual(detect_format(path).format_name, "Word 97-2003 document")

    def test_ole_excel_workbook(self):
        data = bytearray(1024)
        data[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        marker = "Workbook".encode("utf-16-le")
        data[512 : 512 + len(marker)] = marker
        path = self.write("legacy.xls", bytes(data))
        self.assertEqual(detect_format(path).format_name, "Excel 97-2003 workbook")

    def test_ole_powerpoint(self):
        data = bytearray(1024)
        data[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        marker = "PowerPoint Document".encode("utf-16-le")
        data[512 : 512 + len(marker)] = marker
        path = self.write("legacy.ppt", bytes(data))
        self.assertEqual(detect_format(path).format_name, "PowerPoint 97-2003 presentation")

    def test_ole_without_stream_name_is_none(self):
        data = bytearray(1024)
        data[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        path = self.write("legacy.bin", bytes(data))
        self.assertIsNone(detect_format(path))

    def test_legacy_doc_content_matches_doc_extension(self):
        data = bytearray(1024)
        data[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        marker = "WordDocument".encode("utf-16-le")
        data[512 : 512 + len(marker)] = marker
        path = self.write("legacy.doc", bytes(data))
        self.assertEqual(diagnose(path).verdict, Verdict.MATCH)

    def test_legacy_doc_content_in_docx_name_is_mismatch(self):
        data = bytearray(1024)
        data[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        marker = "WordDocument".encode("utf-16-le")
        data[512 : 512 + len(marker)] = marker
        path = self.write("legacy.docx", bytes(data))
        result = diagnose(path)
        self.assertEqual(result.verdict, Verdict.MISMATCH)
        self.assertEqual(result.safe_action, "Save a Word 97-2003 document copy")


class DropParsingTests(unittest.TestCase):
    """P1-8: tkinterdnd2 drop data is a Tcl list, not a single path."""

    def parse(self, data):
        from fileclinic.app import parse_drop_paths

        return parse_drop_paths(data)

    def test_single_path(self):
        self.assertEqual(self.parse("C:\\pics\\photo.jpg"), ["C:\\pics\\photo.jpg"])

    def test_single_braced_path_with_spaces(self):
        self.assertEqual(self.parse("{C:\\my pics\\photo.jpg}"), ["C:\\my pics\\photo.jpg"])

    def test_multiple_paths(self):
        self.assertEqual(
            self.parse("a.png b.png c.png"),
            ["a.png", "b.png", "c.png"],
        )

    def test_multiple_braced_paths_with_spaces(self):
        self.assertEqual(
            self.parse("{C:\\my pics\\a.png} {D:\\other b\\c.png}"),
            ["C:\\my pics\\a.png", "D:\\other b\\c.png"],
        )

    def test_mixed_braced_and_unbraced(self):
        self.assertEqual(
            self.parse("plain.png {with space.png}"),
            ["plain.png", "with space.png"],
        )

    def test_extra_whitespace_is_ignored(self):
        self.assertEqual(self.parse("  a.png \t b.png  "), ["a.png", "b.png"])

    def test_empty_input(self):
        self.assertEqual(self.parse(""), [])
        self.assertEqual(self.parse("   "), [])
        self.assertEqual(self.parse("{}"), [])


@unittest.skipUnless(_APP_IMPORTABLE, "fileclinic.app not importable")
class GuiBehaviorTests(unittest.TestCase):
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
        app_obj.root = types.SimpleNamespace(after=lambda _ms, callback: callback())
        app_obj.diagnosis_text = mock.MagicMock()
        app_obj.destination_var = mock.MagicMock()
        app_obj.action_button = mock.MagicMock()
        app_obj.show_button = mock.MagicMock()
        return app_obj

    def test_multi_file_drop_shows_info_instead_of_mangling_paths(self):
        app_obj = self._bare_app()
        event = types.SimpleNamespace(data="{C:\\my pics\\a.png} {D:\\b.png}")
        with (
            mock.patch.object(app_module, "messagebox") as messagebox_mock,
            mock.patch.object(app_obj, "load_file") as load_mock,
        ):
            app_obj.on_drop(event)
        messagebox_mock.showinfo.assert_called_once()
        load_mock.assert_not_called()

    def test_single_file_drop_loads_the_path(self):
        app_obj = self._bare_app()
        event = types.SimpleNamespace(data="{C:\\my pics\\photo.jpg}")
        with mock.patch.object(app_obj, "load_file") as load_mock:
            app_obj.on_drop(event)
        load_mock.assert_called_once_with("C:\\my pics\\photo.jpg")

    def test_folder_load_shows_friendly_dialog(self):
        app_obj = self._bare_app()
        with mock.patch.object(app_module, "messagebox") as messagebox_mock:
            worker = app_obj.load_file(Path(self.tmp.name))
        self.assertIsNone(worker)
        messagebox_mock.showerror.assert_called_once()
        self.assertIn("folder, not a file", messagebox_mock.showerror.call_args[0][1])

    def test_diagnosis_completes_in_background(self):
        app_obj = self._bare_app()
        worker = app_obj.load_file(self.path)
        self.assertIsInstance(worker, threading.Thread)
        worker.join(timeout=10)
        self.assertFalse(worker.is_alive())
        self.assertIsNotNone(app_obj.current_diagnosis)
        self.assertEqual(app_obj.current_diagnosis.verdict, Verdict.MISMATCH)
        # Diagnosis text was written and the action button offered.
        app_obj.diagnosis_text.insert.assert_called()
        app_obj.action_button.configure.assert_any_call(text="Save a WebP copy", state="normal")

    def test_copy_runs_in_background_and_reports_success(self):
        app_obj = self._bare_app()
        app_obj.current_file = self.path
        app_obj.current_diagnosis = diagnose(self.path)
        with (
            mock.patch.object(app_module, "messagebox") as messagebox_mock,
            mock.patch.object(app_module, "save_copy") as save_mock,
        ):
            messagebox_mock.askyesno.return_value = True
            outcome = mock.Mock(destination=self.path.with_name("photo.webp"))
            save_mock.return_value = outcome
            worker = app_obj.run_safe_action()
            self.assertIsInstance(worker, threading.Thread)
            worker.join(timeout=10)
            self.assertFalse(worker.is_alive())
        save_mock.assert_called_once()
        self.assertFalse(app_obj._copy_running)
        app_obj.diagnosis_text.insert.assert_called()
        inserted_text = app_obj.diagnosis_text.insert.call_args[0][1]
        self.assertIn("Verified copy saved", inserted_text)

    def test_copy_failure_shows_dialog_and_reenables_action(self):
        app_obj = self._bare_app()
        app_obj.current_file = self.path
        app_obj.current_diagnosis = diagnose(self.path)
        with (
            mock.patch.object(app_module, "messagebox") as messagebox_mock,
            mock.patch.object(app_module, "save_copy", side_effect=OSError("disk full")),
        ):
            messagebox_mock.askyesno.return_value = True
            worker = app_obj.run_safe_action()
            worker.join(timeout=10)
            self.assertFalse(worker.is_alive())
        messagebox_mock.showerror.assert_called_once()
        self.assertIn("Copy not completed", messagebox_mock.showerror.call_args[0][1])
        self.assertFalse(app_obj._copy_running)
        app_obj.action_button.configure.assert_any_call(state="normal")


class CliIntegrationTests(TempDirTestCase):
    """End-to-end CLI checks for the P1 verdict and extension changes."""

    def _run(self, *args, **kwargs):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.run_cli(*args, **kwargs)
        return code, buf.getvalue()

    def test_unknown_extension_reports_not_enough_evidence(self):
        path = self.write("image.xyz", PNG_BYTES)
        code, out = self._run(str(path))
        self.assertEqual(code, 0)
        self.assertIn("Not enough evidence", out)
        self.assertIn("not recognized", out)
        self.assertNotIn("No mismatch detected", out)

    def test_m4a_end_to_end_is_a_match(self):
        path = self.write("track.m4a", _ftyp(b"isom", b"m4a "))
        code, out = self._run(str(path))
        self.assertEqual(code, 0)
        self.assertIn("No mismatch detected", out)


if __name__ == "__main__":
    unittest.main()
