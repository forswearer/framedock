# Validation — FrameDock 2.21.2

Automated checks were run offscreen. Live KDE capture, tray geometry and physical G435 buttons still need a desktop session.

## Automated checks

- **119/119 tests pass** with `FRAMEDOCK_HOME=/tmp/... python3 -m unittest discover -s tests -v`.
- It covers SQLite storage and migrations, leftover send-state cleanup, import deduplication, tags and collections, OCR indexing/search, notes and UI behavior, favorites, selection mode, the editor, duplicate cleanup, database backups and full snapshot/restore. The notes suite covers JSON persistence, permissions, corrupt-file recovery, search, tags, pinning, the card grid, the editor, checklists and canvas zoom.
- Extra cases cover mixed bulk tags, capture error/cancel restoring the window, viewer double-click zoom, crop metadata, origin collisions, restore cleanup and malformed `notes.json`.
- `./check.sh` runs `py_compile` on `framedock/*.py` and `run.py`, the full suite against a private temporary home, shell syntax checks and desktop-entry validation.

## Functional checks

- **Capture:** KWin ScreenShot2 full-screen capture was previously measured at ~96 ms median (10 runs, PNG quality 85) versus ~680 ms for the Spectacle process path. Region capture freezes the screen under the cursor through `CaptureScreen` when an output name is available; Spectacle remains the fallback.
- **Clipboard:** images copied in another application are imported through `wl-paste` on Wayland (Qt clipboard fallback elsewhere) and appear in New with source “Clipboard”.
- **Recording:** F7 starts and stops a screen recording without a Spectacle monitor click. The default path prefers gpu-screen-recorder, then the desktop portal with GStreamer or ffmpeg PipeWire. OBS is optional: FrameDock writes a FrameDock profile, talks to OBS over the local websocket, saves the file and closes OBS if it started it. The file is stored with the screenshots. While recording, a screenshot skips the gallery refresh and OCR until the recording ends.
- **Language:** English, Russian and Ukrainian are available in Settings. Ukrainian uses the same Russian source keys as the English table.
- **Shortcuts:** F10 is registered with Shift, Ctrl, Alt, Meta and their common combinations. Actions are re-created with `setShortcut`, not merely `setForeignShortcut`, so physical keys stay active after app restarts. FrameDock temporarily frees Spectacle’s F10/Shift+F10 and KWin’s Ctrl+F10 bindings and restores them on exit. Clipboard paste is **Meta+Shift+V**.
- **Navigation:** one exclusive view in the sidebar. Library has Recent (week/month/6 months/year), Media, Videos, Unsorted, Favorites and Trash. Media keeps screenshots and recordings in one date order. Video cards show a play mark. Collections are a separate exclusive section. Selecting a collection clears the library view and vice versa.
- **Search:** filename, title, notes, tags and OCR text are matched case-insensitively, including Cyrillic.
- **Inspector:** details panel appears while something is selected; favorite, notes autosave, tags and copy text.
- **Editor:** rectangle, arrow, text, pixelation and opaque redaction; originals are never modified. Crop and editor copies keep the source collection and tags.
- **Duplicate cleanup:** metadata is merged into the kept image and older files move to Trash instead of being deleted immediately.
- **Backups:** daily database backups, verified pre-upgrade backups and full snapshots containing SQLite, original files and a SHA-256 manifest.
- **Restore:** a snapshot missing `library.sqlite3` is rejected before the destination is filled; a failed restore does not leave a half-written folder that blocks a retry.
- **Notes:** a damaged or structurally invalid `notes.json` is copied aside and replaced with an empty valid file so the next start does not recover again.
- **Security:** data root `0700`; database, settings and backups `0600`; cache directories `0700`; local-only IPC socket. The RPM installs `setup-g435.sh` as a root-owned file. A user-writable copy is not passed to `pkexec`.

## Performance

Gallery, notes and OCR measurements are recorded in `PERFORMANCE.md` and `performance.json`. Those figures are offscreen laboratory measurements, not a substitute for a live compositor test.

## Known limitations

- Physical G435 buttons, media controls and battery reporting require the device.
- Wayland window/tray geometry and real file-manager drag-and-drop require a desktop session.
- EXIF auto-rotation is verified with a synthetic EXIF segment and offscreen renders.
- Full snapshots are stored on the same local disk unless the user chooses another destination; off-device copies are recommended.
