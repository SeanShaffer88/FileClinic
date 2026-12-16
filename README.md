# FileClinic

[![CI](https://github.com/SeanShaffer88/FileClinic/actions/workflows/ci.yml/badge.svg)](https://github.com/SeanShaffer88/FileClinic/actions/workflows/ci.yml)

A Windows tool that explains why a file will not open and offers a safe next step. It leaves the original alone.

Prebuilt Windows executables are published on the [Releases page](https://github.com/SeanShaffer88/FileClinic/releases); see [RELEASING.md](RELEASING.md) for the release process.

## Roadmap

- [x] **First milestone** — drop a file named `photo.jpg` whose contents identify it as WebP; explain the mismatch and offer **Save a WebP copy** (destination shown first, never overwrites, SHA-256-verified). Unknown signatures answer "Not enough evidence. Cannot diagnose."
- [x] **Broader format coverage** — magic-number detection for images, audio, video, archives, Office/ODF (ZIP-sniffed) and executables (see below).
- [x] **More safe actions** — every diagnosis reports size + SHA-256; **Show in folder** reveals the file in the OS file manager; the verified copy action now works for any detected mismatch.
- [x] **Windows packaging** — PyInstaller build producing a standalone `FileClinic.exe`.
- [x] **Hardening & coverage** — evidence-first signature checks (no `BM`/`MZ` or ZIP-marker false positives), unknown extensions report "Not enough evidence" instead of a match, diagnosis and copy run off the UI thread, multi-file drops handled, CI on push.

[File Viewer Plus file identification](https://fileviewerplus.com/support/file_identification) is a reference. FileClinic focuses on turning the diagnosis into a verified, reversible action.

## Detected content formats

WebP, WAV, AVI (RIFF containers); MP4, QuickTime, M4A, HEIC/HEIF/AVIF (ISO BMFF ftyp brands); JPEG, PNG, GIF, BMP, TIFF, ICO, SVG; PDF, RTF; MP3 (ID3 or frame sync), FLAC, OGG, ASF/WMV; GZIP, BZIP2, XZ, RAR, 7-Zip, TAR, ZIP — refined to DOCX/XLSX/PPTX/Office or ODT/ODS/ODP from the archive's entry names; MKV/WebM (EBML); PE executables (`.exe`/`.dll`), ELF, SQLite, WebAssembly, ISO-9660; legacy OLE Word/Excel/PowerPoint 97-2003 (`.doc`/`.xls`/`.ppt`).

## Usage

Requires Python 3.10+ (tkinter ships with the official Windows installer).

```powershell
# Graphical window: drag a file onto it (needs: pip install tkinterdnd2) or use Open…
python -m fileclinic

# Diagnose a specific file in the window
python -m fileclinic photo.jpg

# Text mode: diagnose (always shows size + SHA-256), then optionally act
python -m fileclinic --cli photo.jpg
python -m fileclinic --cli photo.jpg --save-copy
python -m fileclinic --cli photo.jpg --show

# Print the version
python -m fileclinic --version
```

## How it works

1. The dropped/opened file's first bytes are read (magic numbers).
2. Extension and content are compared. Mismatch example: "File is named photo.jpg but contents are WebP. Windows expects JPEG."
3. The file's structure is checked for damage — missing end markers (PNG/JPEG/GIF/PDF), an inconsistent ZIP central directory, truncated ISO BMFF boxes, corrupt TAR headers, broken 7z/RAR archive chains, bad Ogg page checksums, ASF object bounds, and RIFF size/chunk errors (WAV/WebP/AVI) — and any findings are reported as warnings without changing the verdict.
4. If the signature is unclear — or the extension is not recognized — the tool says "Not enough evidence. Cannot diagnose." and offers no action. It never guesses.
5. **Save a &lt;format&gt; copy** proposes a destination first (`photo.webp` in the same folder; `photo (1).webp`, … if taken). An existing file is never overwritten.
6. The copy is byte-for-byte (no conversion) and verified by comparing SHA-256 of original and copy. The original is never modified.
7. **Show in folder** opens the OS file manager with the file selected (Windows: `explorer /select`).

## Building FileClinic.exe (Windows)

```bat
scripts\build_windows.bat
```

or manually:

```bat
python -m pip install pyinstaller tkinterdnd2
python -m PyInstaller --clean --noconfirm fileclinic.spec
```

Output: `dist\FileClinic\FileClinic.exe` — a windowed app; drag a file onto it or use Open.

## Development

```bash
python -m unittest discover -s tests -v
```

## Status

Roadmap items above are implemented. Original files are never modified; only verified, reversible actions are offered. See [CHANGELOG.md](CHANGELOG.md) for the full change history.

## License

MIT — see [LICENSE](LICENSE).
