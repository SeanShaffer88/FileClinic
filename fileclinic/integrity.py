"""Structural integrity checks for detected formats.

Evidence-first: a note is only raised when the file's own structure proves
a problem — a missing end marker, a box that runs past the end of the file,
an inconsistent central directory. Notes never change the verdict; they
explain *why* a file may not open even when its extension matches.

Checks in this release: PNG, JPEG, GIF, PDF, ZIP (and ZIP-based Office/
OpenDocument), ISO BMFF (MP4/QuickTime/M4A/M4B/HEIC/HEIF/AVIF), TAR,
7z, RAR (v4 and v5), Ogg pages, ASF (WMV/WMA), and RIFF chunks
(WAV/WebP/AVI).
"""

from __future__ import annotations

import os
import zlib
from pathlib import Path

from .signatures import ZIP_REFINEMENT_READ_SIZE, Signature, _central_directory_names

# Formats sharing the ISO BMFF box structure checked below.
_ISOBMFF_FORMATS = frozenset({"MP4", "QuickTime", "M4A", "M4B", "HEIC", "HEIF", "AVIF"})
# Formats sharing the RIFF container layout (size field + chunk walk).
_RIFF_FORMATS = frozenset({"WAV", "WebP", "AVI"})
# Formats that are ZIP containers under the hood.
_ZIP_FORMATS = frozenset(
    {
        "ZIP",
        "DOCX",
        "XLSX",
        "PPTX",
        "Office document",
        "ODF document",
        "OpenDocument spreadsheet",
        "OpenDocument presentation",
    }
)

_PNG_IEND = b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
_JPEG_EOI = b"\xff\xd9"
_GIF_TRAILER = 0x3B
# Scan this many trailing bytes for the JPEG end marker: long enough to
# tolerate small trailers, short enough that an embedded thumbnail's EOI
# (deep inside the file) cannot mask a truncation.
_JPEG_TAIL_SCAN = 1024


def check_integrity(path: str | Path, signature: Signature) -> tuple[str, ...]:
    """Return integrity notes for ``path``; empty when the structure is sound."""
    path = Path(path)
    name = signature.format_name
    try:
        if name == "PNG":
            return _check_png(path)
        if name == "JPEG":
            return _check_jpeg(path)
        if name == "GIF":
            return _check_gif(path)
        if name == "PDF":
            return _check_pdf(path)
        if name in _ZIP_FORMATS:
            return _check_zip(path)
        if name in _ISOBMFF_FORMATS:
            return _check_isobmff(path)
        if name == "TAR archive":
            return _check_tar(path)
        if name == "7-Zip":
            return _check_7z(path)
        if name == "RAR":
            return _check_rar(path)
        if name == "OGG":
            return _check_ogg(path)
        if name == "ASF/WMV":
            return _check_asf(path)
        if name in _RIFF_FORMATS:
            return _check_riff(path)
    except OSError:
        # Unreadable mid-check (file replaced/removed after hashing): report
        # nothing rather than guess.
        return ()
    return ()


def _check_png(path: Path) -> tuple[str, ...]:
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        if size < 12:
            return ("PNG end marker (IEND) missing; file may be truncated",)
        handle.seek(-12, os.SEEK_END)
        if handle.read(12) != _PNG_IEND:
            return ("PNG end marker (IEND) missing; file may be truncated",)
    return ()


def _check_jpeg(path: Path) -> tuple[str, ...]:
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        scan = min(size, _JPEG_TAIL_SCAN)
        handle.seek(size - scan)
        if _JPEG_EOI not in handle.read(scan):
            return ("JPEG end-of-image marker (FFD9) not found near the end; file may be truncated",)
    return ()


def _check_gif(path: Path) -> tuple[str, ...]:
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            return ("GIF trailer (0x3B) missing; file may be truncated",)
        handle.seek(-1, os.SEEK_END)
        if handle.read(1) != bytes([_GIF_TRAILER]):
            return ("GIF trailer (0x3B) missing; file may be truncated",)
    return ()


