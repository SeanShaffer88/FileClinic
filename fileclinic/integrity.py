"""Structural integrity checks for detected formats.

Evidence-first: a note is only raised when the file's own structure proves
a problem — a missing end marker, a box that runs past the end of the file,
an inconsistent central directory. Notes never change the verdict; they
explain *why* a file may not open even when its extension matches.

Checks in this release: PNG, JPEG, GIF, PDF, ZIP (and ZIP-based Office/
OpenDocument), ISO BMFF (MP4/QuickTime/M4A/M4B/HEIC/HEIF/AVIF), TAR.
"""

from __future__ import annotations

import os
from pathlib import Path

from .signatures import ZIP_REFINEMENT_READ_SIZE, Signature, _central_directory_names

# Formats sharing the ISO BMFF box structure checked below.
_ISOBMFF_FORMATS = frozenset({"MP4", "QuickTime", "M4A", "M4B", "HEIC", "HEIF", "AVIF"})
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
