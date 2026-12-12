# FileClinic roadmap

## Available now

FileClinic can explain a mismatch, such as a WebP image named `photo.jpg`, and save a correctly named copy. It verifies that the new file has the same contents and leaves the original alone. The source can build a Windows executable; there is no GitHub release yet.

## Next checks

- Try the built app on a clean Windows PC. Check both dropping a file and choosing **Open**.
- Test damaged files, unclear file types, and folders that cannot be written to. If the evidence is not enough, do not guess.
- Verify that saving a copy never replaces an existing file, even when the first suggested name is already taken.

See the [supported file types](README.md#detected-content-formats).
