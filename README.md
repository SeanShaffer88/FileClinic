# FileClinic

A Windows tool that explains why a file will not open and offers a safe next step. It leaves the original alone.

## First milestone

Drop a file named `photo.jpg` whose contents identify it as WebP. Explain the mismatch and offer **Save a WebP copy**. Show the destination first, never overwrite an existing file, and verify the copy has the same contents. When there is not enough evidence, say so instead of guessing or claiming to repair it.

[File Viewer Plus file identification](https://fileviewerplus.com/support/file_identification) is a reference. FileClinic focuses on turning the diagnosis into a verified, reversible action.

## Usage

Requires Python 3.10+ (tkinter ships with the official Windows installer).

```powershell
# Graphical window: drag a file onto it (needs: pip install tkinterdnd2) or use Open…
python -m fileclinic

# Diagnose a specific file in the window
python -m fileclinic photo.jpg

# Text mode: diagnose, then optionally save a verified copy
python -m fileclinic --cli photo.jpg
python -m fileclinic --cli photo.jpg --save-copy
```

## How the first milestone works

1. The dropped/opened file's first bytes are read (magic numbers). WebP is detected as `RIFF....WEBP`.
2. Extension and content are compared. `photo.jpg` + WebP content → mismatch: "File is named photo.jpg but contents are WebP. Windows expects JPEG."
3. If the signature is unclear, the tool says "Not enough evidence. Cannot diagnose." and offers no action.
4. **Save a WebP copy** proposes a destination first (`photo.webp` in the same folder; `photo (1).webp`, … if taken). An existing file is never overwritten.
5. The copy is byte-for-byte (no conversion) and verified by comparing SHA-256 of original and copy. The original is never modified.

## Development

```bash
python -m unittest discover -s tests -v
```

## Status

First milestone implemented. Original files are never modified; only verified, reversible actions are offered.