def _check_pdf(path: Path) -> tuple[str, ...]:
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        scan = min(size, 1024)
        handle.seek(size - scan)
        if b"%%EOF" not in handle.read(scan):
            return ("PDF end marker (%%EOF) not found near the end; file may be truncated",)
    return ()


def _check_zip(path: Path) -> tuple[str, ...]:
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        handle.seek(max(0, size - ZIP_REFINEMENT_READ_SIZE))
        tail = handle.read(ZIP_REFINEMENT_READ_SIZE)

    eocd = tail.rfind(b"PK\x05\x06")
    if eocd < 0 or eocd + 22 > len(tail):
        return ("ZIP end-of-central-directory record missing; archive may be truncated",)
    comment_length = int.from_bytes(tail[eocd + 20 : eocd + 22], "little")
    if eocd + 22 + comment_length != len(tail):
        return ("ZIP end-of-central-directory record does not reach the end of the file; archive may be corrupted",)

    cd_size = int.from_bytes(tail[eocd + 12 : eocd + 16], "little")
    cd_offset = int.from_bytes(tail[eocd + 16 : eocd + 20], "little")
    declared = int.from_bytes(tail[eocd + 10 : eocd + 12], "little")
    if cd_size == 0xFFFFFFFF or cd_offset == 0xFFFFFFFF:
        return ()  # zip64: cannot validate cheaply, and no evidence of damage
    if cd_offset + cd_size > size:
        return ("ZIP central directory runs past the end of the file; archive may be truncated",)

    with path.open("rb") as handle:
        names = _central_directory_names(handle, tail, size)
    if names is None:
        return ("ZIP central directory unreadable; archive may be corrupted",)
    if len(names) != declared:
        return (
            f"ZIP central directory declares {declared} entries but only {len(names)} are readable; "
            "archive may be corrupted",
        )
    return ()


def _check_isobmff(path: Path) -> tuple[str, ...]:
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        offset = 0
        while offset + 8 <= size:
            handle.seek(offset)
            header = handle.read(16)
            box_size = int.from_bytes(header[0:4], "big")
            header_length = 8
            if box_size == 1:
                if len(header) < 16:
                    return ("ISO BMFF extended box header truncated; file may be truncated",)
                box_size = int.from_bytes(header[8:16], "big")
                header_length = 16
            elif box_size == 0:
                offset = size  # box extends to the end of the file
                break
            if box_size < header_length:
                return (f"ISO BMFF box at offset {offset} has an invalid size ({box_size}); file may be corrupted",)
            if offset + box_size > size:
                return ("ISO BMFF box structure runs past the end of the file; file may be truncated",)
            offset += box_size
        if offset < size:
            return (f"{size - offset} trailing byte(s) after the last ISO BMFF box; file may be truncated",)
    return ()


def _check_tar(path: Path) -> tuple[str, ...]:
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        handle.seek(0)
        header = handle.read(512)
        if len(header) < 512:
            return ("TAR header truncated; file may be truncated",)
        # The header checksum is the byte sum with its own field as spaces.
        stored = header[148:156]
        unsigned = bytearray(header)
        unsigned[148:156] = b" " * 8
        computed = sum(unsigned)
        try:
            expected = int(stored.replace(b"\x00", b" ").strip() or b"0", 8)
        except ValueError:
            expected = -1
        notes: list[str] = []
        if expected != computed:
            notes.append("TAR header checksum invalid; file may be corrupted")
        # POSIX/GNU archives end with two 512-byte zero blocks.
        handle.seek(max(0, size - 1024))
        trailer = handle.read(1024)
        if len(trailer) == 1024 and any(trailer):
            notes.append("TAR end-of-archive marker missing; file may be truncated")
    return tuple(notes)


