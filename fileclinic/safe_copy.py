"""Safe, verified, reversible copy actions.

Rules:
- The original file is never modified.
- The destination is proposed before anything is written.
- An existing file is never overwritten; a `` (n)`` suffix is appended.
- The copy is byte-for-byte and verified with SHA-256 before success is
  reported.
"""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass
from pathlib import Path

CHUNK_SIZE = 1024 * 1024


@dataclass(frozen=True)
class CopyResult:
    source: Path
    destination: Path
    sha256: str
    verified: bool
    bytes_copied: int


def sha256_of(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def propose_destination(source: str | Path, new_extension: str) -> Path:
    """Propose a destination next to the source that does not exist yet.

    ``photo.jpg`` -> ``photo.webp``; if that exists -> ``photo (1).webp``,
    then ``photo (2).webp``, and so on. Never returns a path that exists.
    """
    source = Path(source)
    if not new_extension.startswith("."):
        new_extension = "." + new_extension
    candidate = source.with_suffix(new_extension)
    counter = 1
    while candidate.exists():
        candidate = source.with_name(f"{source.stem} ({counter}){new_extension}")
        counter += 1
    return candidate


def save_copy(source: str | Path, destination: str | Path | None = None, new_extension: str = ".webp") -> CopyResult:
    """Copy ``source`` byte-for-byte to ``destination`` and verify by SHA-256.

    The destination is created exclusively: if it somehow appears between
    proposal and write, ``FileExistsError`` is raised instead of overwriting.
    """
    source = Path(source)
    if destination is None:
        destination = propose_destination(source, new_extension)
    destination = Path(destination)

    if destination.resolve() == source.resolve():
        raise ValueError("Destination must differ from the source; the original is never modified.")
    if destination.exists():
        raise FileExistsError(f"Refusing to overwrite existing file: {destination}")

    original_hash = sha256_of(source)
    with source.open("rb") as src, destination.open("xb") as dst:
        shutil.copyfileobj(src, dst, CHUNK_SIZE)

    copy_hash = sha256_of(destination)
    verified = copy_hash == original_hash
    if not verified:
        destination.unlink(missing_ok=True)
        raise OSError(f"Copy verification failed; partial copy removed: {destination}")

    return CopyResult(
        source=source,
        destination=destination,
        sha256=original_hash,
        verified=True,
        bytes_copied=destination.stat().st_size,
    )
