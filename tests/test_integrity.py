"""Tests for structural integrity checks (damage detection).

A matching extension can hide a broken file: these tests prove that
diagnose() reports warnings for structurally damaged files while leaving
verdicts and well-formed files untouched.
"""

import struct
import tarfile
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

from fileclinic.diagnosis import Verdict, diagnose

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _png_bytes(with_iend: bool = True) -> bytes:
    ihdr_data = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)  # 1x1 RGB
    ihdr = struct.pack(">I", 13) + b"IHDR" + ihdr_data + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data))
    body = PNG_MAGIC + ihdr
    if with_iend:
        body += struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND"))
    return body


def _ftyp(brand: bytes, box_size: int | None = None) -> bytes:
    body = b"ftyp" + brand.ljust(4, b" ")[:4] + b"\x00\x00\x00\x00"
    size = (len(body) + 4) if box_size is None else box_size
    return size.to_bytes(4, "big") + body


class IntegrityTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def diagnose_bytes(self, name, data):
        return diagnose(self.write(name, data))


class PngIntegrityTests(IntegrityTestCase):
    def test_complete_png_has_no_warning(self):
        result = self.diagnose_bytes("photo.png", _png_bytes())
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)

    def test_truncated_png_warns(self):
        result = self.diagnose_bytes("photo.png", _png_bytes(with_iend=False))
        self.assertEqual(result.verdict, Verdict.MATCH)  # verdict unchanged
        self.assertIn("Warning:", result.message)
        self.assertIn("IEND", result.message)

    def test_truncated_png_mismatch_keeps_both_findings(self):
        result = self.diagnose_bytes("photo.jpg", _png_bytes(with_iend=False))
        self.assertEqual(result.verdict, Verdict.MISMATCH)
        self.assertIn("contents are PNG", result.message)
        self.assertIn("Warning:", result.message)


class JpegIntegrityTests(IntegrityTestCase):
    def test_jpeg_with_eoi_has_no_warning(self):
        result = self.diagnose_bytes("photo.jpg", b"\xff\xd8\xff\xe0" + b"\x00" * 16 + b"\xff\xd9")
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)

    def test_jpeg_without_eoi_warns(self):
        result = self.diagnose_bytes("photo.jpg", b"\xff\xd8\xff\xe0" + b"\x00" * 64)
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertIn("Warning:", result.message)
        self.assertIn("FFD9", result.message)

    def test_embedded_thumbnail_eoi_does_not_mask_truncation(self):
        # EOI deep inside the file (thumbnail) but nothing near the end.
        data = b"\xff\xd8\xff\xe0" + b"\x00" * 32 + b"\xff\xd9" + b"\x00" * 4096
        result = self.diagnose_bytes("photo.jpg", data)
        self.assertIn("Warning:", result.message)


class GifIntegrityTests(IntegrityTestCase):
    def test_gif_with_trailer_has_no_warning(self):
        result = self.diagnose_bytes("anim.gif", b"GIF89a" + b"\x00" * 16 + b";")
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)

    def test_gif_without_trailer_warns(self):
        result = self.diagnose_bytes("anim.gif", b"GIF89a" + b"\x00" * 16)
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertIn("Warning:", result.message)
        self.assertIn("trailer", result.message)


class PdfIntegrityTests(IntegrityTestCase):
    def test_pdf_with_eof_has_no_warning(self):
        result = self.diagnose_bytes("doc.pdf", b"%PDF-1.4\n1 0 obj\nendobj\ntrailer\n%%EOF\n")
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)

    def test_pdf_without_eof_warns(self):
        result = self.diagnose_bytes("doc.pdf", b"%PDF-1.4\n1 0 obj\nendobj\n")
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertIn("Warning:", result.message)
        self.assertIn("%%EOF", result.message)


