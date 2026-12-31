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
        path = self.write(name, data)
        result = diagnose(path)
        self.assertEqual(path.read_bytes(), data)
        return result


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


def _7z_bytes(
    next_offset: int = 0, blob: bytes = b"\x00" * 8, *, corrupt_start_crc=False, corrupt_blob_crc=False
) -> bytes:
    """Minimal 7z: fixed start header pointing at ``blob`` at ``next_offset``."""
    next_crc = zlib.crc32(blob) & 0xFFFFFFFF
    if corrupt_blob_crc:
        next_crc ^= 0xFF
    start = next_offset.to_bytes(8, "little") + len(blob).to_bytes(8, "little") + next_crc.to_bytes(4, "little")
    start_crc = zlib.crc32(start) & 0xFFFFFFFF
    if corrupt_start_crc:
        start_crc ^= 0xFF
    return b"7z\xbc\xaf\x27\x1c" + b"\x00\x04" + start_crc.to_bytes(4, "little") + start + blob


def _rar4_block(block_type: int, flags: int = 0, body: bytes = b"") -> bytes:
    """One RAR4 block: CRC(2) + type + flags + head-size + body."""
    head_size = 7 + len(body)
    payload = bytes([block_type]) + flags.to_bytes(2, "little") + head_size.to_bytes(2, "little") + body
    crc = (zlib.crc32(payload) & 0xFFFF).to_bytes(2, "little")
    return crc + payload


# Empty RAR5 archive verified with 7-Zip. The end header is type 5, flags 4.
_RAR5_MAIN = bytes.fromhex("526172211a070100 c51a3332 03010000")
_RAR5_END = bytes.fromhex("1d775651 03050400")

# FFmpeg libopus, 40 ms mono silence. Keep the encoder's original page CRCs.
_OGG = bytes.fromhex(
    "4f676753000200000000000000005cb7d54e000000005dffcab201134f707573486561640101380180bb0000"
    "0000004f676753000000000000000000005cb7d54e01000000e83d101e013e4f707573546167730d0000004c"
    "61766636332e31362e313030010000001d000000656e636f6465723d4c61766336332e32342e313030206c69"
    "626f7075734f6767530004b8080000000000005cb7d54e020000004047d27003030303f8fffef8fffef8fffe"
)


_ASF_HEADER_GUID = bytes.fromhex("3026B2758E66CF11A6D900AA0062CE6C")


def _asf_bytes(obj_size: int | None = None, total: int = 64) -> bytes:
    size = total if obj_size is None else obj_size
    return _ASF_HEADER_GUID + size.to_bytes(8, "little") + b"\x00" * (total - 24)


def _wav_bytes(declared: int | None = None) -> bytes:
    fmt = b"fmt " + (16).to_bytes(4, "little") + b"\x00" * 16
    data = b"data" + (4).to_bytes(4, "little") + b"\x01\x02\x03\x04"
    body = b"WAVE" + fmt + data
    return b"RIFF" + (len(body) if declared is None else declared).to_bytes(4, "little") + body


class SevenZipIntegrityTests(IntegrityTestCase):
    def test_well_formed_7z_has_no_warning(self):
        result = self.diagnose_bytes("bundle.7z", _7z_bytes())
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)

    def test_bad_start_header_crc_warns(self):
        result = self.diagnose_bytes("bundle.7z", _7z_bytes(corrupt_start_crc=True))
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertIn("Warning:", result.message)
        self.assertIn("start header checksum", result.message)

    def test_header_past_eof_warns(self):
        result = self.diagnose_bytes("bundle.7z", _7z_bytes(next_offset=10_000))
        self.assertIn("Warning:", result.message)
        self.assertIn("past the end", result.message)

    def test_bad_header_crc_warns(self):
        result = self.diagnose_bytes("bundle.7z", _7z_bytes(corrupt_blob_crc=True))
        self.assertIn("Warning:", result.message)
        self.assertIn("header checksum", result.message)


