# FileClinic roadmap

## Available now

FileClinic can explain a mismatch, such as a WebP image named `photo.jpg`, and save a correctly named copy. It verifies that the new file has the same contents and leaves the original alone. GitHub Releases ships a prebuilt Windows executable; see [RELEASING.md](RELEASING.md) for the release process and checklist.

## Next checks

- Walk the manual clean-Windows checklist in [RELEASING.md](RELEASING.md). CI already builds the executable and smoke-tests it on every push.
- Damaged-file detection now covers PNG/JPEG/GIF/PDF end markers, ZIP central directories, ISO BMFF box structure, and TAR headers — extend it to more archives (RAR/7z) and media containers, and spot-check unclear file types by hand. If the evidence is not enough, do not guess.
- Verify that saving a copy never replaces an existing file, even when the first suggested name is already taken.

See the [supported file types](README.md#detected-content-formats).
