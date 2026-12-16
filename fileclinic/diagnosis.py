"""Turn a signature check into a diagnosis.

Evidence-first: a mismatch is only claimed when the extension implies one
format and the content signature proves another. Anything else is reported
as "not enough evidence".
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from .integrity import check_integrity
from .safe_copy import sha256_of
from .signatures import Signature, detect_format

_EXTENSION_TO_FORMAT = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".jpe": "JPEG",
    ".png": "PNG",
    ".gif": "GIF",
    ".webp": "WebP",
    ".bmp": "BMP",
    ".tif": "TIFF",
    ".tiff": "TIFF",
    ".ico": "ICO",
    ".svg": "SVG",
    ".pdf": "PDF",
    ".rtf": "RTF document",
    ".mp3": "MP3",
    ".flac": "FLAC",
    ".ogg": "OGG",
    ".wav": "WAV",
    ".m4a": "M4A",
    ".m4b": "M4B",
    ".avi": "AVI",
    ".mp4": "MP4",
    ".mov": "QuickTime",
    ".mkv": "MKV",
    ".webm": "WebM",
    ".heic": "HEIC",
    ".heif": "HEIF",
    ".avif": "AVIF",
    ".wmv": "ASF/WMV",
    ".wma": "ASF/WMV",
    ".gz": "GZIP",
    ".bz2": "BZ2 archive",
    ".xz": "XZ archive",
    ".tar": "TAR archive",
    ".zip": "ZIP",
    ".rar": "RAR",
    ".7z": "7-Zip",
    ".docx": "DOCX",
    ".xlsx": "XLSX",
    ".pptx": "PPTX",
    ".doc": "Word 97-2003 document",
    ".xls": "Excel 97-2003 workbook",
    ".ppt": "PowerPoint 97-2003 presentation",
    ".odt": "ODF document",
    ".ods": "OpenDocument spreadsheet",
    ".odp": "OpenDocument presentation",
    ".exe": "PE executable",
    ".dll": "PE executable",
    ".wasm": "WebAssembly",
    ".iso": "ISO-9660 image",
    ".db": "SQLite",
    ".sqlite": "SQLite",
}

# Same container family: an extension expecting one does not mismatch
# content proving the other (.m4a audio routinely carries an MP4 brand;
# .m4b audiobooks are the same ISO BMFF containers).
_COMPATIBLE_FORMATS = {
    frozenset({"M4A", "MP4"}),
    frozenset({"M4B", "MP4"}),
    frozenset({"M4A", "M4B"}),
}


class Verdict(Enum):
    MISMATCH = "mismatch"
    MATCH = "match"
    NOT_ENOUGH_EVIDENCE = "not_enough_evidence"


@dataclass(frozen=True)
class Diagnosis:
    verdict: Verdict
    file_name: str
    expected_format: str | None
    actual_format: Signature | None
    message: str
    safe_action: str | None  # None when there is nothing safe to offer
    file_size: int
    sha256: str


def expected_format_for(extension: str) -> str | None:
    return _EXTENSION_TO_FORMAT.get(extension.lower())


def _with_warnings(message: str, warnings: tuple[str, ...]) -> str:
    if not warnings:
        return message
    return message + "\n" + "\n".join(f"Warning: {note}" for note in warnings)


def diagnose(path: str | Path) -> Diagnosis:
    path = Path(path)
    actual = detect_format(path)
    expected = expected_format_for(path.suffix)
    file_size = path.stat().st_size
    sha256 = sha256_of(path)
    # Structural damage never changes the verdict; it is reported as
    # warnings alongside it (evidence-first: only proven problems note).
    warnings = check_integrity(path, actual) if actual is not None else ()

    if actual is None:
        return Diagnosis(
            verdict=Verdict.NOT_ENOUGH_EVIDENCE,
            file_name=path.name,
            expected_format=expected,
            actual_format=None,
            message=_with_warnings("Not enough evidence. Cannot diagnose.", warnings),
            safe_action=None,
            file_size=file_size,
            sha256=sha256,
        )

    if expected is None:
        # Known content, but nothing to compare it against: a mismatch cannot
        # be claimed (and a match must not be invented either).
        if path.suffix:
            detail = f"the extension {path.suffix} is not recognized"
        else:
            detail = "the file has no extension"
        return Diagnosis(
            verdict=Verdict.NOT_ENOUGH_EVIDENCE,
            file_name=path.name,
            expected_format=None,
            actual_format=actual,
            message=_with_warnings(
                f"Not enough evidence. Contents are {actual.format_name} "
                f"but {detail}. Cannot diagnose.",
                warnings,
            ),
            safe_action=None,
            file_size=file_size,
            sha256=sha256,
        )

    if expected != actual.format_name and frozenset((expected, actual.format_name)) not in _COMPATIBLE_FORMATS:
        return Diagnosis(
            verdict=Verdict.MISMATCH,
            file_name=path.name,
            expected_format=expected,
            actual_format=actual,
            message=_with_warnings(
                f"File is named {path.name} but contents are {actual.format_name}. "
                f"Windows expects {expected}.",
                warnings,
            ),
            safe_action=f"Save a {actual.format_name} copy",
            file_size=file_size,
            sha256=sha256,
        )

    return Diagnosis(
        verdict=Verdict.MATCH,
        file_name=path.name,
        expected_format=expected,
        actual_format=actual,
        message=_with_warnings(
            f"File is named {path.name} and contents are {actual.format_name}. No mismatch detected.",
            warnings,
        ),
        safe_action=None,
        file_size=file_size,
        sha256=sha256,
    )
