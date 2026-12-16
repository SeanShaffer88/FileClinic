import hashlib
import tempfile
import unittest
from pathlib import Path

from fileclinic.diagnosis import Verdict, diagnose
from fileclinic.safe_copy import propose_destination, save_copy, sha256_of
from fileclinic.signatures import detect_format

WEBP_BYTES = b"RIFF" + (72).to_bytes(4, "little") + b"WEBPVP8 " + b"\x00" * 64
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 64


class SignatureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def test_webp_signature_detected(self):
        path = self.write("photo.jpg", WEBP_BYTES)
        detected = detect_format(path)
        self.assertIsNotNone(detected)
        self.assertEqual(detected.format_name, "WebP")
        self.assertEqual(detected.extension, ".webp")

    def test_jpeg_signature_detected(self):
        path = self.write("real.jpg", JPEG_BYTES)
        self.assertEqual(detect_format(path).format_name, "JPEG")

    def test_unknown_content_returns_none(self):
        path = self.write("mystery.jpg", b"\x00\x01\x02\x03 not a known signature at all")
        self.assertIsNone(detect_format(path))


class DiagnosisTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def test_jpg_extension_with_webp_content_is_mismatch(self):
        path = self.write("photo.jpg", WEBP_BYTES)
        result = diagnose(path)
        self.assertEqual(result.verdict, Verdict.MISMATCH)
        self.assertEqual(
            result.message,
            "File is named photo.jpg but contents are WebP. Windows expects JPEG.",
        )
        self.assertEqual(result.safe_action, "Save a WebP copy")

    def test_matching_extension_and_content(self):
        path = self.write("photo.webp", WEBP_BYTES)
        result = diagnose(path)
        self.assertEqual(result.verdict, Verdict.MATCH)
        self.assertIsNone(result.safe_action)

    def test_unclear_signature_says_not_enough_evidence(self):
        path = self.write("photo.jpg", b"\x99" * 40)
        result = diagnose(path)
        self.assertEqual(result.verdict, Verdict.NOT_ENOUGH_EVIDENCE)
        self.assertEqual(result.message, "Not enough evidence. Cannot diagnose.")
        self.assertIsNone(result.safe_action)


class SafeCopyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def test_proposes_webp_next_to_source(self):
        source = self.write("photo.jpg", WEBP_BYTES)
        self.assertEqual(propose_destination(source, ".webp"), self.dir / "photo.webp")

    def test_never_overwrites_existing_destination(self):
        source = self.write("photo.jpg", WEBP_BYTES)
        (self.dir / "photo.webp").write_bytes(b"existing")
        (self.dir / "photo (1).webp").write_bytes(b"existing")
        proposed = propose_destination(source, ".webp")
        self.assertEqual(proposed, self.dir / "photo (2).webp")
        self.assertFalse(proposed.exists())

    def test_save_copy_verifies_hash_and_leaves_original(self):
        source = self.write("photo.jpg", WEBP_BYTES)
        original_bytes = source.read_bytes()
        result = save_copy(source)
        self.assertTrue(result.verified)
        self.assertEqual(result.destination, self.dir / "photo.webp")
        self.assertEqual(result.destination.read_bytes(), original_bytes)
        self.assertEqual(result.sha256, hashlib.sha256(original_bytes).hexdigest())
        self.assertEqual(sha256_of(result.destination), result.sha256)
        self.assertEqual(source.read_bytes(), original_bytes)

    def test_save_copy_refuses_to_overwrite(self):
        source = self.write("photo.jpg", WEBP_BYTES)
        existing = self.write("photo.webp", b"keep me")
        with self.assertRaises(FileExistsError):
            save_copy(source, existing)
        self.assertEqual(existing.read_bytes(), b"keep me")

    def test_save_copy_moves_past_a_taken_first_name(self):
        # Roadmap: even when the first suggested name is already taken,
        # auto-destination lands on the next free name — nothing replaced.
        source = self.write("photo.jpg", WEBP_BYTES)
        taken = self.write("photo.webp", b"keep me")
        result = save_copy(source)
        self.assertEqual(result.destination, self.dir / "photo (1).webp")
        self.assertEqual(result.destination.read_bytes(), WEBP_BYTES)
        self.assertEqual(taken.read_bytes(), b"keep me")
        self.assertEqual(source.read_bytes(), WEBP_BYTES)

    def test_save_copy_refuses_same_path_as_source(self):
        source = self.write("photo.webp", WEBP_BYTES)
        with self.assertRaises(ValueError):
            save_copy(source, source)


if __name__ == "__main__":
    unittest.main()
