# FrameDock

A local-first screenshot library and notes workspace for Fedora KDE, with local OCR text search, screen recording and Logitech G435 button controls. Version 2.21.4.

The interface is English by default. Russian and Ukrainian are available under **Settings → Advanced → Language**. Changing the language is saved immediately and applied after a restart.

Source repository: <https://github.com/forswearer/framedock>.

## Controls

- **F10** captures the full screen into the capture folder. It keeps working while Shift, Ctrl, Alt or their common combinations are held, so a modifier from a game does not block the capture.
- **F9** freezes the active screen and opens a built-in region selector: drag a rectangle, release to save, Esc or right-click to cancel.
- **F8** captures a screenshot and opens it for review.
- **Meta+Shift+V** pastes an image from the clipboard into the library, as if it were a new screenshot.
- **F7** starts a screen recording and stops it on the second press. The default recorder starts without asking you to click a monitor. The capture menu also records a region or the active window. Recordings land in the same dated capture folder and appear in the library. **Settings → General → Recording method** can switch F7 to OBS Studio. On Wayland F7 still records the screen immediately, with no OBS window and no monitor picker. A short sound marks the start, and a second sound marks that recording stopped.

Ctrl / Shift select multiple screenshots. Titles and notes are saved automatically.

On KDE the full-screen, monitor, active-window and region capture use KWin’s native ScreenShot2 API. Full captures normally complete in about 100 ms; the region selector freezes the frame in-process, so it does not start Spectacle. Spectacle remains only as a fallback. Clicking an already selected screenshot clears its selection; use the × button in the inspector to clear everything. The details panel on the right appears only while something is selected (or in select mode), so the grid uses the full width the rest of the time. Thumbnails fill their card and are centre-cropped; very tall or very wide images (more than a quarter would be cut off) are shown whole instead. Each card shows its title, time, first tag and a favorite star. Files that other tools save into the capture folder or its day subfolders appear within a few seconds; the periodic scan remains as a fallback. Drag cards from the gallery into Telegram, a browser or a file manager to share them: the files are always copied, never moved out of the library. Double-click, Enter or Space opens the viewer inside the window: the picture grows out of its card and shrinks back into it on close. **Hold the left mouse button** on the picture to zoom in and look around by moving the mouse; release to zoom back out. The mouse wheel zooms smoothly at the cursor; double-click or **1** keeps a 100% zoom, **0** fits again. Arrow keys, PageUp/PageDown, the side arrows and the mouse back/forward buttons move through the current list; neighbours are preloaded, so switching is instant. Round buttons in the top-right corner star, copy, edit, open externally or trash the picture. **F** toggles the favorite star, **C** copies the image, **Delete** moves it to Trash and shows the next one, and Esc, Space, right-click or a click beside the picture closes the viewer. At high zoom pixels stay sharp for reading small text. The same viewer is available from the context menu. Refreshing the library keeps the current scroll position. The mouse wheel scrolls smoothly, Ctrl+wheel changes the card size, and all animations run at the display refresh rate (for example 120 Hz) instead of Qt's default 60 fps.

The sort button next to search switches between **Newest first** and **Oldest first**, and the choice is remembered. **By date** toggles the day grouping with Today and Yesterday headers; the choice is remembered too. Drag PNG, JPEG, or WebP files from the file manager onto the gallery to import them: files are copied into the capture folder and added to the library, while invalid files are skipped and dropping the same file twice is a no-op. Original files are never moved or deleted.

EXIF orientation is applied consistently to thumbnails, the viewer, copied images, and crops, so phone JPEGs open in the expected orientation. Crop and copy use the same oriented full-size image.

**Navigation is a single active view in the left sidebar.** **Library** contains **Recent** with its own range picker (Last week / Last month / Last 6 months / Last year), **Media**, **Videos**, **Unsorted**, **Favorites** and **Trash**. Media keeps screenshots and recordings in one date order; video cards carry a play mark and a Videos badge. **Collections** lists your local collections; selecting one replaces the current library view rather than combining with it. The active view is highlighted, every other view is cleared, and the sidebar scrolls so the highlighted entry is always visible. Counters sit on the right edge of each entry. Press **+** to create a collection with a name and color; the pencil button opens the collection manager with rename and delete actions. Deleting a collection keeps its screenshots and moves them to **Unsorted**. Select one or more screenshots and use **Move to collection** in the multi-selection panel or the context menu to file them; the menu also has **New collection…**, which creates a collection and files the current selection in one step. The pencil button next to **+** opens the collection manager with counts, fast creation, rename, delete and open actions. The colored strip on a card shows its collection even when all photos are visible.

