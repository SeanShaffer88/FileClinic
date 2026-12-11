"""Turn a signature check into a diagnosis.

Evidence-first: a mismatch is only claimed when the extension implies one
format and the content signature proves another. Anything else is reported
as "not enough evidence".
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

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
    ".pdf": "PDF",
    ".mp3": "MP3",
    ".flac": "FLAC",
    ".ogg": "OGG",
    ".wav": "WAV",
    ".avi": "AVI",
    ".mp4": "MP4",
    ".m4a": "MP4",
    ".mov": "QuickTime",
    ".wmv": "ASF/WMV",
    ".wma": "ASF/WMV",
    ".gz": "GZIP",
    ".zip": "ZIP",
    ".rar": "RAR",
    ".7z": "7-Zip",
    ".docx": "DOCX",
    ".xlsx": "XLSX",
    ".pptx": "PPTX",
    ".odt": "ODF document",
    ".exe": "PE executable",
    ".dll": "PE executable",
    ".db": "SQLite",
    ".sqlite": "SQLite",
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


def diagnose(path: str | Path) -> Diagnosis:
    path = Path(path)
    actual = detect_format(path)
    expected = expected_format_for(path.suffix)
    file_size = path.stat().st_size
    sha256 = sha256_of(path)

    if actual is None:
        return Diagnosis(
            verdict=Verdict.NOT_ENOUGH_EVIDENCE,
            file_name=path.name,
            expected_format=expected,
            actual_format=None,
            message="Not enough evidence. Cannot diagnose.",
            safe_action=None,
            file_size=file_size,
            sha256=sha256,
        )

    if expected is not None and expected != actual.format_name:
        return Diagnosis(
            verdict=Verdict.MISMATCH,
            file_name=path.name,
            expected_format=expected,
            actual_format=actual,
            message=(
                f"File is named {path.name} but contents are {actual.format_name}. "
                f"Windows expects {expected}."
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
        message=f"File is named {path.name} and contents are {actual.format_name}. No mismatch detected.",
        safe_action=None,
        file_size=file_size,
        sha256=sha256,
    )
