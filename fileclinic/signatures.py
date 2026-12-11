"""Magic-number (file signature) detection.

Reads only the first bytes of a file and reports what the content actually
is. Detection is evidence-first: if no known signature matches, the result
is ``None`` and callers must say "not enough evidence" rather than guess.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

SIGNATURE_READ_SIZE = 32


@dataclass(frozen=True)
class Signature:
    format_name: str
    extension: str
    description: str


KNOWN_FORMATS: tuple[Signature, ...] = (
    Signature("WebP", ".webp", "WebP image (RIFF container)"),
    Signature("JPEG", ".jpg", "JPEG image"),
    Signature("PNG", ".png", "PNG image"),
    Signature("GIF", ".gif", "GIF image"),
    Signature("PDF", ".pdf", "PDF document"),
    Signature("BMP", ".bmp", "BMP image"),
    Signature("ZIP", ".zip", "ZIP archive"),
)


def _matches(header: bytes, magic: bytes, offset: int) -> bool:
    return header[offset : offset + len(magic)] == magic


def detect_format(path: str | Path) -> Signature | None:
    """Return the detected content format, or ``None`` when evidence is unclear."""
    with Path(path).open("rb") as handle:
        data = handle.read(SIGNATURE_READ_SIZE)
    if len(data) >= 12 and _matches(data, b"RIFF", 0) and _matches(data, b"WEBP", 8):
        return KNOWN_FORMATS[0]
    if _matches(data, b"\xff\xd8\xff", 0):
        return KNOWN_FORMATS[1]
    if _matches(data, b"\x89PNG\r\n\x1a\n", 0):
        return KNOWN_FORMATS[2]
    if _matches(data, b"GIF87a", 0) or _matches(data, b"GIF89a", 0):
        return KNOWN_FORMATS[3]
    if _matches(data, b"%PDF", 0):
        return KNOWN_FORMATS[4]
    if _matches(data, b"BM", 0):
        return KNOWN_FORMATS[5]
    if _matches(data, b"PK\x03\x04", 0):
        return KNOWN_FORMATS[6]
    return None
