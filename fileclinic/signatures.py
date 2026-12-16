"""Magic-number (file signature) detection.

Reads only the first bytes of a file and reports what the content actually
is. Detection is evidence-first: if no known signature matches, the result
is ``None`` and callers must say "not enough evidence" rather than guess.
Short or ambiguous markers (a bare ``BM``, a bare ``MZ``, a ZIP substring)
are only trusted when corroborating structure is present.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

# Large enough for fixed binary magics that live past offset 128 (TAR's
# "ustar" sits at offset 257).
SIGNATURE_READ_SIZE = 512
# ZIP brand markers ("word/", the ODF mimetype content, ...) can sit far
# past the header: refine ZIP matches against a 64 KB head window plus the
# central directory at the end of the file.
ZIP_REFINEMENT_READ_SIZE = 64 * 1024
# OLE stream names (UTF-16LE) live in the compound-file directory, which can
# sit deep into the file.
OLE_MARKER_READ_SIZE = 256 * 1024
# An SVG prolog (xml declaration, doctype, comments) may extend past the
# binary header window.
TEXT_SNIFF_SIZE = 4096
# ISO 9660 puts its primary volume descriptor at 32 KiB + 1.
ISO_DESCRIPTOR_OFFSET = 32768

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


def _utf16_le(text: str) -> bytes:
    return text.encode("utf-16-le")


# Sentinels: recognised in the main scan, refined with a wider read below.
_ZIP = _sig("ZIP", ".zip", "ZIP archive")
_EBML = _sig("EBML", "", "")  # -> WebM / Matroska, or None when unclear
_OLE = _sig("OLE", "", "")  # -> Word / Excel / PowerPoint, or None when unclear

_DOCX = _sig("DOCX", ".docx", "Word document (ZIP-based)")
_XLSX = _sig("XLSX", ".xlsx", "Excel workbook (ZIP-based)")
_PPTX = _sig("PPTX", ".pptx", "PowerPoint presentation (ZIP-based)")
_OFFICE = _sig("Office document", ".docx", "Office Open XML document (ZIP-based)")
_ODF = _sig("ODF document", ".odt", "OpenDocument file (ZIP-based)")
_ODS = _sig("OpenDocument spreadsheet", ".ods", "OpenDocument spreadsheet (ZIP-based)")
_ODP = _sig("OpenDocument presentation", ".odp", "OpenDocument presentation (ZIP-based)")

_WORD_OLE = _sig("Word 97-2003 document", ".doc", "Word 97-2003 document (OLE compound file)")
_EXCEL_OLE = _sig("Excel 97-2003 workbook", ".xls", "Excel 97-2003 workbook (OLE compound file)")
_PPT_OLE = _sig("PowerPoint 97-2003 presentation", ".ppt", "PowerPoint 97-2003 presentation (OLE compound file)")

# Order matters: specific brands/containers are checked before the generic
# fallbacks that would otherwise swallow them (RIFF/WAVE before a generic
# RIFF, ZIP refined into Office/ODF below, ftyp brands classified in
# _detect_ftyp, MZ verified against a real PE header).
# "BM" and "MZ" alone are far too weak — plain text starts with them — so
# BMP carries a DIB header size check and PE is verified via e_lfanew.
_DIB_HEADER_SIZES = (12, 16, 40, 52, 56, 64, 108, 124)
FORMATS: tuple[FormatDef, ...] = (
    FormatDef(_sig("WebP", ".webp", "WebP image (RIFF container)"), (((0, b"RIFF"), (8, b"WEBP")),)),
    FormatDef(_sig("WAV", ".wav", "WAV audio (RIFF container)"), (((0, b"RIFF"), (8, b"WAVE")),)),
    FormatDef(_sig("AVI", ".avi", "AVI video (RIFF container)"), (((0, b"RIFF"), (8, b"AVI ")),)),
    FormatDef(_sig("JPEG", ".jpg", "JPEG image"), (((0, b"\xff\xd8\xff"),),)),
    FormatDef(_sig("PNG", ".png", "PNG image"), (((0, b"\x89PNG\r\n\x1a\n"),),)),
    FormatDef(_sig("GIF", ".gif", "GIF image"), (((0, b"GIF87a"),), ((0, b"GIF89a"),))),
    FormatDef(
        _sig("BMP", ".bmp", "BMP image"),
        tuple(((0, b"BM"), (14, size.to_bytes(4, "little"))) for size in _DIB_HEADER_SIZES),
    ),
    FormatDef(_sig("TIFF", ".tiff", "TIFF image"), (((0, b"II*\x00"),), ((0, b"MM\x00*"),))),
    FormatDef(_sig("ICO", ".ico", "Windows icon"), (((0, b"\x00\x00\x01\x00"),),)),
    FormatDef(_sig("PDF", ".pdf", "PDF document"), (((0, b"%PDF"),),)),
    FormatDef(_sig("RTF", ".rtf", "RTF document"), (((0, b"{\\rtf"),),)),
    FormatDef(_sig("FLAC", ".flac", "FLAC audio"), (((0, b"fLaC"),),)),
    FormatDef(_sig("OGG", ".ogg", "Ogg container (audio/video)"), (((0, b"OggS"),),)),
    FormatDef(
        _sig("MP3", ".mp3", "MP3 audio"),
        (((0, b"ID3"),), ((0, b"\xff\xfb"),), ((0, b"\xff\xf3"),), ((0, b"\xff\xf2"),)),
    ),
    FormatDef(_sig("ASF/WMV", ".wmv", "ASF media (WMV/WMA)"), (((0, b"\x30\x26\xb2\x75\x8e\x66\xcf\x11"),),)),
    FormatDef(_sig("WebAssembly", ".wasm", "WebAssembly module"), (((0, b"\x00asm"), (4, b"\x01\x00\x00")),)),
    FormatDef(_sig("GZIP", ".gz", "GZIP archive"), (((0, b"\x1f\x8b"),),)),
    FormatDef(
        _sig("BZ2 archive", ".bz2", "BZIP2 archive"),
        tuple(((0, f"BZh{digit}".encode()),) for digit in "123456789"),
    ),
    FormatDef(_sig("XZ archive", ".xz", "XZ archive"), (((0, b"\xfd7zXZ\x00"),),)),
    FormatDef(_sig("RAR", ".rar", "RAR archive"), (((0, b"Rar!\x1a\x07\x00"),), ((0, b"Rar!\x1a\x07\x01"),))),
    FormatDef(_sig("7-Zip", ".7z", "7-Zip archive"), (((0, b"7z\xbc\xaf\x27\x1c"),),)),
    FormatDef(_ZIP, (((0, b"PK\x03\x04"),), ((0, b"PK\x05\x06"),), ((0, b"PK\x07\x08"),))),
    FormatDef(_EBML, (((0, b"\x1a\x45\xdf\xa3"),),)),  # WebM or Matroska, refined below
    FormatDef(_OLE, (((0, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"),),)),  # Word/Excel/PPT, refined below
    FormatDef(_sig("ELF", ".elf", "ELF binary"), (((0, b"\x7fELF"),),)),
    FormatDef(_sig("SQLite", ".db", "SQLite database"), (((0, b"SQLite format 3\x00"),),)),
    # POSIX ("ustar\\0") and GNU ("ustar ") tar magic; pre-1988 tars carry no
    # magic at all and stay "not enough evidence".
    FormatDef(_sig("TAR archive", ".tar", "TAR archive"), (((257, b"ustar\x00"),), ((257, b"ustar "),))),
)

# Fallback ZIP refinement: substring heuristics used only when no central
# directory can be read (truncated or crafted archives).
_ZIP_MARKERS: tuple[tuple[bytes, Signature], ...] = (
    (b"word/", _DOCX),
    (b"xl/", _XLSX),
    (b"ppt/", _PPTX),
    (b"[Content_Types].xml", _OFFICE),
    (b"mimetype", _ODF),
)

# ODF declares its exact type inside the stored root "mimetype" entry; the
# content string is only trusted when that entry exists.
_ODF_MARKERS: tuple[tuple[bytes, Signature], ...] = (
    (b"application/vnd.oasis.opendocument.spreadsheet", _ODS),
    (b"application/vnd.oasis.opendocument.presentation", _ODP),
    (b"application/vnd.oasis.opendocument.text", _ODF),
)

# OLE stream names live in the compound-file directory as UTF-16LE strings.
# Order is evidence-weighted: "WordDocument" (camelCase) is far less likely
# to occur in document prose than "Workbook"/"Book".
_OLE_MARKERS: tuple[tuple[bytes, Signature], ...] = (
    (_utf16_le("WordDocument"), _WORD_OLE),
    (_utf16_le("PowerPoint Document"), _PPT_OLE),
    (_utf16_le("Workbook"), _EXCEL_OLE),
    (_utf16_le("Book"), _EXCEL_OLE),  # legacy BIFF5 stream name
)

# An SVG root element may sit behind an xml declaration, doctype, and
# comments — but it must still be the root element of the file.
_SVG_RE = re.compile(
    rb"^(?:\xef\xbb\xbf)?[ \t\r\n]*"
    rb"(?:<\?xml[\s\S]*?\?>[ \t\r\n]*)?"
    rb"(?:<!DOCTYPE[\s\S]*?>[ \t\r\n]*)?"
    rb"(?:<!--[\s\S]*?-->[ \t\r\n]*)*"
    rb"<svg(?:[ \t\r\n>]|$)"
)


def _variant_matches(header: bytes, variant: Variant) -> bool:
    return all(header[offset : offset + len(magic)] == magic for offset, magic in variant)


def _match_signature(header: bytes) -> Signature | None:
    for definition in FORMATS:
        if any(_variant_matches(header, variant) for variant in definition.variants):
            return definition.signature
    # MP3 frame sync without an ID3 header: first byte 0xFF, top 3 bits of the
    # second byte set.
    if header[0] == 0xFF and len(header) > 1 and (header[1] & 0xE0) == 0xE0:
        return _sig("MP3", ".mp3", "MP3 audio")
    return None


def _central_directory_names(handle, tail: bytes, file_size: int) -> list[str] | None:
    """Parse entry names from the ZIP central directory.

    Returns ``None`` when no trustworthy central directory exists (no EOCD,
    zip64 fields, truncation) so callers can degrade to substring sniffing.
    """
    eocd = tail.rfind(b"PK\x05\x06")
    if eocd < 0 or eocd + 22 > len(tail):
        return None
    comment_length = int.from_bytes(tail[eocd + 20 : eocd + 22], "little")
    if eocd + 22 + comment_length != len(tail):
        return None  # not actually the end of the file
    cd_size = int.from_bytes(tail[eocd + 12 : eocd + 16], "little")
    cd_offset = int.from_bytes(tail[eocd + 16 : eocd + 20], "little")
    if cd_offset > file_size or cd_offset + cd_size > file_size:
        return None  # zip64 or truncated
    handle.seek(cd_offset)
    # Cap the read: brand markers live near the start of the central directory.
    directory = handle.read(min(cd_size, 1024 * 1024))
    names: list[str] = []
    offset = 0
    while offset + 46 <= len(directory) and directory[offset : offset + 4] == b"PK\x01\x02":
        name_length = int.from_bytes(directory[offset + 28 : offset + 30], "little")
        extra_length = int.from_bytes(directory[offset + 30 : offset + 32], "little")
        cd_comment_length = int.from_bytes(directory[offset + 32 : offset + 34], "little")
        raw_name = directory[offset + 46 : offset + 46 + name_length]
        if len(raw_name) != name_length:
            break
        names.append(raw_name.decode("utf-8", errors="replace"))
        offset += 46 + name_length + extra_length + cd_comment_length
    return names


def _detect_zip_refined(window: bytes, entry_names: list[str] | None) -> Signature:
    if entry_names is not None:
        # Match brand markers against real entry names, never raw substrings:
        # a zip holding "myword/notes.txt" must stay a plain ZIP.
        if any(name.startswith("word/") for name in entry_names):
            return _DOCX
        if any(name.startswith("xl/") for name in entry_names):
            return _XLSX
        if any(name.startswith("ppt/") for name in entry_names):
            return _PPTX
        if any(name == "[Content_Types].xml" for name in entry_names):
            return _OFFICE
        if any(name == "mimetype" for name in entry_names):
            for marker, signature in _ODF_MARKERS:
                if marker in window:
                    return signature
            return _ODF
        return _ZIP
    # No readable central directory: degrade to substring sniffing.
    for marker, signature in _ZIP_MARKERS:
        if marker in window:
            return signature
    return _ZIP


def _refine_zip(handle) -> Signature:
    handle.seek(0, os.SEEK_END)
    file_size = handle.tell()
    handle.seek(0)
    head = handle.read(ZIP_REFINEMENT_READ_SIZE)
    if file_size > ZIP_REFINEMENT_READ_SIZE:
        handle.seek(file_size - ZIP_REFINEMENT_READ_SIZE)
        tail = handle.read(ZIP_REFINEMENT_READ_SIZE)
        window = head + tail
    else:
        tail = head
        window = head
    entry_names = _central_directory_names(handle, tail, file_size)
    return _detect_zip_refined(window, entry_names)


def _refine_ebml(header: bytes) -> Signature | None:
    # The mandatory DocType element sits in the EBML header, at the very
    # start of the file.
    head = header[:256]
    if b"webm" in head:
        return _sig("WebM", ".webm", "WebM video (EBML container)")
    if b"matroska" in head:
        return _sig("MKV", ".mkv", "Matroska video (EBML container)")
    return None  # EBML but no recognised doctype: not enough evidence


def _refine_ole(handle) -> Signature | None:
    handle.seek(0)
    window = handle.read(OLE_MARKER_READ_SIZE)
    for marker, signature in _OLE_MARKERS:
        if marker in window:
            return signature
    return None  # OLE container but no stream name evidence: not enough evidence


def _detect_pe(handle, header: bytes) -> Signature | None:
    """Verify an MZ file really carries a PE header before claiming .exe."""
    if len(header) < 0x40:
        return None
    pe_offset = int.from_bytes(header[0x3C:0x40], "little")
    if pe_offset < 0x40:
        return None
    if pe_offset + 4 <= len(header):
        marker = header[pe_offset : pe_offset + 4]
    else:
        handle.seek(pe_offset)
        marker = handle.read(4)
    if marker == b"PE\x00\x00":
        return _sig("PE executable", ".exe", "Windows executable")
    return None


def _detect_ftyp(header: bytes) -> Signature | None:
    """Classify an ISO BMFF file by its ftyp brands.

    A bare ``ftyp`` match used to mean MP4, which swallowed HEIC, AVIF and
    M4A files. Brands: major brand at offset 8, compatible brands from 16.
    """
    if len(header) < 12:
        return None  # ftyp box too truncated to read a brand
    box_size = int.from_bytes(header[0:4], "big")
    end = len(header) if box_size < 16 else min(box_size, len(header))
    brands = [header[8:12]]
    if end > 16:
        brands.extend(header[i : i + 4] for i in range(16, end - 3, 4))
    if b"qt  " in brands:
        return _sig("QuickTime", ".mov", "QuickTime movie")
    if b"avif" in brands or b"avis" in brands:
        return _sig("AVIF", ".avif", "AVIF image (HEIF/ISO BMFF)")
    if any(brand in brands for brand in (b"heic", b"heix", b"hevc", b"hevx")):
        return _sig("HEIC", ".heic", "HEIC image (ISO BMFF)")
    if b"m4a " in brands or b"M4A " in brands:
        return _sig("M4A", ".m4a", "M4A audio (ISO BMFF)")
    if b"m4b " in brands or b"M4B " in brands:
        return _sig("M4B", ".m4b", "M4B audiobook (ISO BMFF)")
    if b"mif1" in brands or b"msf1" in brands:
        return _sig("HEIF", ".heif", "HEIF image (ISO BMFF)")
    return _sig("MP4", ".mp4", "MP4 media (ftyp box)")


def _detect_svg(data: bytes) -> Signature | None:
    if _SVG_RE.match(data):
        return _sig("SVG", ".svg", "SVG vector image")
    return None


def detect_format(path: str | Path) -> Signature | None:
    """Return the detected content format, or ``None`` when evidence is unclear."""
    with Path(path).open("rb") as handle:
        header = handle.read(SIGNATURE_READ_SIZE)
        if not header:
            return None
        signature = _match_signature(header)
        if signature is _ZIP:
            return _refine_zip(handle)
        if signature is _EBML:
            return _refine_ebml(header)
        if signature is _OLE:
            return _refine_ole(handle)
        if signature is not None:
            return signature
        # "MZ" is two bytes that appear in plain text; require a real PE
        # header before claiming an executable.
        if header[:2] == b"MZ":
            return _detect_pe(handle, header)
        # A generic ftyp -> MP4 fallback would swallow HEIC/AVIF/M4A; the
        # RIFF guard keeps large RIFF containers out of the brand classifier.
        if header[:4] != b"RIFF" and header[4:8] == b"ftyp":
            return _detect_ftyp(header)
        # SVG: the root element can sit behind an xml prolog/doctype/comments.
        handle.seek(0)
        svg = _detect_svg(handle.read(TEXT_SNIFF_SIZE))
        if svg is not None:
            return svg
        # ISO 9660: primary volume descriptor at 32 KiB + 1.
        handle.seek(ISO_DESCRIPTOR_OFFSET)
        if handle.read(6) == b"\x01CD001":
            return _sig("ISO-9660 image", ".iso", "ISO-9660 disc image")
        return None
