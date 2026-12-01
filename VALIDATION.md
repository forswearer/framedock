# Validation — FrameDock 2.16.0

Environment: Fedora 44 KDE session, Python 3.14, Qt/PySide6 6.11.2, Tesseract 5.5.4.

## Automated checks

- **100/100 tests pass** with `FRAMEDOCK_HOME=/tmp/... python3 -m unittest discover -s tests -v`.
- The suite covers SQLite storage and migrations, queue recovery, Discord transport and retry classification, import deduplication, tags and collections, OCR indexing/search, notes and UI behavior, favorites, selection mode, the editor, duplicate cleanup, database backups and full snapshot/restore. The notes suite covers JSON persistence, permissions, corrupt-file recovery, search, tags, pinning, the card grid, the editor, checklists and canvas zoom.
- `./check.sh` runs `py_compile`, the full suite against a private temporary home, shell syntax checks and desktop-entry validation.

## Functional checks

- **Capture:** KWin ScreenShot2 full-screen capture measured at ~96 ms median (10 runs, PNG quality 85) versus ~680 ms for the Spectacle process path. Region capture uses the same frame plus an in-process frozen-screen selector; Spectacle is only a fallback.
- **Clipboard:** images copied in another application are imported through `wl-paste` on Wayland (Qt clipboard fallback elsewhere) and appear in New with source “Clipboard”.
- **Shortcuts:** F10 is registered with Shift, Ctrl, Alt, Meta and their common combinations. Actions are re-created with `setShortcut`, not merely `setForeignShortcut`, so physical keys stay active after app restarts. FrameDock temporarily frees Spectacle’s F10/Shift+F10 and KWin’s Ctrl+F10 bindings and restores them on exit; region/review/quick moved to F9/F8/F7. Clipboard paste is **Meta+Shift+V**; the old Ctrl+Alt+F10 binding was a Linux VT switch and is migrated away automatically.
- **Navigation:** one exclusive view in the sidebar. Library has Recent (week/month/6 months/year), All photos, Unsorted, Favorites and Trash; Collections and Discord views are separate. Selecting a collection clears the library view and vice versa. The collection manager supports inline creation, counts, rename, delete and open; **Move to collection → New collection…** creates and files in one step.
- **Library:** 808 records (70 in Trash), 20 collections, 426 Discord-imported images and 382 imported/local screenshots.
- **Search:** filename, title, notes, tags and OCR text are matched case-insensitively, including Cyrillic.
- **OCR:** 738/738 non-trash images indexed; 797 text rows stored.
- **Inspector:** permanent panel, single/multi states, favorite, notes autosave, tags, copy text and original Discord link.
- **Editor:** rectangle, arrow, text, pixelation and opaque redaction; originals are never modified. Pixel-level checks confirm that redaction leaves no original pixels in the masked area.
- **Duplicate cleanup:** metadata is merged into the kept image and older files move to Trash instead of being deleted immediately.
- **Backups:** daily database backups, verified pre-upgrade backups and full snapshots containing SQLite, original files and a SHA-256 manifest.
- **Restore:** a full snapshot was restored into a clean directory with matching file count, collections and OCR text; `notes.json` is included and verified.
- **Notes:** the folder-free card grid, one-click editor, rich text, checklists, tables, code blocks, tags, pinning, full-text search and the infinite canvas were exercised offscreen; autosave and reopen persistence pass.
- **Security:** data root `0700`; database, settings, token and backups `0600`; cache directories `0700`; local-only IPC socket; Discord CDN allow-list and redirect validation.

## Performance

The current gallery, notes and OCR measurements are recorded in `PERFORMANCE.md` and `performance.json`. The 272-image library runs at about 2.5 ms hot repaint and 4.3 ms scrolling at scale 1; the 1000-image library opens in about 182 ms with bounded memory. These are offscreen laboratory measurements, not a substitute for a live compositor test.

## Release install

- Source directory and installed application are the same tree; the running application reports **2.16.0**.
- `python3 run.py --version` and `--diagnostics` report 2.16.0; `--refresh` reaches the live local socket.
- `PRAGMA quick_check` returns `ok`.
- A verified full snapshot is stored at `~/Desktop/FrameDock/Backups/full-2026-12-01.zip`: 808 files, 1.16 GB, no missing files, plus `notes.json`. The restore path was verified on the same library; the latest snapshot contains the current 808 files and notes.
- RPM: `dist/framedock-2.16.0-1.fc44.noarch.rpm`.

## Known limitations

- Real Discord delivery and network-interruption recovery are still tested with mocks, not a production channel.
- Physical G435 buttons, media controls and battery reporting require the device.
- Wayland window/tray geometry and real file-manager drag-and-drop require a desktop session.
- EXIF auto-rotation is verified with a synthetic EXIF segment and offscreen renders.
- Full snapshots are stored on the same local disk unless the user chooses another destination; off-device copies are recommended.