class RarIntegrityTests(IntegrityTestCase):
    def test_well_formed_rar4_has_no_warning(self):
        data = b"Rar!\x1a\x07\x00" + _rar4_block(0x73, 0, b"\x00" * 6) + _rar4_block(0x7B)
        result = self.diagnose_bytes("bundle.rar", data)
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)

    def test_rar4_without_endarc_warns(self):
        data = b"Rar!\x1a\x07\x00" + _rar4_block(0x73, 0, b"\x00" * 6)
        result = self.diagnose_bytes("bundle.rar", data)
        self.assertIn("Warning:", result.message)
        self.assertIn("end-of-archive block missing", result.message)

    def test_rar4_block_past_eof_warns(self):
        bogus = b"\x00\x00" + b"\x73" + b"\x00\x00" + (9999).to_bytes(2, "little") + b"\x00" * 6
        result = self.diagnose_bytes("bundle.rar", b"Rar!\x1a\x07\x00" + bogus)
        self.assertIn("Warning:", result.message)
        self.assertIn("past the end", result.message)

    def test_rar4_trailing_data_after_endarc_warns(self):
        data = b"Rar!\x1a\x07\x00" + _rar4_block(0x73, 0, b"\x00" * 6) + _rar4_block(0x7B) + b"junk"
        result = self.diagnose_bytes("bundle.rar", data)
        self.assertIn("Warning:", result.message)
        self.assertIn("after its end-of-archive", result.message)

    def test_well_formed_rar5_has_no_warning(self):
        data = _RAR5_MAIN + _RAR5_END
        result = self.diagnose_bytes("bundle.rar", data)
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)

    def test_rar5_trailing_data_warns(self):
        result = self.diagnose_bytes("bundle.rar", _RAR5_MAIN + _RAR5_END + b"junk")
        self.assertIn("data after", result.message)

    def test_rar5_header_past_eof_warns(self):
        # Header-size vint claims 200 bytes that do not exist.
        bad = b"\x00\x00\x00\x00" + b"\xc8\x01" + b"\x01\x00"
        result = self.diagnose_bytes("bundle.rar", b"Rar!\x1a\x07\x01\x00" + bad)
        self.assertIn("Warning:", result.message)
        self.assertIn("past the end", result.message)

    def test_rar5_without_endarc_warns(self):
        data = _RAR5_MAIN
        result = self.diagnose_bytes("bundle.rar", data)
        self.assertIn("Warning:", result.message)
        self.assertIn("end-of-archive block missing", result.message)


class OggIntegrityTests(IntegrityTestCase):
    def test_well_formed_ogg_has_no_warning(self):
        result = self.diagnose_bytes("track.ogg", _OGG)
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)

    def test_bad_page_crc_warns(self):
        page = bytearray(_OGG)
        page[-1] ^= 0xFF  # corrupt payload after the CRC was computed
        result = self.diagnose_bytes("track.ogg", bytes(page))
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertIn("Warning:", result.message)
        self.assertIn("checksum", result.message)

    def test_truncated_page_warns(self):
        result = self.diagnose_bytes("track.ogg", _OGG[:-5])
        self.assertIn("Warning:", result.message)
        self.assertIn("past the end", result.message)


class AsfIntegrityTests(IntegrityTestCase):
    def test_well_formed_asf_has_no_warning(self):
        result = self.diagnose_bytes("clip.wmv", _asf_bytes())
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)

    def test_object_past_eof_warns(self):
        result = self.diagnose_bytes("clip.wmv", _asf_bytes(obj_size=9999))
        self.assertIn("Warning:", result.message)
        self.assertIn("past the end", result.message)


class RiffIntegrityTests(IntegrityTestCase):
    def test_well_formed_wav_has_no_warning(self):
        result = self.diagnose_bytes("voice.wav", _wav_bytes())
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)

    def test_wav_declared_size_past_eof_warns(self):
        result = self.diagnose_bytes("voice.wav", _wav_bytes(declared=500))
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertIn("Warning:", result.message)
        self.assertIn("past the end", result.message)

    def test_wav_chunk_past_declared_size_warns(self):
        # Declared size ends inside the data chunk: header fits, payload does not.
        result = self.diagnose_bytes("voice.wav", _wav_bytes(declared=36))
        self.assertIn("Warning:", result.message)
        self.assertIn("past the declared size", result.message)

    def test_webp_with_correct_riff_size_has_no_warning(self):
        webp = self.write("photo.webp", b"RIFF" + (72).to_bytes(4, "little") + b"WEBPVP8 " + b"\x00" * 64)
        result = diagnose(webp)
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)

    def test_lossless_webp_has_no_warning(self):
        # FFmpeg libwebp, 2x2 black image.
        data = bytes.fromhex("524946461a000000574542505650384c0e0000002f01400000071011fd0f4444ff03")
        result = self.diagnose_bytes("pixel.webp", data)
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)

    def test_webp_with_bogus_riff_size_warns(self):
        # The old fixture size (512 vs 80 actual bytes) is exactly the damage
        # this check exists to catch — hence the corrected fixtures elsewhere.
        webp = self.write("photo.webp", b"RIFF" + (512).to_bytes(4, "little") + b"WEBPVP8 " + b"\x00" * 64)
        result = diagnose(webp)
        self.assertIn("Warning:", result.message)
        self.assertIn("past the end", result.message)


class UncheckedFormatsTests(IntegrityTestCase):
    def test_format_without_a_checker_has_no_integrity_notes(self):
        # FLAC has no structural checker in this release: silence is not approval.
        flac = self.write("track.flac", b"fLaC" + b"\x00" * 32)
        result = diagnose(flac)
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertNotIn("Warning:", result.message)


if __name__ == "__main__":
    unittest.main()