class ZipIntegrityTests(IntegrityTestCase):
    def _real_zip(self, name="archive.zip", entries=None):
        path = self.dir / name
        with zipfile.ZipFile(path, "w") as archive:
            for entry, data in (entries or {"docs/readme.txt": "hello"}).items():
                archive.writestr(entry, data)
        return path

    def _patch_eocd(self, path, field_offset, value, value_length=2):
        data = bytearray(path.read_bytes())
        eocd = data.rfind(b"PK\x05\x06")
        start = eocd + field_offset
        data[start : start + value_length] = value.to_bytes(value_length, "little")
        path.write_bytes(bytes(data))

    def test_well_formed_zip_has_no_warning(self):
        result = diagnose(self._real_zip())
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)

    def test_zip_without_eocd_warns(self):
        # Crafted local-header bytes only: no end-of-central-directory record.
        name = b"docs/readme.txt"
        header = b"PK\x03\x04" + b"\x14\x00\x00\x00\x08\x00" + b"\x00" * 8
        header += len(name).to_bytes(2, "little") + b"\x00\x00"
        result = self.diagnose_bytes("broken.zip", header + name + b"\x00" * 16)
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertIn("Warning:", result.message)
        self.assertIn("end-of-central-directory", result.message)

    def test_zip_with_central_directory_past_eof_warns(self):
        path = self._real_zip("damaged.zip")
        size = path.stat().st_size
        # Point the EOCD's central-directory offset beyond the file.
        self._patch_eocd(path, 16, size * 2, value_length=4)
        result = diagnose(path)
        self.assertIn("Warning:", result.message)
        self.assertIn("past the end", result.message)

    def test_zip_with_wrong_entry_count_warns(self):
        path = self._real_zip("damaged.zip")
        # Declare five more entries than the central directory holds.
        self._patch_eocd(path, 10, 6)
        result = diagnose(path)
        self.assertIn("Warning:", result.message)
        self.assertIn("declares 6 entries", result.message)


class IsoBmffIntegrityTests(IntegrityTestCase):
    def test_well_formed_ftyp_has_no_warning(self):
        result = self.diagnose_bytes("clip.mp4", _ftyp(b"isom"))
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)

    def test_box_claiming_past_eof_warns(self):
        # First box declares 1000 bytes but the file is far smaller.
        result = self.diagnose_bytes("clip.mp4", _ftyp(b"isom", box_size=1000) + b"\x00" * 8)
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertIn("Warning:", result.message)
        self.assertIn("past the end", result.message)

    def test_trailing_bytes_after_last_box_warn(self):
        result = self.diagnose_bytes("clip.mp4", _ftyp(b"isom") + b"\x01\x02\x03")
        self.assertIn("Warning:", result.message)
        self.assertIn("trailing byte", result.message)


class TarIntegrityTests(IntegrityTestCase):
    def _real_tar(self, name="bundle.tar"):
        path = self.dir / name
        payload = self.dir / "payload.txt"
        payload.write_bytes(b"hello tar\n")
        with tarfile.open(path, "w") as archive:
            archive.add(payload, arcname="payload.txt")
        return path

    def test_well_formed_tar_has_no_warning(self):
        result = diagnose(self._real_tar())
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)

    def test_corrupted_tar_header_warns(self):
        path = self._real_tar("damaged.tar")
        data = bytearray(path.read_bytes())
        data[100] ^= 0xFF  # flip a byte inside the first header's name field
        path.write_bytes(bytes(data))
        result = diagnose(path)
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertIn("Warning:", result.message)
        self.assertIn("checksum", result.message)


class UntouchedFormatsTests(IntegrityTestCase):
    def test_webp_and_unknown_formats_have_no_integrity_notes(self):
        # Formats without a checker in this release stay silent.
        webp = self.write("photo.jpg", b"RIFF" + (512).to_bytes(4, "little") + b"WEBPVP8 " + b"\x00" * 64)
        result = diagnose(webp)
        self.assertEqual(result.verdict, Verdict.MISMATCH)
        self.assertNotIn("Warning:", result.message)


if __name__ == "__main__":
    unittest.main()
