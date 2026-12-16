# FileClinic 0.4.0 clean Windows verification

**Result: 9 of 9 checks passed on December 16, 2026.**

- Release: [FileClinic 0.4.0](https://github.com/SeanShaffer88/FileClinic/releases/tag/v0.4.0)
- Source commit: `d40946fb88f7cf5e5664710b4aa14870cf48cad0`
- Tested file: `FileClinic-windows-x64.zip`
- ZIP SHA-256: `77bed9dec3b3477d333012af9b087e22054ff1ff389e939f6e31c09a8c327c37`
- Executable SHA-256: `00534ac7a1828ea288c54635e076a8a6e2b17926acd93d5efae78348d1a758ce`
- Environment: an offline Windows 11 Pro x64 virtual machine, build 26200.
  No installed Python or development tools were found in the test inventory.
  The ZIP was extracted onto the desktop. The ZIP and executable hashes
  matched between the host and the guest.

| Check | Observation |
| --- | --- |
| Launch without installation | The extracted executable opened the main window. |
| Open and drag-and-drop | **Open** diagnosed `photo.jpg`. A drag from Explorer diagnosed a different file, `second.jpg`. |
| Mismatch details | The app identified WebP data in a file named JPG and showed the correct size and SHA-256. |
| Verify the copy | The confirmation showed the destination before the write. The saved WebP copy matched the source hash. The original did not change. |
| Keep an existing copy | The second save used `photo (1).webp`. The first copy and the original kept their hashes and last write times. |
| Drop two files | A drag with two selected files showed a message to drop one file. The app stayed open. |
| Report a missing file | The app displayed a readable error dialog with no traceback. |
| Show in folder | Explorer opened the input folder with the photo selected. |
| Close without leaving a process | No FileClinic processes remained after the window closed. |

This test used synthetic input and the published ZIP, not a rebuilt executable.
It did not test browser download warnings, unreadable files, other Windows builds,
or all supported formats. Repeat the [release checklist](../../RELEASING.md#manual-clean-windows-check)
for a new release.
