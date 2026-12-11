# FileClinic

A Windows tool that explains why a file will not open and offers a safe next step. It leaves the original alone.

## Roadmap

- [x] **First milestone** — drop a file named `photo.jpg` whose contents identify it as WebP; explain the mismatch and offer **Save a WebP copy** (destination shown first, never overwrites, SHA-256-verified). Unknown signatures answer "Not enough evidence. Cannot diagnose."
- [x] **Broader format coverage** — magic-number detection for images, audio, video, archives, Office/ODF (ZIP-sniffed) and executables (see below).
- [x] **More safe actions** — every diagnosis reports size + SHA-256; **Show in folder** reveals the file in the OS file manager; the verified copy action now works for any detected mismatch.
- [x] **Windows packaging** — PyInstaller build producing a standalone `FileClinic.exe`.

[File Viewer Plus file identification](https://fileviewerplus.com/support/file_identification) is a reference. FileClinic focuses on turning the diagnosis into a verified, reversible action.

## Detected content formats

WebP, WAV, AVI (RIFF containers); MP4, QuickTime (ftyp brand); JPEG, PNG, GIF, BMP, TIFF, ICO; PDF; MP3 (ID3 or frame sync), FLAC, OGG, ASF/WMV; GZIP, RAR, 7-Zip, ZIP — refined to DOCX/XLSX/PPTX/Office or ODF when the ZIP markers are present; PE executables (`.exe`/`.dll`), ELF, SQLite.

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
```

## How it works

1. The dropped/opened file's first bytes are read (magic numbers).
2. Extension and content are compared. Mismatch example: "File is named photo.jpg but contents are WebP. Windows expects JPEG."
3. If the signature is unclear, the tool says "Not enough evidence. Cannot diagnose." and offers no action.
4. **Save a &lt;format&gt; copy** proposes a destination first (`photo.webp` in the same folder; `photo (1).webp`, … if taken). An existing file is never overwritten.
5. The copy is byte-for-byte (no conversion) and verified by comparing SHA-256 of original and copy. The original is never modified.
6. **Show in folder** opens the OS file manager with the file selected (Windows: `explorer /select`).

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

**Complete (v1.0.0).** All roadmap items are implemented and merged; CI runs the test suite on Linux and Windows for every push and PR. Original files are never modified; only verified, reversible actions are offered.