The pencil button opens the built-in **editor**. Rectangle, arrow, text, pixelation and an opaque **Redact** box work on a copy; the original file is never touched. Redact fully replaces the selected area with black, so it is the safe choice for tokens, names and private messages. **Save copy** adds the edited image to the same collection and keeps the original tags.

Tags live in the inspector. Separate several tags with commas, press Enter or leave the field to save, and use the **Tags** menu next to search to filter the gallery by one tag. Tag names participate in search, are stored in SQLite, and disappear when the last screenshot using them is permanently removed. Selecting several screenshots opens the bulk panel instead: tags, favorites, collection and trash actions apply to the whole selection. In the tag editor a tag that is only on some of the selected screenshots stays mixed until you check or uncheck it. The same menu has **Manage tags…**, which can rename a tag, merge it into an existing tag, or delete it from every screenshot.

Search also looks at text visible inside screenshots. FrameDock recognizes it locally with Tesseract, in the background, and stores only the resulting text in SQLite; images are never uploaded anywhere. The first pass handles normal interface text, and a high-contrast fallback catches white text on gradients and photos. Low-confidence words are discarded. **Settings → Advanced** shows indexing progress, can turn recognition off, and offers **Reindex**; the selected text language defaults to English + Russian when both Tesseract language packs are installed. You can also run `python3 run.py --ocr` to index pending images from a terminal, or `--ocr-reindex` to rebuild the whole text index.

The **⋯** menu next to search (and **Settings → Backups**) opens **Storage and duplicates**. It reports the size of live screenshots, Trash, the thumbnail cache, the SQLite database, daily database backups, full backups, and free disk space. Exact duplicates are grouped by file size and SHA-256 without decoding the images; select a group and choose **Show in gallery** to jump to those screenshots, or **Keep newest** to merge tags/favorites/notes into the newest copy and move the older files to Trash after confirmation. Nothing is permanently deleted until you empty Trash. The same dialog has **Full backup…** and **Restore…**. **Clear cache** removes thumbnails on demand; they are rebuilt automatically. The Trash filter adds a permanent-delete button and a context-menu action. Emptying Trash asks for confirmation, deletes the files from disk, and keeps any file that could not be removed in Trash for a retry.

Keyboard shortcuts work from anywhere in the window:

- **Ctrl+F** focuses search and selects the current query.
- **Ctrl+R** refreshes the local library.
- **Esc** clears the search, then the selection.
- **Delete** moves the selected screenshots to Trash and shows a toast with **Undo**; inside Trash it permanently deletes them after confirmation.
- **Enter** opens the selected screenshot in the fullscreen viewer.

Empty lists explain the active filter (for example “Trash is empty”) and offer a relevant action. When a search has no matches, the empty state shows the query and a **Clear search** button. Small confirmations appear as animated toasts; failures use a red error toast. Window size and position are remembered between launches.

The **Screenshot** button is a split button: click it for a full-screen capture, or use its arrow for **Full screen**, **Region**, **Active window**, **From clipboard** and capture settings. The **⋯** menu holds **Refresh library** (Ctrl+R), **Open capture folder** and **Storage and duplicates**. The toolbar shows the view name and the number of screenshots in it.

Left rail icons: gallery, notes, and settings. Settings are split into **General**, **Appearance**, **Backups**, **Headset** and **Advanced**; every change applies immediately, there are no Save buttons. Closing the window keeps the app in the tray. Full exit and restart are available from the tray menu. If no system tray is available, closing the window quits the app instead of leaving it unreachable.

## Scheduled backups