def _check_7z(path: Path) -> tuple[str, ...]:
    """Validate the fixed 7z start header and bound the next-header record."""
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        handle.seek(0)
        head = handle.read(32)
        if len(head) < 32:
            return ("7z start header truncated; archive may be truncated",)
        # signature(6) version(2) start-header-crc(4) next-offset(8)
        # next-size(8) next-crc(4); the start CRC covers the last 20 bytes.
        stored_start_crc = int.from_bytes(head[8:12], "little")
        if zlib.crc32(head[12:32]) & 0xFFFFFFFF != stored_start_crc:
            return ("7z start header checksum invalid; archive may be corrupted",)
        next_offset = int.from_bytes(head[12:20], "little")
        next_size = int.from_bytes(head[20:28], "little")
        next_crc = int.from_bytes(head[28:32], "little")
        header_start = 32 + next_offset
        if header_start > size or header_start + next_size > size:
            return ("7z header runs past the end of the file; archive may be truncated",)
        if next_size:
            handle.seek(header_start)
            blob = handle.read(next_size)
            if zlib.crc32(blob) & 0xFFFFFFFF != next_crc:
                return ("7z header checksum invalid; archive may be corrupted",)
    return ()


def _check_rar(path: Path) -> tuple[str, ...]:
    """Walk RAR block headers (v4 fixed layout, v5 variable layout).

    Structural evidence only: every block must fit inside the file and the
    chain must end on an end-of-archive block that lands exactly at EOF.
    Header checksums are not verified here (miss, never false claim).
    """
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        handle.seek(0)
        signature = handle.read(8)
        if signature.startswith(b"Rar!\x1a\x07\x00"):
            return _walk_rar4(handle, size)
        if signature.startswith(b"Rar!\x1a\x07\x01\x00"):
            return _walk_rar5(handle, size)
    return ()


def _walk_rar4(handle, size: int) -> tuple[str, ...]:
    offset = 7  # 7-byte v4 signature
    while offset < size:
        handle.seek(offset)
        header = handle.read(7)
        if len(header) < 7:
            return ("RAR header truncated at end of file; archive may be truncated",)
        block_type = header[2]
        flags = int.from_bytes(header[3:5], "little")
        head_size = int.from_bytes(header[5:7], "little")
        if head_size < 7:
            return (f"RAR block at offset {offset} has an invalid size ({head_size}); archive may be corrupted",)
        data_size = 0
        if flags & 0x8000 or block_type in (0x74, 0x7A):  # long block, or file/service header
            if head_size < 11:
                return ("RAR block header truncated; archive may be truncated",)
            handle.seek(offset + 7)
            data_size = int.from_bytes(handle.read(4), "little")
        total = head_size + data_size
        if offset + total > size:
            return ("RAR block runs past the end of the file; archive may be truncated",)
        if block_type == 0x7B:  # ENDARC
            if offset + total != size:
                return ("RAR archive has data after its end-of-archive block; archive may be corrupted",)
            return ()
        offset += total
    return ("RAR end-of-archive block missing; archive may be truncated",)


