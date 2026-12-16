"""Magic-number (file signature) detection.

Reads only the first bytes of a file and reports what the content actually
is. Detection is evidence-first: if no known signature matches, the result
is ``None`` and callers must say "not enough evidence" rather than guess.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

SIGNATURE_READ_SIZE = 128
# ZIP brand markers (e.g. "word/") live in local file header names, which can
# sit well past the first 128 bytes when the archive's first entry is long.
# Refine ZIP matches against a wider window so a real DOCX/XLSX is not
# misdiagnosed as a plain ZIP.
ZIP_REFINEMENT_READ_SIZE = 64 * 1024

Check = tuple[int, bytes]
Variant = tuple[Check, ...]


@dataclass(frozen=True)
class Signature:
    format_name: str
    extension: str
    description: str


@dataclass(frozen=True)
class FormatDef:
    signature: Signature
    variants: tuple[Variant, ...]  # any one variant matching is enough


def _sig(name: str, ext: str, desc: str) -> Signature:
    return Signature(name, ext, desc)


_ZIP = _sig("ZIP", ".zip", "ZIP archive")

# Order matters: specific brands/containers are checked before the generic
# fallbacks that would otherwise swallow them (QuickTime before MP4,
# RIFF/WAVE before a generic RIFF, ZIP refined into Office/ODF below).
FORMATS: tuple[FormatDef, ...] = (
    FormatDef(_sig("WebP", ".webp", "WebP image (RIFF container)"), (((0, b"RIFF"), (8, b"WEBP")),)),
    FormatDef(_sig("WAV", ".wav", "WAV audio (RIFF container)"), (((0, b"RIFF"), (8, b"WAVE")),)),
    FormatDef(_sig("AVI", ".avi", "AVI video (RIFF container)"), (((0, b"RIFF"), (8, b"AVI ")),)),
    FormatDef(_sig("QuickTime", ".mov", "QuickTime movie"), (((4, b"ftyp"), (8, b"qt  ")),)),
    FormatDef(_sig("MP4", ".mp4", "MP4 media (ftyp box)"), (((4, b"ftyp"),),)),
    FormatDef(_sig("JPEG", ".jpg", "JPEG image"), (((0, b"\xff\xd8\xff"),),)),
    FormatDef(_sig("PNG", ".png", "PNG image"), (((0, b"\x89PNG\r\n\x1a\n"),),)),
    FormatDef(_sig("GIF", ".gif", "GIF image"), (((0, b"GIF87a"),), ((0, b"GIF89a"),))),
    FormatDef(_sig("BMP", ".bmp", "BMP image"), (((0, b"BM"),),)),
    FormatDef(_sig("TIFF", ".tiff", "TIFF image"), (((0, b"II*\x00"),), ((0, b"MM\x00*"),))),
    FormatDef(_sig("ICO", ".ico", "Windows icon"), (((0, b"\x00\x00\x01\x00"),),)),
    FormatDef(_sig("PDF", ".pdf", "PDF document"), (((0, b"%PDF"),),)),
    FormatDef(_sig("FLAC", ".flac", "FLAC audio"), (((0, b"fLaC"),),)),
    FormatDef(_sig("OGG", ".ogg", "Ogg container (audio/video)"), (((0, b"OggS"),),)),
    FormatDef(_sig("MP3", ".mp3", "MP3 audio"), (((0, b"ID3"),), ((0, b"\xff\xfb"),), ((0, b"\xff\xf3"),), ((0, b"\xff\xf2"),))),
    FormatDef(_sig("ASF/WMV", ".wmv", "ASF media (WMV/WMA)"), (((0, b"\x30\x26\xb2\x75\x8e\x66\xcf\x11"),),)),
    FormatDef(_sig("GZIP", ".gz", "GZIP archive"), (((0, b"\x1f\x8b"),),)),
    FormatDef(_sig("RAR", ".rar", "RAR archive"), (((0, b"Rar!\x1a\x07\x00"),), ((0, b"Rar!\x1a\x07\x01"),))),
    FormatDef(_sig("7-Zip", ".7z", "7-Zip archive"), (((0, b"7z\xbc\xaf\x27\x1c"),),)),
    FormatDef(_ZIP, (((0, b"PK\x03\x04"),), ((0, b"PK\x05\x06"),), ((0, b"PK\x07\x08"),))),
    FormatDef(_sig("PE executable", ".exe", "Windows executable"), (((0, b"MZ"),),)),
    FormatDef(_sig("ELF", ".elf", "ELF binary"), (((0, b"\x7fELF"),),)),
    FormatDef(_sig("SQLite", ".db", "SQLite database"), (((0, b"SQLite format 3\x00"),),)),
)

# ZIP-based formats refined by scanning the first bytes for their markers.
_ZIP_MARKERS: tuple[tuple[bytes, Signature], ...] = (
    (b"word/", _sig("DOCX", ".docx", "Word document (ZIP-based)")),
    (b"xl/", _sig("XLSX", ".xlsx", "Excel workbook (ZIP-based)")),
    (b"ppt/", _sig("PPTX", ".pptx", "PowerPoint presentation (ZIP-based)")),
    (b"[Content_Types].xml", _sig("Office document", ".docx", "Office Open XML document (ZIP-based)")),
    (b"mimetype", _sig("ODF document", ".odt", "OpenDocument file (ZIP-based)")),
)


def _variant_matches(header: bytes, variant: Variant) -> bool:
    return all(header[offset : offset + len(magic)] == magic for offset, magic in variant)


def _detect_zip_refined(header: bytes) -> Signature:
    for marker, signature in _ZIP_MARKERS:
        if marker in header:
            return signature
    return _ZIP


def _match_signature(header: bytes) -> Signature | None:
    for definition in FORMATS:
        if any(_variant_matches(header, variant) for variant in definition.variants):
            if definition.signature is _ZIP:
                return _ZIP
            return definition.signature
    # MP3 frame sync without an ID3 header: first byte 0xFF, top 3 bits of the
    # second byte set.
    if header[0] == 0xFF and len(header) > 1 and (header[1] & 0xE0) == 0xE0:
        return _sig("MP3", ".mp3", "MP3 audio")
    return None


def detect_format(path: str | Path) -> Signature | None:
    """Return the detected content format, or ``None`` when evidence is unclear."""
    with Path(path).open("rb") as handle:
        header = handle.read(SIGNATURE_READ_SIZE)
        if not header:
            return None
        signature = _match_signature(header)
        if signature is not _ZIP:
            return signature
        # A ZIP container matched: scan a wider window for brand markers so the
        # refinement is not limited to the first SIGNATURE_READ_SIZE bytes.
        # The central directory at the end of the archive lists every entry
        # name in plain text, so the tail is scanned too — markers then stay
        # findable even when the first entry is larger than the head window.
        handle.seek(0)
        head = handle.read(ZIP_REFINEMENT_READ_SIZE)
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        window = head
        if size > ZIP_REFINEMENT_READ_SIZE:
            handle.seek(size - ZIP_REFINEMENT_READ_SIZE)
            window = head + handle.read(ZIP_REFINEMENT_READ_SIZE)
        return _detect_zip_refined(window)