**Settings → Backups** writes a full, verified snapshot of the library (database, screenshots, notes and settings) into a folder you choose — ideally another drive or a USB stick, because a copy on the same disk does not survive a disk failure. Choose **Every day**, **Every week** or **Every month**; **Back up now** runs one immediately. Archives are named `FrameDock-full-YYYY-MM-DD.zip`, the newest two are kept and nothing else in the folder is touched. If the folder is missing (drive not connected), FrameDock shows one reminder and tries again later. The status line also warns when the folder is on the same drive as the screenshots. Backups run in the background; quitting waits until the current one is finished.

## Notes

The note icon in the left rail opens a separate notes space, independent of the photo library. It is built around two screens: a card grid for browsing and a clean full-page editor for writing.

- **Card grid:** every note is a card with its title, preview, date, tags and a pin marker. Click a card to open it. Search and filter chips for **All**, **Pinned** and tags sit above the grid; there are no folders.
- **Quick creation:** **New note** opens an empty editor immediately with the title focused. **Back** saves and returns to the cards.
- **Rich text:** bold, italic, underline, strikethrough, heading, bulleted/numbered lists, checklists, code blocks and tables. The formatting row is icon-only and compact. Click the ☐/☑ marker at the start of a line to toggle a checklist item.
- **Drawing:** switch to **Draw** in the editor for an infinite canvas with pen, rectangle, arrow, text, eraser and undo. Ctrl+wheel zooms at the cursor, the hand tool or middle mouse button pans, and Ctrl+0 resets the view.
- **Tags and pins:** tags are typed inline as `#tag, #tag`; pinned notes sort first. Both are searchable and available as filters on the home screen.
- **Autosave:** changes are written 650 ms after you stop typing; the top bar shows Saving… or Saved.
- **Keys:** `Ctrl+N` creates a note, `Ctrl+F` searches, and `Esc` saves and returns to the card grid.
- **Storage:** `~/.local/share/framedock/notes.json`, mode `0600`, inside the `0700` data directory. This is a plain local JSON file, not an encrypted vault; use full-disk encryption if you need protection at rest. A damaged file is backed up as `notes.corrupt-*.json` and the app starts with an empty note list instead of failing.
- **Backups:** full snapshots include `notes.json` and verify its SHA-256 during restore.

## Themes

Themes live under **Settings → Appearance**, together with the accent color and card size. **Studio** is the new default: warm charcoal, cream text and an amber accent. **Canvas** is its light counterpart with a deep teal accent.

| Theme | Palette |
|---|---|
| Studio | Warm charcoal, amber accent; default |
| Canvas | Warm paper, teal accent |
| Midnight | Dark, violet accent |
| Mocha | Brown, warm beige accent |
| Lagoon | Sea, teal |
| Abyss | Deep blue |
| Graphite | Contrasting black, white accent |
| Sakura | Dark pink |
| Moss | Green |
| Porcelain | Light, lavender accent |
| Sand | Light warm |

Themes apply immediately and are saved. A custom accent color is available. Decorative effects are static; the background is not continuously animated. The window, tray and desktop use a hand-drawn brush-stroke icon.

## Settings

The inspector shows source, date, collection, a favorite star, notes, tags and copy-text. Photos imported by earlier versions keep their original message link, shown as **Open original**. Notes have a character counter, a clear button and a **Saved** indicator, and they participate in search.

The right-hand panel slides in when something is selected; the grid keeps its columns and the cards only shrink a little. The check button turns on selection mode: click cards to add or remove ticks, then use the bulk actions in the panel (favorite, tags, move to collection, trash, select all, clear). Ctrl/Shift multi-selection still works without selection mode.

Older unsorted photos are moved into a **Local** collection, leaving **Unsorted** only for new captures that have not been filed yet. The **Favorites** filter shows starred photos across all collections.

The default folder is `~/Pictures/FrameDock`; existing paths are kept for compatibility. Settings, the database, automatic backups, and the thumbnail cache live in `~/.local/share/framedock`. Captions, tags, collections and statuses are stored in SQLite. Trash is logical until you empty it; cropping or editing creates a separate copy.

**Settings → Advanced → Desktop folder** creates `~/Desktop/FrameDock` with `Photos` and `Backups` shortcuts and a launcher. The same action is available as `python3 run.py --desktop-folder`; existing folders and files are left alone.