def _read_vint(buffer: bytes, pos: int) -> tuple[int | None, int]:
    """Decode a RAR5 variable-length integer; (None, pos) on failure."""
    value = 0
    shift = 0
    while pos < len(buffer):
        byte = buffer[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, pos
        shift += 7
        if shift > 63:
            return None, pos
    return None, pos


def _walk_rar5(handle, size: int) -> tuple[str, ...]:
    offset = 8  # 8-byte v5 signature
    while offset < size:
        handle.seek(offset)
        window = handle.read(min(24, size - offset))
        if len(window) < 5:
            return ("RAR5 header truncated at end of file; archive may be truncated",)
        # crc32(4) then vint header-size (covers everything after that vint)
        header_size, pos = _read_vint(window, 4)
        if header_size is None or header_size < 2:
            return (f"RAR5 block at offset {offset} has an invalid size; archive may be corrupted",)
        header_start = offset + pos
        if header_start + header_size > size:
            return ("RAR5 header runs past the end of the file; archive may be truncated",)
        handle.seek(header_start)
        header_data = handle.read(header_size)
        block_type, data_pos = _read_vint(header_data, 0)
        flags, data_pos = _read_vint(header_data, data_pos)
        if block_type is None or flags is None:
            return ("RAR5 block header unreadable; archive may be corrupted",)
        data_size = 0
        if flags & 0x0001:  # optional extra area size precedes the data size
            _extra, data_pos = _read_vint(header_data, data_pos)
        if flags & 0x0002:
            data_size, data_pos = _read_vint(header_data, data_pos)
            if data_size is None:
                return ("RAR5 data size unreadable; archive may be corrupted",)
        total = (header_start - offset) + header_size + data_size
        if offset + total > size:
            return ("RAR5 block data runs past the end of the file; archive may be truncated",)
        if block_type == 5:  # RAR5 ENDARC (RAR4 uses 0x7B)
            if offset + total != size:
                return ("RAR archive has data after its end-of-archive block; archive may be corrupted",)
            return ()
        offset += total
    return ("RAR end-of-archive block missing; archive may be truncated",)


_REVERSE_BITS = bytes(int(f"{n:08b}"[::-1], 2) for n in range(256))


def _ogg_crc(page: bytes) -> int:
    # Ogg uses the same polynomial as zlib, but MSB first and without
    # initial or final complements. Reflect each input byte and the result.
    reflected = zlib.crc32(page.translate(_REVERSE_BITS), 0xFFFFFFFF) ^ 0xFFFFFFFF
    return int.from_bytes(reflected.to_bytes(4, "little").translate(_REVERSE_BITS), "big")


def _check_ogg(path: Path) -> tuple[str, ...]:
    """Walk Ogg pages: magic, version, bounds, and per-page CRC-32."""
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        offset = 0
        while offset < size:
            handle.seek(offset)
            header = handle.read(27)
            if len(header) < 27 or header[:4] != b"OggS":
                return ("Ogg page structure damaged; file may be truncated or corrupted",)
            if header[4] != 0:
                return ("Ogg page version not supported; file may be corrupted",)
            segment_count = header[26]
            table = handle.read(segment_count)
            if len(table) < segment_count:
                return ("Ogg page segment table truncated; file may be truncated",)
            page_length = 27 + segment_count + sum(table)
            if offset + page_length > size:
                return ("Ogg page runs past the end of the file; file may be truncated",)
            handle.seek(offset)
            page = handle.read(page_length)
            stored_crc = int.from_bytes(page[22:26], "little")
            check = bytearray(page)
            check[22:26] = b"\x00" * 4
            if _ogg_crc(bytes(check)) != stored_crc:
                return ("Ogg page checksum invalid; file may be corrupted",)
            offset += page_length
    return ()


def _check_asf(path: Path) -> tuple[str, ...]:
    """Walk ASF top-level objects: GUID(16) + Object Size(8) chains."""
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        offset = 0
        while offset < size:
            handle.seek(offset)
            obj = handle.read(24)
            if len(obj) < 24:
                return ("ASF object header truncated; file may be truncated",)
            obj_size = int.from_bytes(obj[16:24], "little")
            if obj_size < 24:
                return (f"ASF object at offset {offset} has an invalid size ({obj_size}); file may be corrupted",)
            if offset + obj_size > size:
                return ("ASF object runs past the end of the file; file may be truncated",)
            offset += obj_size
    return ()


def _check_riff(path: Path) -> tuple[str, ...]:
    """Validate the RIFF declared size and walk the chunk table inside it."""
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        handle.seek(0)
        head = handle.read(12)
        if len(head) < 12:
            return ("RIFF header truncated; file may be truncated",)
        declared_end = 8 + int.from_bytes(head[4:8], "little")
        if declared_end > size:
            return ("RIFF declared size runs past the end of the file; file may be truncated",)
        offset = 12
        while offset + 8 <= declared_end:
            handle.seek(offset)
            chunk = handle.read(8)
            if len(chunk) < 8:
                break
            chunk_size = int.from_bytes(chunk[4:8], "little")
            if offset + 8 + chunk_size > declared_end:
                return ("RIFF chunk runs past the declared size; file may be corrupted",)
            offset += 8 + chunk_size + (chunk_size & 1)  # chunks are word-aligned
    return ()
