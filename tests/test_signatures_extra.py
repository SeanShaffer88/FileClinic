import tempfile
import unittest
from pathlib import Path

from fileclinic.actions import build_show_command
from fileclinic.diagnosis import Verdict, diagnose
from fileclinic.signatures import detect_format


def _zip_with_marker(marker: bytes) -> bytes:
    name = marker + b"x" * (30 - len(marker))
    header = b"PK\x03\x04" + b"\x14\x00\x00\x00\x08\x00" + b"\x00" * 8
    header += len(name).to_bytes(2, "little") + b"\x00\x00"
    return header + name + b"\x00" * 16


class ExtraSignatureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def test_wav_detected(self):
        path = self.write("a.wav", b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 16)
        self.assertEqual(detect_format(path).format_name, "WAV")

    def test_mp4_vs_quicktime(self):
        mp4 = self.write("a.mp4", b"\x00\x00\x00\x18ftypisom" + b"\x00" * 16)
        mov = self.write("a.mov", b"\x00\x00\x00\x14ftypqt  " + b"\x00" * 16)
        self.assertEqual(detect_format(mp4).format_name, "MP4")
        self.assertEqual(detect_format(mov).format_name, "QuickTime")

    def test_mp3_frame_sync_without_id3(self):
        path = self.write("a.mp3", b"\xff\xfb\x90\x00" + b"\x00" * 32)
        self.assertEqual(detect_format(path).format_name, "MP3")

    def test_rar_and_7z(self):
        rar = self.write("a.rar", b"Rar!\x1a\x07\x01\x00" + b"\x00" * 16)
        seven = self.write("a.7z", b"7z\xbc\xaf\x27\x1c" + b"\x00" * 16)
        self.assertEqual(detect_format(rar).format_name, "RAR")
        self.assertEqual(detect_format(seven).format_name, "7-Zip")

    def test_pe_executable(self):
        # A real PE: MZ stub with e_lfanew pointing at a PE\0\0 signature.
        data = bytearray(0x90)
        data[0:2] = b"MZ"
        data[0x3C:0x40] = (0x80).to_bytes(4, "little")
        data[0x80:0x84] = b"PE\x00\x00"
        path = self.write("a.exe", bytes(data))
        self.assertEqual(detect_format(path).format_name, "PE executable")

    def test_bare_mz_without_pe_header_is_not_enough_evidence(self):
        # "MZ" is two bytes that any text file can start with.
        path = self.write("notes.exe", b"MZ" + b"\x00" * 64)
        self.assertIsNone(detect_format(path))

    def test_docx_sniffed_from_zip(self):
        path = self.write("a.docx", _zip_with_marker(b"word/"))
        self.assertEqual(detect_format(path).format_name, "DOCX")

    def test_plain_zip_stays_zip(self):
        path = self.write("a.zip", _zip_with_marker(b"docs/"))
        self.assertEqual(detect_format(path).format_name, "ZIP")

    def test_empty_file_is_not_enough_evidence(self):
        path = self.write("empty.jpg", b"")
        self.assertIsNone(detect_format(path))
        result = diagnose(path)
        self.assertEqual(result.verdict, Verdict.NOT_ENOUGH_EVIDENCE)
        self.assertIsNone(result.safe_action)

    def test_mismatch_with_new_format(self):
        path = self.write("song.mp3", b"RIFF" + (512).to_bytes(4, "little") + b"WEBPVP8 " + b"\x00" * 64)
        result = diagnose(path)
        self.assertEqual(result.verdict, Verdict.MISMATCH)
        self.assertEqual(
            result.message,
            "File is named song.mp3 but contents are WebP. Windows expects MP3.",
        )
        self.assertEqual(result.safe_action, "Save a WebP copy")

    def test_diagnosis_reports_size_and_hash(self):
        data = b"\xff\xd8\xff\xe0" + b"\x11" * 100
        path = self.write("real.jpg", data)
        result = diagnose(path)
        self.assertEqual(result.file_size, len(data))
        import hashlib

        self.assertEqual(result.sha256, hashlib.sha256(data).hexdigest())


class ShowInFolderTests(unittest.TestCase):
    def test_windows_command_selects_file(self):
        cmd = build_show_command("C:/Users/x/photo.jpg", "Windows")
        self.assertEqual(cmd[:2], ["explorer", "/select,"])
        self.assertTrue(cmd[2].endswith("photo.jpg"))

    def test_macos_command_reveals_file(self):
        cmd = build_show_command("/Users/x/photo.jpg", "Darwin")
        self.assertEqual(cmd, ["open", "-R", "/Users/x/photo.jpg"])

    def test_linux_command_opens_folder(self):
        cmd = build_show_command("/home/x/photo.jpg", "Linux")
        self.assertEqual(cmd, ["xdg-open", "/home/x"])


if __name__ == "__main__":
    unittest.main()