On startup FrameDock creates at most one **database** backup per day in `~/.local/share/framedock/backups` and keeps the seven newest copies. These copies contain metadata, not photo bytes. A verified **full snapshot** includes the database, original images and a SHA-256 manifest; create one from **Storage and duplicates → Full backup…** or `python3 run.py --snapshot PATH`. Full backups made from the app are saved to `~/.local/share/framedock/backups`, where only the two newest `full-*.zip` archives are kept; archives saved anywhere else are never touched. Restore one into a new empty directory with **Restore…** or `python3 run.py --restore ARCHIVE DESTINATION`; photos stream straight from the archive, so a restore needs about one copy of free space. A pre-upgrade database backup is verified before any schema migration; if it fails, the app refuses to start unless `FRAMEDOCK_ALLOW_UNSAFE_MIGRATION=1` is set explicitly.

Thumbnails live in `~/.local/share/framedock/cache/thumbnails`; they are stored as 480-pixel JPEG files and the in-memory cache is limited to 128 MiB. The cache is versioned by screen scale, so changing it regenerates thumbnails automatically. Use **Clear cache** in the storage dialog, or delete that directory while the app is closed, to rebuild thumbnails from originals.

## Performance

- Thumbnails are generated on a small worker pool sized from the CPU count and stored at the largest card size at the current screen scale (`devicePixelRatio`). HiDPI stays sharp without decoding originals on every paint.
- Cached card pixmaps are scaled once per card size with rounded corners baked in; scrolling reuses them instead of re-clipping and re-scaling every frame.
- The in-memory pixmap cache is 128 MiB, and each file stat is memoized for two seconds, so a repaint is a cache lookup rather than a syscall.
- Card painting reuses fonts, pens, brushes and tinted colors prepared when the theme changes.
- The viewer caches its scaled pixmap per image and physical size, so panning stays smooth and HiDPI output stays sharp. Zoom is clamped to 5–800%, and panning is bounded to the image edges.
- The on-disk thumbnail cache is versioned by size and scale; stale files are removed atomically on upgrade.

Measured on a 272-image library at 1360×880 with date grouping (267 cards and 121 day headers): hot repaint is **2.5 ms** median (p90 2.9 ms) and continuous scrolling **4.3 ms** median (p90 5.5 ms) at scale 1; at scale 2 the figures are 9.8 ms (p90 12.0 ms) and 8.2 ms (p90 10.2 ms). Run-to-run variation is about 0.3–2 ms. The grouped first frame appears in about 127 ms at scale 1 and 145 ms at scale 2; visible thumbnails settle in under 250 ms. A separate 1000-image library (1180 grid items) opens its first frame in 182 / 209 ms, repaints at 2.6 / 5.3 ms and scrolls at 6.6 / 9.6 ms medians. A full 267-row refresh with tag data takes 11–15 ms. Hashing the 45.5 MB library for storage duplicates takes about 5 ms on a warm cache, and the storage summary takes about 3 ms. Text recognition takes about **250 ms per screenshot** on the benchmark set and runs in small background batches; searching 1000 OCR rows takes 9–10 ms, or about 2 ms when only a few rows match. Daily database backup takes about 0.7 ms. The in-memory thumbnail cache is 128 MiB, and RSS after browsing the 1000-image library is 163 / 272 MiB at scale 1 / 2.

## Reliability and security

- FrameDock runs as your desktop user and never opens an inbound network port and makes no network requests. The running-instance socket is a user-only local socket.
- The data directory is mode `0700`; the SQLite database, settings and backups are mode `0600`. New files inherit `umask 077`, so thumbnails and edited copies are private too.
- A database backup is made before each version upgrade (the three newest `pre-*` copies are kept) in addition to the daily `library-*.sqlite3` backup. `--diagnostics` runs `PRAGMA quick_check`.
- This is local access control, not encryption: anyone who can log in as your user can read the files. Use full-disk encryption or an encrypted home directory for at-rest protection; the app never uploads photos anywhere.
- A malformed `settings.json` no longer blocks startup. The damaged file is copied to `settings.corrupt-YYYYMMDD-HHMMSS.json` and defaults are restored.
- One automatic SQLite backup is created per day; the seven newest are kept. `--diagnostics` also runs `PRAGMA quick_check` and reports the count and size of database and full backups.
- Permanent deletion, Trash cleanup, and duplicate removal share one path: a file that cannot be deleted keeps its database row so nothing is lost silently.
- Settings values are validated and coerced on load: wrong types, out-of-range numbers, and unknown languages fall back safely.
- Settings writes are atomic and private (`0600`).
- Search is case-insensitive for Unicode text, including Cyrillic.
- Text recognition is local: only recognized strings are stored in SQLite, and a failed reindex keeps the previous searchable text.
- FrameDock hides itself before every capture, even when it is visible but not focused.

