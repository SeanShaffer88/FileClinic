# Releasing FileClinic

## Automated release flow

1. Bump `__version__` in `fileclinic/__init__.py`. It is the single source
   of truth: the wheel, the exe metadata, and this process all follow it.
2. Move the `Unreleased` section in `CHANGELOG.md` under the new version
   with the release date. Keep Added, Changed, Deprecated, Removed, Fixed,
   and Security in this order. Use a lone hyphen for an empty section.
3. Open a PR, get it reviewed and merged to `main`.
4. Tag the merge commit on `main` and push the tag:

   ```bash
   git fetch origin main
   git tag vX.Y.Z origin/main
   git push origin vX.Y.Z
   ```

5. The **Release** workflow (`.github/workflows/release.yml`) then:
   - checks the tag and extracts its entry from `CHANGELOG.md`,
   - runs the full test suite on Windows,
   - builds the PyInstaller executable (`fileclinic.spec`),
   - smoke-tests the built exe: a mismatched file produces a verified
     copy (exit 0) and a missing file returns exit code 2,
   - zips `dist/FileClinic/` and publishes a GitHub release named after
     the tag with the zip attached.

Re-running the workflow updates the asset on an existing release rather
than failing.

## Manual clean-Windows check

CI runs on stock Windows runners, but before cutting a release also verify
on a Windows PC **without Python or any dev tools** — unzip the release
artifact onto the desktop, run `FileClinic\FileClinic.exe`, and walk this
checklist:

- [ ] The window opens without any install step.
- [ ] Drag a file onto the window (drag-and-drop works) and **Open…** both
      load a diagnosis.
- [ ] A mismatched file (e.g. WebP bytes named `.jpg`) shows the verdict,
      size, and SHA-256.
- [ ] **Save a WebP copy** proposes the destination first, the copy is
      verified, and the original is untouched.
- [ ] Running the copy again when the destination exists gets a ` (1)`
      suffix — an existing file is never replaced.
- [ ] Dropping two files at once shows the one-file-at-a-time message,
      never a crash.
- [ ] A missing or unreadable file shows a friendly error, not a traceback.
- [ ] **Show in folder** reveals the file in Explorer.
- [ ] Closing the window leaves no background processes.

See the [FileClinic 0.4.0 verification record](docs/verification/fileclinic-0.4.0-windows.md) for an example with completed results.

## Rollback

A release can be unpublished or deleted from the GitHub Releases page.
Never move a published tag: ship a new patch version instead.
