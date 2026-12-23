# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.5.0] - 2026-12-16

### Added

- **Integrity checks extended to archives and media containers**: 7z
  (start-header and header CRC-32s plus bounds), RAR v4/v5 (the block
  chain must end on an end-of-archive block exactly at EOF), Ogg (page
  walk with per-page CRC-32), ASF/WMV (top-level object bounds), and
  RIFF (declared-size bounds plus chunk walk for WAV/WebP/AVI).
- Regression test: an auto-destination copy lands on `photo (1).webp`
  when `photo.webp` already exists — the existing file and the original
  are never touched.

### Changed

-

### Deprecated

-

### Removed

-

### Fixed

- WebP/WAV test fixtures and the Windows build smoke test declared a
  RIFF size larger than the actual payload; the size fields now match
  the bytes (the new RIFF check would — correctly — have flagged them).

### Security

-

## [0.4.0] - 2026-12-16

### Added

- **Structural integrity checks** (damage detection): `diagnose()` now
  reports warnings when a file's own structure proves a problem —
  missing PNG `IEND`, JPEG `FFD9` end marker, GIF trailer, or PDF
  `%%EOF`; a missing or inconsistent ZIP central directory; ISO BMFF
  boxes running past the end of the file (MP4/QuickTime/M4A/M4B/
  HEIC/HEIF/AVIF); and invalid TAR headers or missing end-of-archive
  marker. Verdicts are unchanged — a warning explains why a file may
  not open even when its extension matches.
- **Lint gate**: `ruff check` + `ruff format --check` now run as a CI
  job (`pyproject.toml` carries the ruff configuration), so unformatted
  or unlinted code fails the build.
- Regression test suite `tests/test_regressions.py` covering signature
  precedence (WebP vs RIFF family, QuickTime vs MP4, MP3 frame sync vs
  JPEG) and the CLI guarantees end to end.

### Changed

-

### Deprecated

-

### Removed

-

### Fixed

- GUI worker error paths: an exception raised by `diagnose()` or
  `save_copy()` on a background thread now reaches the error dialog
  instead of crashing the callback with `NameError` (the deferred lambda
  referenced an unbound `exc`).

### Security

-

## [0.3.0] - 2026-12-16

### Added

- CLI `--version` flag.
- M4B (`.m4b`) audiobook support: ftyp `m4b` brand detection, extension
  mapping, and M4A/M4B/MP4 container-family compatibility.
- Subprocess-level CLI integration tests (real `python -m fileclinic`
  runs covering exit codes, closed stdin, and the end-to-end verified
  copy) plus a POSIX read-only-destination test.
- Dependabot configuration for GitHub Actions and pip dependencies.

### Changed

- The GUI shows "Diagnosing…" while a file is being hashed and reports
  read errors in the text area as well as a dialog.
- Passing or dropping a folder now answers "is a folder, not a file"
  instead of "no such file" (CLI and GUI).

### Deprecated

-

### Removed

-

### Fixed

-

### Security

-

## [0.2.0] - 2026-12-16

### Added

- First release: P0 hardening, P1 correctness fixes, P2 coverage, and the
  release pipeline itself.
- **Format coverage:** SVG, HEIC/HEIF/AVIF (ISO BMFF ftyp brands), MKV/WebM
  (EBML DocType), TAR, BZIP2, XZ, RTF, WebAssembly, ISO-9660, ODS/ODP
  (OpenDocument subtypes), and legacy OLE Word/Excel/PowerPoint 97-2003
  (`.doc`/`.xls`/`.ppt`).
- **M4A support:** `.m4a` now maps to M4A (not "MP4"), ftyp `m4a`/`M4A `
  brands are detected as M4A, and M4A/MP4 are treated as the same container
  family so audio files are not flagged as mismatches.
- GitHub Actions CI: unit tests on Ubuntu and Windows across Python
  3.10–3.12, a byte-compile step, and a Windows job that builds the
  PyInstaller executable and smoke-tests it.
- Release pipeline: pushing a `v*` tag runs the suite, builds and
  smoke-tests the Windows executable, and publishes a GitHub release with
  the zip attached (see `RELEASING.md`).
- MIT license (`LICENSE`) and this changelog.

### Changed

- **Evidence-first verdicts (P1):** a file whose extension is not
  recognized — or missing entirely — no longer reports
  "No mismatch detected" when the content is known; it reports
  "Not enough evidence" instead.
- **Verified copy extension (P1):** `save_copy()` without an explicit
  extension now derives it from the detected content format instead of
  always proposing `.webp`; undetectable content raises `ValueError`
  rather than guessing.
- **ZIP refinement (P1):** brand markers (`word/`, `xl/`, …) are matched
  against real central-directory entry names instead of raw substrings, and
  ODF types come from the stored `mimetype` entry content. The refinement
  window is now a 64 KB head plus the central directory at the end of the
  file, so long first entries no longer hide markers.
- **GUI responsiveness (P2):** diagnosis and verified copy run on worker
  threads; results are dispatched back to the Tk main thread, with stale
  results discarded when a newer file is dropped.
- **Build hygiene (P2):** the version is single-sourced from
  `fileclinic/__init__.py` (PEP 621 `dynamic`), and the setuptools build
  dependency is pinned (`setuptools==84.2.1`).

### Deprecated

-

### Removed

-

### Fixed

- **Partial-copy cleanup (P0):** any failure during a copy or verification
  now closes the destination handle and removes the partial file, so a
  failed copy can never be mistaken for a verified one (including on
  Windows, where an open handle would block the unlink).
- **Crash-proof CLI and GUI (P0):** unreadable files, closed stdin or
  Ctrl-C at the confirmation prompt, copy failures, `--show` failures, and
  GUI launch failures (missing tkinter, no display) report friendly errors
  with proper exit codes instead of tracebacks.
- **ZIP sniff window (P0):** ZIP brand refinement reads past the first
  128 bytes (head window + central directory), fixing real DOCX/XLSX files
  with long first entries being diagnosed as plain ZIPs.
- **Signature false positives (P1):** a bare `BM` (2 bytes) no longer
  matches plain text as BMP — a plausible DIB header size is required; a
  bare `MZ` no longer matches text as an executable — a real `PE\0\0`
  header at `e_lfanew` is required.
- **Multi-file drops (P1):** dropping several files now shows a
  one-file-at-a-time message instead of failing to find a single mangled
  path; braced paths containing spaces parse correctly.

### Security

-

## [0.1.0] - Pre-release baseline (never published)

Initial roadmap implementation: magic-number diagnosis, mismatch explained
with size + SHA-256, SHA-256-verified never-overwrite copy, show in
folder, tkinter GUI with optional drag-and-drop, CLI mode, and a PyInstaller
Windows build.