## G435

Supported USB receiver: Logitech G435 (`046d:0acb`). Access is granted by a udev rule for this device only. The app runs without root. System access setup is available in **Settings → Headset → System access** and uses `pkexec`.

A single press changes volume after the double-press interval. A double press runs the selected action without changing volume; holding changes volume. Media players are controlled through MPRIS. Volume applies to the current system output, capped at 100%. Bluetooth and battery status are not implemented yet.

## Running and development

The app appears in the KDE menu as **FrameDock** / **Снимки** and starts at login. Internal paths and the `framedock` launcher are preserved for upgrading existing installations.

```bash
python3 run.py                 # open
python3 run.py --background    # start in the tray
python3 run.py --refresh       # refresh the running instance
python3 run.py --restart       # restart
python3 run.py --quit          # quit
python3 run.py --ocr           # index text in pending screenshots and exit
python3 run.py --ocr-reindex   # rebuild the screenshot text index and exit
python3 run.py --snapshot PATH # full verified backup: database + photos
python3 run.py --restore ZIP DEST # restore a full snapshot into a new directory
python3 run.py --install       # install or update for the current user
python3 run.py --desktop-folder # create Desktop/FrameDock shortcuts
python3 run.py --diagnostics   # print local diagnostics
python3 run.py --version       # print version
```

Fedora dependencies: `python3-pyside6`, `python3-dbus`, `python3-evdev`, `spectacle`, `ffmpeg`, `gstreamer1-plugins-base`, `pipewire-gstreamer`, `wl-clipboard`, `pulseaudio-utils`, `wireplumber`, `tesseract`, `tesseract-langpack-eng`, `tesseract-langpack-rus`. Ukrainian OCR also uses `tesseract-langpack-ukr` when it is installed. Optional recording through OBS needs `obs-studio`.

```bash
./check.sh                       # compile, run every test, validate the desktop entry
PYTHONPATH=. python3 -m unittest discover -s tests -v
FRAMEDOCK_HOME=/tmp/screenshot-preview python3 run.py --render /tmp/gallery.png
FRAMEDOCK_HOME=/tmp/screenshot-preview python3 run.py --page themes --render /tmp/themes.png
```

### RPM package

The repository can build a self-contained noarch RPM without root:

```bash
./packaging/build-rpm.sh
sudo dnf install dist/framedock-2.21.0-1.fc44.noarch.rpm
```

The package installs `/usr/bin/framedock`, the application under `/usr/share/framedock`, a desktop entry, an icon and AppStream metadata. It requires `python3-pyside6`, `tesseract`, and the English and Russian Tesseract language packs; KDE, Spectacle, MPRIS and G435 support are recommended. The RPM and the per-user installation share the same `~/.local/share/framedock` data directory, so settings, the library and backups carry over. Build artifacts are written to `dist/`.

The installer removes stale Python/assets from older versions while leaving unrelated user files alone.

## License

Apache License 2.0. Copyright 2026 Nikita Morozovskyi. See [LICENSE](LICENSE).

## Русский

