Name:           framedock
Version:        2.21.0
Release:        1%{?dist}
Summary:        Local screenshot library with OCR search
License:        Apache-2.0
BuildArch:      noarch
Source0:        %{name}-%{version}.tar.gz
Requires:       python3-pyside6
Requires:       tesseract
Requires:       tesseract-langpack-eng
Requires:       tesseract-langpack-rus
Recommends:     python3-dbus
Recommends:     wl-clipboard
Recommends:     python3-evdev
Recommends:     spectacle
Recommends:     ffmpeg
Recommends:     gstreamer1-plugins-base
Recommends:     pipewire-gstreamer
Recommends:     tesseract-langpack-ukr
Recommends:     wireplumber
Recommends:     pulseaudio-utils
BuildRequires:  desktop-file-utils

%description
FrameDock is a local-first screenshot library for Fedora KDE. It keeps
screenshots in SQLite and recognizes text on screenshots locally with Tesseract so the gallery can be searched by words
visible in the image.

The interface is English by default, with Russian and Ukrainian under Settings -> Advanced.
F7 starts and stops a screen recording.
The package includes automatic database backups, tags, duplicate detection,
storage cleanup, an in-window viewer, and optional Logitech G435 controls.

%prep
%setup -q

%build

%check
python3 -m py_compile framedock/*.py run.py
desktop-file-validate packaging/io.framedock.App.desktop

%install
rm -rf %{buildroot}
install -dm755 %{buildroot}%{_bindir}
install -dm755 %{buildroot}%{_datadir}/framedock
cp -a framedock run.py assets setup-g435.sh %{buildroot}%{_datadir}/framedock/
find %{buildroot}%{_datadir}/framedock -type d -name __pycache__ -prune -exec rm -rf {} +
install -Dpm755 packaging/framedock-launcher %{buildroot}%{_bindir}/framedock
install -Dpm644 packaging/io.framedock.App.desktop %{buildroot}%{_datadir}/applications/io.framedock.App.desktop
install -Dpm644 assets/framedock.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/io.framedock.App.svg
install -Dpm644 packaging/io.framedock.App.metainfo.xml %{buildroot}%{_datadir}/metainfo/io.framedock.App.metainfo.xml

%files
%{_bindir}/framedock
%{_datadir}/framedock
%{_datadir}/applications/io.framedock.App.desktop
%{_datadir}/icons/hicolor/scalable/apps/io.framedock.App.svg
%{_datadir}/metainfo/io.framedock.App.metainfo.xml
%doc README.md VALIDATION.md PERFORMANCE.md

%changelog
* Thu Dec 31 2026 FrameDock <framedock@localhost> - 2.21.0-1
- Start F7 recording without asking the user to click a monitor.
- Add optional OBS recording that uses a FrameDock profile and closes
  OBS afterwards when FrameDock launched it.
- Rename the library view to Media, mark video cards, and add a Videos view.

* Thu Dec 31 2026 FrameDock <framedock@localhost> - 2.20.0-1
- Add Ukrainian as an interface language.
- Record the screen, a region or a window with F7 and keep the file
  in the same library as screenshots.
- Prefer hardware encoding and skip gallery, OCR and thumbnail work
  while a recording is running so screenshots cost less during capture.

* Thu Dec 31 2026 FrameDock <framedock@localhost> - 2.19.1-1
- Bring the window back after a failed or cancelled capture.
- Keep mixed tags when applying the bulk tag editor.
- Install the G435 setup script with the RPM and avoid running a
  user-writable copy through pkexec.
- Repair notes recovery, snapshot restore cleanup and origin collisions.

* Mon Dec 28 2026 FrameDock <framedock@localhost> - 2.19.0-1
- In-window viewer: the picture grows out of its card, zooms while the
  left button is held, wheel zooms at the cursor, neighbours preload.
- Animations run at the display refresh rate instead of 60 fps.
- One-row toolbar with a More menu; Ctrl+wheel changes card size.
- Settings split into categories and applied immediately.
- New hand-drawn icon; sharper 480 px thumbnails.

* Mon Dec 28 2026 FrameDock <framedock@localhost> - 2.18.0-1
- Scheduled full backups (daily, weekly or monthly) into a folder of your
  choice, ideally another drive; the newest two are kept there.
- Warn when the backup folder is missing or on the same drive as the
  screenshots.

* Mon Dec 28 2026 FrameDock <framedock@localhost> - 2.17.1-1
- Drag screenshots out of the gallery into other apps (always as a copy).
- Offer Undo after moving screenshots to Trash.
- Viewer shortcuts: Delete moves to Trash, F toggles favorite, C copies.
- Search waits for a short typing pause instead of rebuilding on every key.
- Watch per-day capture subfolders and wait until new files are complete.

* Thu Dec 24 2026 FrameDock <framedock@localhost> - 2.17.0-1
- Remove the Discord integration: delivery queue, channel import, hub sync,
  quick send (F7), bot token and the network status badge.
- Clear leftover send states and Discord settings on first start; photos,
  collections, tags and notes are kept.
- Keep only the two newest full backups in the backups folder and show
  their size in Storage and diagnostics.
- Restore full backups without extracting the whole archive twice.
- Translate the remaining Russian-only messages and use language-neutral
  file names for new captures.

* Thu Dec 24 2026 FrameDock <framedock@localhost> - 2.16.1-1
- Show the details panel only while something is selected.
- Fill cards with centre-cropped thumbnails; keep extreme aspect ratios whole.
- Show title, time, first tag and favorite star on each card.
- Move Discord views above collections, right-align counters, keep the active view visible.
- Watch the capture folder so new files appear immediately.

* Tue Dec 01 2026 FrameDock <framedock@localhost> - 2.16.0-1
- Replace the combined collection/status filters with one exclusive sidebar view.
- Add Recent week/month/6 months/year, All, Unsorted, Favorites, Trash.
- Keep collections and Discord workflow views as separate exclusive sections.
- Preserve the built-in region selector, capture menu and active global shortcuts.

* Tue Dec 01 2026 FrameDock <framedock@localhost> - 2.15.0-1
- Re-register global shortcuts so physical F10 and modifier keys work after restarts.
- Add a built-in frozen-screen region selector and a capture-mode menu.
- Replace scrolling collection chips with a collection menu and status tabs.
- Keep Meta+Shift+V clipboard paste and migrate away the unsafe Ctrl+Alt+F10 VT shortcut.

* Tue Dec 01 2026 FrameDock <framedock@localhost> - 2.14.1-1
- Replace the unsafe Ctrl+Alt+F10 clipboard shortcut with Meta+Shift+V.
- Keep the old Ctrl+Alt+F10 combination away from the app because it switches Linux VTs.
- Read clipboard images from more MIME types and file/HTML fallbacks.

* Tue Dec 01 2026 FrameDock <framedock@localhost> - 2.14.0-1
- Capture through KWin ScreenShot2 for much lower screenshot latency.
- Keep F10 working with Shift, Ctrl and Ctrl+Shift held.
- Move region/review/quick shortcuts to F9/F8/F7.
- Paste an image from the clipboard with Meta+Shift+V, a header button or the tray.
- Add a collection manager and New collection action when moving photos.
- Move headset and themes into Settings; remove the lock and rail restart buttons.

* Fri Nov 13 2026 FrameDock <framedock@localhost> - 2.13.0-1
- Replace the folder sidebar with a modern card grid for browsing notes.
- Open notes in a full-page editor with a compact icon toolbar.
- Keep tags, pins, search, checklists, tables, code and the drawing canvas.
- Add clear empty and no-results states.

* Fri Nov 13 2026 FrameDock <framedock@localhost> - 2.12.0-1
- Add a separate notes workspace with rich text, checklists, tables and code blocks.
- Add an infinite pan/zoom canvas with pen, shapes, arrows, text and eraser.
- Add folders, tags, pinned notes and full-text search with autosave.
- Include notes.json in full snapshots and quick lock the whole app.

* Sun Nov 09 2026 FrameDock <framedock@localhost> - 2.11.0-1
- Fix pixelation and add an opaque redaction tool.
- Add verified full snapshots (database + photos) and restore.
- Preserve notes drafts, merge duplicate metadata and move duplicates to Trash.
- Verify pre-upgrade backups before migration.

* Sat Nov 07 2026 FrameDock <framedock@localhost> - 2.10.0-1
- Keep the detail panel permanently visible so selecting photos never shifts the gallery.
- Add checkbox selection mode and a bulk-actions panel.
- Remove the rating control and collection selector from the inspector.
- Improve notes with a counter, clear action and saved indicator.

* Sat Nov 07 2026 FrameDock <framedock@localhost> - 2.9.1-1
- Import Discord image embeds as well as attachments.
- Move existing unsorted photos into a Local collection.
- Add favorites, rating, notes and original-message links to the local inspector.

* Sat Nov 07 2026 FrameDock <framedock@localhost> - 2.9.0-1
- Import Discord category channels as local collections with their image attachments.
- Make imports resumable and skip already downloaded attachments.
- Use a browser user agent for Discord CDN downloads.

* Sat Nov 07 2026 FrameDock <framedock@localhost> - 2.8.0-1
- Add local collection tabs independent of Discord.
- Add the built-in annotation and pixelation editor.
- Add the Studio and Canvas themes, new app icon and Desktop/FrameDock shortcuts.
- Reduce the thumbnail cache to 32 MiB.

* Sat Nov 07 2026 FrameDock <framedock@localhost> - 2.7.0-1
- Add local OCR text search with Tesseract and background indexing.
- Add a noarch RPM package with desktop entry, icon and AppStream metadata.