Интерфейс по умолчанию английский. Русский и украинский включаются в **Настройки → Дополнительно → Язык**; после смены нужно перезапустить приложение. **F7** начинает и останавливает запись экрана без клика по монитору. В **Настройки → Основные → Способ записи** можно выбрать OBS. На Wayland F7 всё равно начинает запись сразу, без окна OBS и без выбора монитора. Короткий звук значит, что запись пошла, второй звук — что запись остановлена. Новая тема по умолчанию — **Студия**: тёплый графит, кремовый текст и янтарный акцент; светлый вариант — **Холст**. Меню **⋯** рядом с поиском содержит **Обновить библиотеку** (Ctrl+R), **Открыть папку со снимками** и **Хранилище и дубликаты**; в шапке видны название раздела и число снимков в нём. Поиск работает без учёта регистра, включая кириллицу и теги. Поиск также ищет по тексту, распознанному на снимках локально через Tesseract; индексация идёт в фоне, прогресс и переиндексация — в **Настройки → Дополнительно**, а `--ocr` индексирует очередь из терминала. Навигация — один активный раздел в левом сайдбаре, без комбинирования. **Библиотека**: **Недавние** с выбором периода (неделя, месяц, 6 месяцев, год), **Медиа**, **Видео**, **Несортированные**, **Избранное**, **Корзина**. Медиа держит снимки и записи в одном порядке по дате; у видео на карточке есть метка и кнопка воспроизведения. **Коллекции** — свои папки; выбор коллекции заменяет текущий раздел библиотеки. Активный раздел подсвечен, остальные сняты, сайдбар прокручивается так, чтобы подсвеченный пункт был виден. Миниатюры заполняют карточку целиком (обрезка по центру), а очень высокие или широкие снимки показываются полностью. В подписи карточки — название, время, первый тег и звезда избранного. Новые файлы в папке снимков появляются сразу, без ожидания периодического сканирования. Кнопка **+** создаёт коллекцию, кнопка с карандашом открывает менеджер коллекций с созданием, счётчиками, переименованием и удалением; при удалении снимки остаются в «Без коллекции». Пункт **Новая коллекция…** в меню переноса создаёт коллекцию и сразу кладёт туда выбранные снимки. Выбранные снимки добавляются в коллекцию через пункт **В коллекцию** в панели группового выбора или контекстном меню. Правая панель плавно выезжает при выделении, колонки галереи при этом не перестраиваются, а без выделения сетка занимает всю ширину; кнопка с галочкой включает режим выбора, в котором карточки отмечаются кликом, а в панели доступны избранное, теги, перенос в коллекцию и корзина. Старые снимки без коллекции собраны в **Local**, поэтому **Unsorted** остаётся только для новых неразобранных снимков. В инспекторе видны источник, дата, коллекция, звезда избранного, заметки, теги и копирование текста; у снимков, импортированных прошлыми версиями, сохраняется ссылка **Открыть источник**. У заметок есть счётчик, очистка и индикатор «Сохранено», они участвуют в поиске. Фильтр **Избранное** показывает отмеченные снимки из всех коллекций. Кнопка с карандашом открывает редактор: прямоугольник, стрелка, текст, пикселизация и непрозрачное **скрытие**; сохраняется отдельная копия, оригинал не меняется. Для паролей и токенов используй именно непрозрачное скрытие. В **Настройки → Дополнительно → Папка на рабочем столе** создаётся `~/Desktop/FrameDock` со ссылками на снимки и резервные копии. Теги вводятся в инспекторе через запятую, кнопка **Теги** рядом с поиском фильтрует галерею по одному тегу. При выборе нескольких снимков поле тегов открывает массовый редактор: отмеченные теги применяются ко всем, снятые удаляются. В меню **Теги** есть **Управление тегами…** — переименование, объединение с существующим тегом и удаление со всех снимков. Меню **⋯** (и **Настройки → Резервные копии**) открывает **Хранилище и дубликаты**: размер снимков, корзины, кэша миниатюр, базы данных и резервных копий, свободное место и точные совпадения по SHA-256. Там же можно очистить кэш, создать **полный бэкап** (база + фотографии + SHA-256 manifest) и восстановить его в новую папку. Полные бэкапы из приложения сохраняются в `~/.local/share/framedock/backups`, там хранятся два последних `full-*.zip`; архивы в других папках не трогаются. «Оставить новый» объединяет теги, избранное и заметки в новый снимок, а старые файлы отправляет в корзину — окончательное удаление только после очистки корзины. В корзине кнопка с урной и пункт контекстного меню удаляют снимки с диска навсегда после подтверждения; файл, который не удалось удалить, остаётся в корзине для повтора. При запуске создаётся не больше одной резервной копии **базы** в день; хранятся семь последних копий в `~/.local/share/framedock/backups`. Это только метаданные. Полный снимок с фотографиями: `python3 run.py --snapshot PATH`, восстановление: `python3 run.py --restore ZIP DEST` или кнопки в «Хранилище и дубликаты». Перед обновлением бэкап базы проверяется; при ошибке приложение не запускается без явного `FRAMEDOCK_ALLOW_UNSAFE_MIGRATION=1`. Повреждённый `settings.json` резервируется рядом с исходным, приложение запускается с безопасными настройками. Настройки разделены на **Основные**, **Оформление** (темы, акцент, размер карточек), **Резервные копии**, **Наушники** и **Дополнительно**; всё применяется сразу, кнопок «Сохранить» нет. Горячие клавиши снимков: **F10** (работает и с зажатыми Shift/Ctrl/Alt и их сочетаниями) — весь экран, **F9** — встроенный выбор области с замороженным кадром, **F8** — снимок с просмотром, **Meta+Shift+V** — вставить картинку из буфера. Кнопка **Снимок** — split-кнопка: основная часть снимает экран, стрелка открывает меню режимов. В окне: **Ctrl+F** — поиск, **Ctrl+R** — обновить библиотеку, **Esc** — очистить поиск или выделение, **Delete** — в корзину, **Enter** или **пробел** — открыть снимок. Просмотр открывается прямо в окне: картинка вырастает из карточки и при закрытии уезжает обратно. **Зажми левую кнопку мыши** на картинке — она приблизится и будет следовать за мышью, отпусти — вернётся. Колесо плавно масштабирует под курсором, двойной клик или **1** — 100%, **0** — вписать. Стрелки, PageUp/PageDown, боковые стрелки и кнопки мыши «назад/вперёд» листают снимки, соседние загружаются заранее. Круглые кнопки справа сверху: избранное, копировать, редактировать, открыть в другой программе, в корзину. **F** — избранное, **C** — копировать, **Delete** — в корзину с переходом к следующему; **Esc**, пробел, правая кнопка или клик мимо картинки закрывают просмотр. **Ctrl+колесо** в галерее меняет размер карточек; анимации идут с частотой экрана (например, 120 Гц), а не 60 кадров. После удаления в корзину появляется уведомление с кнопкой **Отменить**. Карточки можно перетаскивать из галереи в Telegram, браузер или файловый менеджер — файл всегда копируется. Поиск срабатывает после короткой паузы в наборе. Кнопка сортировки переключает «Сначала новые» / «Сначала старые», кнопка «По датам» включает и выключает группировку по дням; оба выбора запоминаются. Ориентация EXIF учитывается в миниатюрах, просмотрщике, копировании и обрезке. Файлы PNG, JPEG и WebP можно перетащить в галерею: они копируются в папку снимков, повторный импорт пропускается. Пустые списки объясняют активный фильтр и предлагают действие. Размер и положение окна запоминаются. Диагностика: `python3 run.py --diagnostics`. RPM-пакет собирается командой `./packaging/build-rpm.sh` и устанавливается через `sudo dnf install dist/framedock-2.21.0-1.fc44.noarch.rpm`; он требует `tesseract` и языковые пакеты `eng`/`rus` и использует тот же каталог данных. **Настройки → Резервные копии** — полная копия библиотеки по расписанию (каждый день, раз в неделю или раз в месяц) в выбранную папку, лучше на другой диск или флешку; там хранятся две последние копии `FrameDock-full-*.zip`, чужие файлы не трогаются. Если диск не подключён, приложение один раз напомнит и попробует позже; если папка на том же диске, что и снимки, — предупредит. Безопасность: каталог данных `0700`, база, настройки и бэкапы `0600`, новые файлы создаются с `umask 077`; входящих сетевых портов нет, сетевых запросов приложение не делает, перед обновлением создаётся отдельная резервная копия `pre-*`. Это локальный контроль доступа, а не шифрование: для защиты от посторонних на уровне диска используй шифрование домашнего каталога.

Interfaces used: [Spectacle](https://docs.kde.org/trunk_kf6/en/spectacle/spectacle/starting.html), [KGlobalAccel](https://api.kde.org/kglobalaccel.html).
