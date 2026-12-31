from __future__ import annotations
import hashlib
import json
from contextlib import contextmanager
import os
import re
import shutil
import sqlite3
import tempfile
import time
import uuid
import zipfile
from pathlib import Path

APP_ID = 'io.framedock.App'
IMAGE_EXT = {'.png', '.jpg', '.jpeg', '.webp'}
VIDEO_EXT = {'.mp4', '.webm', '.mkv'}
MEDIA_EXT = IMAGE_EXT | VIDEO_EXT
TAG_MAX_LENGTH = 32
TAG_MAX_COUNT = 50
COLLECTION_MAX_LENGTH = 48
SNAPSHOT_KEEP = 2
# Scheduled full backups to a folder the user picks (ideally another drive).
AUTO_BACKUP_PREFIX = 'FrameDock-full-'
AUTO_BACKUP_INTERVALS = (0, 1, 7, 30)
COLLECTION_COLORS = ['#e8b06a', '#5fd0c0', '#8ab4f8', '#f08a8a', '#c49af0', '#a8d08d', '#f2c94c', '#9aa3ad']
CAPTURE_SCOPES = {'fullscreen', 'current', 'activewindow'}
RECORD_FPS = {30, 60}
RECORD_ENGINES = {'builtin', 'obs'}
UI_LANGUAGES = {'en', 'ru', 'uk'}
SORT_ORDERS = {'newest', 'oldest'}
MEDIA_ACTIONS = {'Next', 'Previous', 'PlayPause', 'Volume', 'None'}
IMPORT_DIRS = {'Импорт', 'Import', 'Hub'}
# Settings left over from the removed Discord integration; dropped on load.
REMOVED_SETTINGS = ('category_id', 'hub_id', 'hub_enabled', 'quick_channel',
                    'quick_enabled', 'channels', 'legacy_import_dir')
DEFAULTS = {
    'capture_dir': str(Path.home() / 'Pictures' / 'FrameDock'),
    'theme': 'studio', 'tile_size':255, 'sort_order':'newest', 'group_by_day': True, 'accent_override':'', 'sound': True, 'capture_notification': False,
    'capture_scope': 'fullscreen', 'headset_enabled': True,
    'backup_dir': '', 'backup_days': 0,
    'double_interval': 350, 'volume_step': 5, 'player': 'auto',
    'up_action': 'Next', 'down_action': 'Previous',
    'shortcuts': {
        'capture': 'F10', 'capture_shift': 'Shift+F10', 'capture_ctrl': 'Ctrl+F10',
        'capture_ctrl_shift': 'Ctrl+Shift+F10', 'capture_alt': 'Alt+F10',
        'capture_shift_alt': 'Shift+Alt+F10',
        'capture_meta': 'Meta+F10', 'region': 'F9', 'review': 'F8',
        'clipboard': 'Meta+Shift+V', 'record': 'F7',
    },
    'record_fps': 60, 'record_engine': 'builtin', 'screencast_token': '',
    'recent_days': 30, 'language': 'en', 'window_geometry': '',
    'ocr_enabled': True, 'ocr_languages': '',
}

def load_image(path):
    """Read an image with EXIF orientation applied.

    Thumbnails and the viewer must agree on rotation, so every full-size read
    goes through this helper instead of QImage(path)/QPixmap(path).
    """
    from PySide6.QtGui import QImageReader
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    return reader.read()


def atomic_json(path: Path, value):
    """Write JSON atomically so an interrupted save cannot truncate settings."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix='.' + path.name + '.', suffix='.tmp', dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            fd = None
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
        path.chmod(0o600)
    except BaseException:
        if fd is not None:
            try: os.close(fd)
            except OSError: pass
        try: os.unlink(temp)
        except OSError: pass
        raise

def _as_bool(value, default):
    if isinstance(value, bool): return value
    if isinstance(value, (int, float)): return bool(value)
    if isinstance(value, str):
        value = value.strip().lower()
        if value in {'1', 'true', 'yes', 'on'}: return True
        if value in {'0', 'false', 'no', 'off', ''}: return False
    return default

def _as_int(value, default, low, high):
    if isinstance(value, bool): return default
    try: value = int(value)
    except (TypeError, ValueError): return default
    return max(low, min(high, value))

def _as_text(value, default=''):
    return value.strip() if isinstance(value, str) else default

def _as_choice(value, choices, default):
    return value if isinstance(value, str) and value in choices else default

def _as_id(value):
    value = str(value).strip() if isinstance(value, (str, int)) and not isinstance(value, bool) else ''
    return value if value.isdigit() else ''

def clean_tag_names(values):
    """Split, trim and de-duplicate tag names case-insensitively.

    Commas, semicolons and newlines separate tags, so the inspector can accept
    a natural comma-separated list.  The first spelling wins; ``Work`` and
    ``work`` are the same tag.
    """
    if isinstance(values, str):
        values = [values]
    cleaned = []
    seen = set()
    for raw in values or []:
        if raw is None:
            continue
        for piece in re.split(r'[,;\n]+', str(raw)):
            name = ' '.join(piece.strip().lstrip('#').split())
            if not name:
                continue
            if len(name) > TAG_MAX_LENGTH:
                raise ValueError(f'Тег длиннее {TAG_MAX_LENGTH} символов.')
            key = name.casefold()
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(name)
    if len(cleaned) > TAG_MAX_COUNT:
        raise ValueError(f'Можно добавить не больше {TAG_MAX_COUNT} тегов.')
    return cleaned

def clean_collection_name(value):
    name = ' '.join(str(value or '').strip().split())
    if not name:
        raise ValueError('Название коллекции не может быть пустым.')
    if len(name) > COLLECTION_MAX_LENGTH:
        raise ValueError(f'Название коллекции длиннее {COLLECTION_MAX_LENGTH} символов.')
    return name

def clean_collection_color(value):
    color = str(value or '').strip()
    if re.fullmatch(r'#[0-9a-fA-F]{6}', color):
        return color.lower()
    return COLLECTION_COLORS[0]

def _file_digest(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()

def _folder_size(path):
    total = 0
    count = 0
    try:
        for item in Path(path).rglob('*'):
            if not item.is_file():
                continue
            try:
                total += item.stat().st_size
                count += 1
            except OSError:
                continue
    except OSError:
        pass
    return total, count

def _sqlite_ok(path):
    try:
        connection = sqlite3.connect(str(path), timeout=5)
        try:
            return connection.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
        finally:
            connection.close()
    except (OSError, sqlite3.Error):
        return False

def backup_database(root, label):
    """Create and verify a consistent database backup before an upgrade."""
    root = Path(root)
    source = root / 'library.sqlite3'
    if not source.exists():
        return None
    folder = root / 'backups'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    try: os.chmod(folder, 0o700)
    except OSError: pass
    safe = re.sub(r'[^A-Za-z0-9._-]+', '-', str(label or 'pre-upgrade'))
    target = folder / (safe + '.sqlite3')
    if target.exists():
        try: os.chmod(target, 0o600)
        except OSError: pass
        if _sqlite_ok(target):
            return target
        try: target.rename(target.with_name(target.name + '.invalid'))
        except OSError: pass
    temporary = folder / ('.' + safe + '-' + uuid.uuid4().hex + '.tmp')
    try:
        source_db = sqlite3.connect(source)
        destination = sqlite3.connect(temporary)
        try:
            source_db.backup(destination)
        finally:
            destination.close(); source_db.close()
        with open(temporary, 'rb+') as handle:
            os.fsync(handle.fileno())
        if not _sqlite_ok(temporary):
            raise RuntimeError('Проверка целостности резервной копии не прошла.')
        os.chmod(temporary, 0o600)
        os.replace(temporary, target)
    except BaseException:
        try: temporary.unlink()
        except OSError: pass
        raise
    for old in sorted(folder.glob('pre-*.sqlite3'))[:-3]:
        try: old.unlink()
        except OSError: pass
    return target

def _stream_digest(handle):
    digest = hashlib.sha256()
    for chunk in iter(lambda: handle.read(1024 * 1024), b''):
        digest.update(chunk)
    return digest.hexdigest()

def restore_snapshot(archive, destination, progress=None):
    """Verify and restore a full snapshot into a new data directory."""
    archive = Path(archive)
    destination = Path(destination)
    if destination.exists() and any(destination.iterdir()):
        raise FileExistsError('Целевая папка не пуста.')
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with zipfile.ZipFile(archive) as bundle:
        if 'manifest.json' not in bundle.namelist():
            raise ValueError('В архиве нет manifest.json.')
        for name in bundle.namelist():
            parts = Path(name).parts
            if name.startswith('/') or '..' in parts:
                raise ValueError('Небезопасный путь в архиве.')
        manifest = json.loads(bundle.read('manifest.json'))
        database_info = manifest.get('database') or {}
        database_name = database_info.get('file') or 'library.sqlite3'
        if database_name not in bundle.namelist():
            raise ValueError('В архиве нет library.sqlite3.')
        if database_info.get('sha256'):
            with bundle.open(database_name) as handle:
                if _stream_digest(handle) != database_info['sha256']:
                    raise ValueError('Проверка SHA-256 базы не прошла.')
        notes_info = manifest.get('notes') or {}
        if notes_info.get('file') in bundle.namelist():
            with bundle.open(notes_info['file']) as handle:
                if notes_info.get('sha256') and _stream_digest(handle) != notes_info['sha256']:
                    raise ValueError('Проверка SHA-256 файла заметок не прошла.')
        files = manifest.get('files') or []
        for index, entry in enumerate(files):
            name = entry.get('snapshot')
            if not name or name not in bundle.namelist():
                raise ValueError('В архиве отсутствует файл: ' + str(name))
            with bundle.open(name) as handle:
                digest = _stream_digest(handle)
            if digest != entry.get('sha256'):
                raise ValueError('Проверка SHA-256 не прошла: ' + name)
            if progress: progress(index + 1, len(files), 'Проверка снимка')
        temporary = Path(tempfile.mkdtemp(prefix='framedock-restore-', dir=str(destination.parent)))
        created = not destination.exists()
        try:
            # Only the small metadata files go through the temporary folder;
            # photos stream straight to their destination so a restore needs
            # roughly one copy of free space, not two.
            for name in ('library.sqlite3', 'settings.json', 'notes.json'):
                if name in bundle.namelist():
                    bundle.extract(name, temporary)
            destination.mkdir(parents=True, exist_ok=True, mode=0o700)
            photos = destination / 'photos'
            photos.mkdir(parents=True, exist_ok=True, mode=0o700)
            db_path = destination / 'library.sqlite3'
            shutil.copy2(temporary / 'library.sqlite3', db_path)
            os.chmod(db_path, 0o600)
            settings = temporary / 'settings.json'
            if settings.exists():
                try:
                    values = json.loads(settings.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    values = {}
                values['capture_dir'] = str(photos)
                atomic_json(destination / 'settings.json', values)
            if (temporary / 'notes.json').exists():
                shutil.copy2(temporary / 'notes.json', destination / 'notes.json')
                os.chmod(destination / 'notes.json', 0o600)
            restored = 0
            for index, entry in enumerate(files):
                target = photos / Path(entry['snapshot']).name
                with bundle.open(entry['snapshot']) as source, open(target, 'wb') as handle:
                    shutil.copyfileobj(source, handle, 1024 * 1024)
                os.chmod(target, 0o600)
                restored += 1
                if progress: progress(index + 1, len(files), 'Восстановление')
            connection = sqlite3.connect(db_path)
            try:
                for entry in files:
                    target = photos / Path(entry['snapshot']).name
                    connection.execute('UPDATE images SET path=? WHERE id=?', (str(target.resolve()), entry['id']))
                if connection.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise ValueError('Восстановленная база не прошла quick_check.')
                connection.commit()
            finally:
                connection.close()
            progress and progress(len(files), len(files), 'Готово')
            return {'destination': str(destination), 'restored': restored,
                    'missing': manifest.get('missing') or [], 'manifest': manifest}
        except Exception:
            if created:
                shutil.rmtree(destination, ignore_errors=True)
            elif destination.exists():
                for child in destination.iterdir():
                    if child.is_dir(): shutil.rmtree(child, ignore_errors=True)
                    else:
                        try: child.unlink()
                        except OSError: pass
            raise
        finally:
            shutil.rmtree(temporary, ignore_errors=True)

class Config:
    def __init__(self, root=None):
        self.root = Path(root or os.environ.get('FRAMEDOCK_HOME') or Path.home() / '.local/share/framedock')
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        try: os.chmod(self.root, 0o700)
        except OSError: pass
        for folder in (self.root / 'backups', self.root / 'cache', self.root / 'cache' / 'thumbnails'):
            if folder.exists():
                try: os.chmod(folder, 0o700)
                except OSError: pass
        self.path = self.root / 'settings.json'
        self.recovered = False
        self.corrupt_backup = None
        self.data = json.loads(json.dumps(DEFAULTS))
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding='utf-8'))
                if not isinstance(raw, dict): raise ValueError('settings root must be an object')
                self.data.update(raw)
            except (OSError, UnicodeError, ValueError):
                # Never let a damaged settings file prevent the app from starting.
                self.recovered = True
                backup = self.path.with_name('settings.corrupt-' + time.strftime('%Y%m%d-%H%M%S') + '.json')
                try:
                    shutil.copy2(self.path, backup)
                    self.corrupt_backup = backup
                except OSError:
                    pass
        self.data = self._validated(self.data)
        if self.recovered:
            try: self.save()
            except OSError: pass
    def _validated(self, data):
        data = dict(data)
        capture_dir = _as_text(data.get('capture_dir'))
        data['capture_dir'] = capture_dir or DEFAULTS['capture_dir']
        data['theme'] = _as_text(data.get('theme')) or DEFAULTS['theme']
        data['tile_size'] = _as_int(data.get('tile_size'), DEFAULTS['tile_size'], 160, 480)
        data['sort_order'] = _as_choice(data.get('sort_order'), SORT_ORDERS, DEFAULTS['sort_order'])
        accent = _as_text(data.get('accent_override'))
        data['accent_override'] = accent if re.fullmatch(r'#[0-9a-fA-F]{6}', accent) else ''
        for key in REMOVED_SETTINGS:
            data.pop(key, None)
        for key in ('sound', 'capture_notification', 'headset_enabled', 'group_by_day', 'ocr_enabled'):
            data[key] = _as_bool(data.get(key), DEFAULTS[key])
        data['capture_scope'] = _as_choice(data.get('capture_scope'), CAPTURE_SCOPES, DEFAULTS['capture_scope'])
        data['double_interval'] = _as_int(data.get('double_interval'), DEFAULTS['double_interval'], 150, 600)
        data['volume_step'] = _as_int(data.get('volume_step'), DEFAULTS['volume_step'], 1, 15)
        data['player'] = _as_text(data.get('player')) or DEFAULTS['player']
        data['up_action'] = _as_choice(data.get('up_action'), MEDIA_ACTIONS, DEFAULTS['up_action'])
        data['down_action'] = _as_choice(data.get('down_action'), MEDIA_ACTIONS, DEFAULTS['down_action'])
        try: recent_days=int(data.get('recent_days',30))
        except (TypeError,ValueError): recent_days=30
        data['recent_days'] = recent_days if recent_days in (7,30,180,365) else 30
        language = str(data.get('language', '')).strip().lower()
        data['language'] = language if language in UI_LANGUAGES else DEFAULTS['language']
        data['record_fps'] = _as_int(data.get('record_fps'), DEFAULTS['record_fps'], 30, 60)
        if data['record_fps'] not in RECORD_FPS:
            data['record_fps'] = DEFAULTS['record_fps']
        data['record_engine'] = _as_choice(data.get('record_engine'), RECORD_ENGINES, DEFAULTS['record_engine'])
        data['screencast_token'] = _as_text(data.get('screencast_token'))[:512]
        languages = _as_text(data.get('ocr_languages')).replace(',', '+').replace(' ', '')
        data['ocr_languages'] = languages if re.fullmatch(r'[a-z0-9_+]{0,64}', languages) else ''
        data['window_geometry'] = _as_text(data.get('window_geometry'))
        data['backup_dir'] = _as_text(data.get('backup_dir'))
        try: backup_days = int(data.get('backup_days', 0))
        except (TypeError, ValueError): backup_days = 0
        data['backup_days'] = backup_days if backup_days in AUTO_BACKUP_INTERVALS else 0
        shortcuts = data.get('shortcuts') if isinstance(data.get('shortcuts'), dict) else {}
        legacy = {'capture': 'F10', 'region': 'Shift+F10', 'review': 'Ctrl+F10', 'quick': 'Ctrl+Shift+F10'}
        if '|' in _as_text(shortcuts.get('capture')) or (
                all(_as_text(shortcuts.get(key)) == value for key, value in legacy.items())
                and not _as_text(shortcuts.get('clipboard'))):
            shortcuts = {}
        # Ctrl+Alt+F10 is a Linux VT switch, not a safe application shortcut.
        if _as_text(shortcuts.get('clipboard')) in ('Ctrl+Alt+F10', 'Ctrl+C+F10'):
            shortcuts['clipboard'] = 'Meta+Shift+V'
        shortcuts.pop('capture_ctrl_shift_alt', None)
        data['shortcuts'] = {
            key: (_as_text(shortcuts.get(key)) or default)
            for key, default in DEFAULTS['shortcuts'].items()
        }
        return data
    def get(self, key, default=None):
        return self.data.get(key, default)
    def save(self, **kwargs):
        self.data.update(kwargs)
        self.data = self._validated(self.data)
        atomic_json(self.path, self.data)
    @property
    def captures(self):
        p = Path(self.get('capture_dir')).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        return p

class Library:
    def __init__(self, root):
        self.path = Path(root) / 'library.sqlite3'
        with self.connect() as db:
            db.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS images (
                id TEXT PRIMARY KEY, path TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL, created REAL NOT NULL, source TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'inbox', title TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '', channel TEXT NOT NULL DEFAULT '',
                message_id TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
                attempts INTEGER NOT NULL DEFAULT 0, retry_at REAL NOT NULL DEFAULT 0,
                origin TEXT UNIQUE, previous_status TEXT NOT NULL DEFAULT 'inbox',
                collection_id TEXT NOT NULL DEFAULT '',
                favorite INTEGER NOT NULL DEFAULT 0,
                source_url TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS status_created ON images(status, created);
            CREATE TABLE IF NOT EXISTS collections (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                key TEXT NOT NULL UNIQUE,
                color TEXT NOT NULL DEFAULT '#e8b06a',
                position INTEGER NOT NULL DEFAULT 0,
                created REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS library_revision (id INTEGER PRIMARY KEY, value INTEGER NOT NULL);
            INSERT OR IGNORE INTO library_revision VALUES(1,0);
            CREATE TRIGGER IF NOT EXISTS images_insert_revision AFTER INSERT ON images BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;
            CREATE TRIGGER IF NOT EXISTS images_update_revision AFTER UPDATE ON images BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;
            CREATE TRIGGER IF NOT EXISTS images_delete_revision AFTER DELETE ON images BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;
            CREATE TABLE IF NOT EXISTS tags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                key TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS image_tags (
                image_id TEXT NOT NULL,
                tag_id INTEGER NOT NULL,
                PRIMARY KEY(image_id, tag_id)
            );
            CREATE INDEX IF NOT EXISTS image_tags_tag ON image_tags(tag_id, image_id);
            CREATE TABLE IF NOT EXISTS image_text (
                image_id TEXT PRIMARY KEY,
                text TEXT NOT NULL DEFAULT '',
                search_text TEXT NOT NULL DEFAULT '',
                language TEXT NOT NULL DEFAULT '',
                source_mtime REAL NOT NULL DEFAULT 0,
                indexed_at REAL NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0,
                error TEXT NOT NULL DEFAULT ''
            );
            CREATE TRIGGER IF NOT EXISTS tags_insert_revision AFTER INSERT ON tags BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;
            CREATE TRIGGER IF NOT EXISTS tags_delete_revision AFTER DELETE ON tags BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;
            CREATE TRIGGER IF NOT EXISTS image_tags_insert_revision AFTER INSERT ON image_tags BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;
            CREATE TRIGGER IF NOT EXISTS image_tags_delete_revision AFTER DELETE ON image_tags BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;
            CREATE TRIGGER IF NOT EXISTS collections_insert_revision AFTER INSERT ON collections BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;
            CREATE TRIGGER IF NOT EXISTS collections_update_revision AFTER UPDATE ON collections BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;
            CREATE TRIGGER IF NOT EXISTS collections_delete_revision AFTER DELETE ON collections BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;
            ''')
            columns = {row[1] for row in db.execute('PRAGMA table_info(images)')}
            for name, definition in [
                ('collection_id', "TEXT NOT NULL DEFAULT ''"),
                ('favorite', 'INTEGER NOT NULL DEFAULT 0'),
                ('source_url', "TEXT NOT NULL DEFAULT ''"),
            ]:
                if name not in columns:
                    db.execute(f'ALTER TABLE images ADD COLUMN {name} {definition}')
            if 'rating' in columns:
                try: db.execute('ALTER TABLE images DROP COLUMN rating')
                except sqlite3.OperationalError: pass
            db.execute('CREATE INDEX IF NOT EXISTS collection_created ON images(collection_id, created)')
            db.execute('CREATE INDEX IF NOT EXISTS favorite_created ON images(favorite, created)')
            # Discord delivery was removed: nothing may stay stuck in a send state.
            pending = "('queued','sending','failed','uncertain')"
            db.execute(f"UPDATE images SET status='inbox', error='' WHERE status IN {pending}")
            db.execute(f"UPDATE images SET previous_status='inbox' WHERE previous_status IN {pending}")
        # Keep one pager open: otherwise every short read tears down and rebuilds
        # WAL shared-memory files, causing needless disk writes while idle.
        try: self.path.chmod(0o600)
        except OSError: pass
        backups = self.path.parent / 'backups'
        try:
            for backup in backups.glob('*.sqlite3'):
                backup.chmod(0o600)
        except OSError:
            pass
        self._anchor=sqlite3.connect(self.path,check_same_thread=False)
        self._anchor.execute('SELECT id FROM images LIMIT 1').fetchall()
        self._migrate_local_collection()
    def _migrate_local_collection(self):
        """Move pre-collections photos into Local once; new captures stay Unsorted."""
        with self.connect() as db:
            if db.execute("SELECT 1 FROM meta WHERE key='local_collection_migrated'").fetchone():
                return
            count = db.execute("SELECT COUNT(*) FROM images WHERE collection_id=''").fetchone()[0]
        collection_id = None
        if count:
            collection_id = self.ensure_collection('Local', '#9aa3ad')
        with self.connect() as db:
            if collection_id:
                db.execute('UPDATE collections SET position=-1 WHERE id=?', (collection_id,))
                db.execute("UPDATE images SET collection_id=? WHERE collection_id=''", (collection_id,))
            db.execute("INSERT OR REPLACE INTO meta VALUES('local_collection_migrated','1')")
    def close(self):
        if getattr(self,'_anchor',None) is not None:
            self._anchor.close();self._anchor=None
    def __del__(self):
        self.close()
    def snapshot(self, destination, progress=None):
        """Create a verified portable full snapshot (database + original files)."""
        destination = Path(destination).expanduser()
        if destination.exists():
            raise FileExistsError('Файл снимка уже существует.')
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.connect() as db:
            rows = [dict(row) for row in db.execute('SELECT * FROM images ORDER BY created')]
        temporary = Path(tempfile.mkdtemp(prefix='framedock-snapshot-', dir=str(destination.parent)))
        try:
            database = temporary / 'library.sqlite3'
            source_db = sqlite3.connect(self.path)
            target_db = sqlite3.connect(database)
            try:
                source_db.backup(target_db)
            finally:
                target_db.close(); source_db.close()
            photos = temporary / 'photos'; photos.mkdir(mode=0o700)
            entries = []; missing = []; size = 0
            for index, row in enumerate(rows):
                source = Path(row['path'])
                if not source.exists() or not source.is_file():
                    missing.append({'id': row['id'], 'path': str(source)})
                    continue
                suffix = source.suffix.lower() or '.bin'
                name = row['id'] + suffix
                target = photos / name
                shutil.copy2(source, target)
                os.chmod(target, 0o600)
                digest = _file_digest(target)
                total = target.stat().st_size
                size += total
                entries.append({'id': row['id'], 'name': row['name'], 'snapshot': 'photos/' + name,
                                'sha256': digest, 'size': total})
                if progress: progress(index + 1, len(rows), row['name'])
            settings = self.path.parent / 'settings.json'
            if settings.exists(): shutil.copy2(settings, temporary / 'settings.json')
            notes = self.path.parent / 'notes.json'
            notes_info = None
            if notes.exists():
                shutil.copy2(notes, temporary / 'notes.json')
                os.chmod(temporary / 'notes.json', 0o600)
                notes_info = {'file': 'notes.json', 'sha256': _file_digest(notes),
                              'size': notes.stat().st_size}
            manifest = {'app': 'FrameDock', 'version': __import__('framedock').__version__,
                        'created': time.time(), 'images': len(rows), 'present': len(entries),
                        'missing': missing, 'bytes': size, 'files': entries,
                        'database': {'file': 'library.sqlite3', 'sha256': _file_digest(database),
                                     'size': database.stat().st_size},
                        'notes': notes_info}
            (temporary / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
            os.chmod(temporary / 'manifest.json', 0o600)
            temporary_zip = destination.with_name('.' + destination.name + '.part')
            try:
                with zipfile.ZipFile(temporary_zip, 'w', zipfile.ZIP_DEFLATED, allowZip64=True) as bundle:
                    bundle.write(database, 'library.sqlite3')
                    if (temporary / 'settings.json').exists(): bundle.write(temporary / 'settings.json', 'settings.json')
                    if (temporary / 'notes.json').exists(): bundle.write(temporary / 'notes.json', 'notes.json')
                    for entry in entries:
                        bundle.write(temporary / entry['snapshot'], entry['snapshot'], compress_type=zipfile.ZIP_STORED)
                    bundle.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
                os.chmod(temporary_zip, 0o600)
                os.replace(temporary_zip, destination)
            except BaseException:
                try: temporary_zip.unlink()
                except OSError: pass
                raise
            pruned = []
            try:
                inside_backups = destination.resolve().parent == (self.path.parent / 'backups').resolve()
            except OSError:
                inside_backups = False
            if inside_backups and destination.name.startswith('full-'):
                pruned = self.prune_snapshots()
            return {'path': str(destination), 'images': len(rows), 'present': len(entries),
                    'missing': missing, 'bytes': size, 'manifest': manifest, 'pruned': pruned}
        finally:
            shutil.rmtree(temporary, ignore_errors=True)
    def backup_if_due(self, keep=7):
        """Create at most one database backup per day and prune old copies.

        The backup uses SQLite's online backup API, so it is safe while the
        running app keeps writing.  A temporary file plus rename avoids leaving
        a half-written backup after a crash.
        """
        folder = self.path.parent / 'backups'
        target = folder / ('library-' + time.strftime('%Y%m%d') + '.sqlite3')
        if target.exists():
            try: os.chmod(target, 0o600)
            except OSError: pass
            if _sqlite_ok(target):
                return target
            try: target.rename(target.with_name(target.name + '.invalid'))
            except OSError: pass
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        try: os.chmod(folder, 0o700)
        except OSError: pass
        temp = folder / ('.library-' + uuid.uuid4().hex + '.tmp')
        try:
            with self.connect() as source:
                destination = sqlite3.connect(temp)
                try:
                    source.backup(destination)
                finally:
                    destination.close()
            with open(temp, 'rb+') as handle:
                os.fsync(handle.fileno())
            os.chmod(temp, 0o600)
            os.replace(temp, target)
        except BaseException:
            try: temp.unlink()
            except OSError: pass
            raise
        backups = sorted(folder.glob('library-*.sqlite3'))
        for old in backups[:-keep]:
            try: old.unlink()
            except OSError: pass
        return target
    def integrity(self):
        with self.connect() as db:
            return db.execute('PRAGMA quick_check').fetchone()[0]
    def backup_stats(self):
        folder = self.path.parent / 'backups'
        def measure(pattern):
            total = count = 0
            for path in folder.glob(pattern):
                try:
                    total += path.stat().st_size
                    count += 1
                except OSError:
                    continue
            return total, count
        total, count = measure('library-*.sqlite3')
        snapshot_bytes, snapshot_files = measure('full-*.zip')
        return {'backup_bytes': total, 'backup_files': count,
                'snapshot_bytes': snapshot_bytes, 'snapshot_files': snapshot_files}
    def auto_backup_due(self, folder, days, now=None):
        """True when a scheduled full backup into *folder* should run now."""
        if not str(folder or '').strip() or days not in AUTO_BACKUP_INTERVALS or days <= 0:
            return False
        try: last = float(self.meta('auto_backup_last') or 0)
        except ValueError: last = 0
        # An hour of slack so a daily backup does not drift later every day.
        return (now or time.time()) - last >= days * 86400 - 3600
    def auto_backup(self, folder, keep=SNAPSHOT_KEEP, progress=None):
        """Write a verified full snapshot into *folder* and keep its newest *keep* copies.

        Only archives this feature created (``FrameDock-full-*.zip``) are ever
        pruned; anything else in the folder is left alone.
        """
        folder = Path(folder).expanduser()
        if not folder.is_dir() or not os.access(folder, os.W_OK):
            raise FileNotFoundError(str(folder))
        cutoff = time.time() - 86400
        for leftover in list(folder.glob('.' + AUTO_BACKUP_PREFIX + '*.part')) + list(folder.glob('framedock-snapshot-*')):
            try:
                if leftover.stat().st_mtime < cutoff:
                    shutil.rmtree(leftover) if leftover.is_dir() else leftover.unlink()
            except OSError:
                pass
        target = folder / (AUTO_BACKUP_PREFIX + time.strftime('%Y-%m-%d') + '.zip')
        if target.exists():
            target = folder / (AUTO_BACKUP_PREFIX + time.strftime('%Y-%m-%d-%H%M%S') + '.zip')
        result = self.snapshot(target, progress)
        self.set_meta('auto_backup_last', str(time.time()))
        self.set_meta('auto_backup_path', str(target))
        removed = []
        archives = sorted(folder.glob(AUTO_BACKUP_PREFIX + '*.zip'), key=lambda path: path.stat().st_mtime)
        for old in archives[:-keep] if keep > 0 else []:
            try:
                old.unlink(); removed.append(str(old))
            except OSError:
                continue
        result['pruned'] = removed
        return result
    def prune_snapshots(self, keep=SNAPSHOT_KEEP):
        """Keep only the newest full snapshots in the app's own backups folder.

        Archives saved anywhere else are the user's business and never touched.
        """
        folder = self.path.parent / 'backups'
        try:
            archives = sorted(folder.glob('full-*.zip'), key=lambda path: path.stat().st_mtime)
        except OSError:
            return []
        removed = []
        for old in archives[:-keep] if keep > 0 else archives:
            try:
                old.unlink()
                removed.append(str(old))
            except OSError:
                continue
        return removed
    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        # SQLite's LIKE only folds ASCII; this function makes search Unicode-aware.
        db.create_function('casefold', 1, lambda value: str(value or '').casefold(), deterministic=True)
        try:
            with db:
                yield db
        finally:
            db.close()
    def add(self, path, source='screenshot', status='inbox', origin=None, created=None):
        path = Path(path).resolve()
        item_id = uuid.uuid4().hex
        with self.connect() as db:
            row = db.execute('SELECT id FROM images WHERE path=?', (str(path),)).fetchone()
            if row:
                return row['id']
            if origin:
                taken = db.execute('SELECT id FROM images WHERE origin=?', (origin,)).fetchone()
                if taken:
                    raise ValueError('Этот файл уже есть в библиотеке.')
            db.execute('INSERT INTO images(id,path,name,created,source,status,origin) VALUES(?,?,?,?,?,?,?)',
                       (item_id, str(path), path.name, created or path.stat().st_mtime, source, status, origin))
        if path.suffix.lower() in VIDEO_EXT:
            # Recordings have no screenshot text; mark them indexed so OCR stays idle.
            try:
                mtime = path.stat().st_mtime
            except OSError:
                mtime = 0
            self.ocr_save(item_id, '', source_mtime=mtime)
        return item_id
    def _attach_tags(self, db, rows):
        if not rows:
            return
        ids = [row['id'] for row in rows]
        mapping = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            marks = ','.join('?' for _ in chunk)
            for tag_row in db.execute(
                f'''SELECT image_tags.image_id, tags.name
                    FROM image_tags JOIN tags ON tags.id=image_tags.tag_id
                    WHERE image_tags.image_id IN ({marks})
                    ORDER BY tags.key''', chunk):
                mapping.setdefault(tag_row['image_id'], []).append(tag_row['name'])
        for row in rows:
            row['tags'] = mapping.get(row['id'], [])
    def _attach_text(self, db, rows, limit=400, query=''):
        if not rows:
            return
        ids = [row['id'] for row in rows]
        mapping = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            marks = ','.join('?' for _ in chunk)
            # Without a query the preview only shows the start of the text,
            # so there is no need to load whole OCR documents for every row.
            column = 'text' if query else f'substr(text, 1, {int(limit) * 4})'
            for text_row in db.execute(
                f'SELECT image_id, {column} FROM image_text WHERE image_id IN ({marks})',
                chunk,
            ):
                mapping[text_row['image_id']] = text_row[1]
        from .ocr import snippet
        for row in rows:
            row['ocr_snippet'] = snippet(mapping.get(row['id'], ''), limit, query)
    def get(self, item_id):
        with self.connect() as db:
            row = db.execute('SELECT * FROM images WHERE id=?', (item_id,)).fetchone()
            if not row:
                return None
            result = dict(row)
            self._attach_tags(db, [result])
            self._attach_text(db, [result])
            return result
    def rows(self, status='all', search='', order='newest', tag='', collection='', since=None):
        sql = 'SELECT * FROM images WHERE '
        params = []
        if status in ('all', 'recent', 'videos'): sql += "status!='trash'"
        elif status == 'favorites': sql += "favorite=1 AND status!='trash'"
        else:
            sql += 'status=?'; params.append(status)
        if status == 'videos':
            sql += ' AND (' + ' OR '.join('lower(path) LIKE ?' for _ in VIDEO_EXT) + ')'
            params += ['%' + ext for ext in sorted(VIDEO_EXT)]
        if search:
            terms = [term for term in str(search).casefold().split() if term]
            for term in terms:
                sql += (" AND (instr(casefold(name), ?) > 0 OR instr(casefold(title), ?) > 0"
                        " OR instr(casefold(description), ?) > 0"
                        " OR EXISTS (SELECT 1 FROM image_tags JOIN tags ON tags.id=image_tags.tag_id"
                        " WHERE image_tags.image_id=images.id AND instr(tags.key, ?) > 0)"
                        " OR EXISTS (SELECT 1 FROM image_text"
                        " WHERE image_text.image_id=images.id AND instr(image_text.search_text, ?) > 0))")
                params += [term] * 5
        if tag:
            sql += (" AND EXISTS (SELECT 1 FROM image_tags JOIN tags ON tags.id=image_tags.tag_id"
                    " WHERE image_tags.image_id=images.id AND tags.key=?)")
            params.append(str(tag).casefold())
        if collection == '__none__':
            sql += " AND collection_id=''"
        elif collection:
            sql += ' AND collection_id=?'
            params.append(str(collection))
        if since is not None:
            sql += ' AND created>=?'
            params.append(float(since))
        direction = 'ASC' if order == 'oldest' else 'DESC'
        with self.connect() as db:
            result = [dict(r) for r in db.execute(sql + f' ORDER BY created {direction}', params)]
            self._attach_tags(db, result)
            self._attach_text(db, result, query=search)
            return result
    def revision(self):
        with self.connect() as db:
            return db.execute('SELECT value FROM library_revision WHERE id=1').fetchone()[0]
    def counts(self):
        with self.connect() as db:
            return dict(db.execute('SELECT status,COUNT(*) FROM images GROUP BY status').fetchall())
    def favorite_count(self):
        with self.connect() as db:
            return db.execute("SELECT COUNT(*) FROM images WHERE favorite=1 AND status!='trash'").fetchone()[0]
    def recent_count(self, days):
        since=time.time()-int(days)*86400
        with self.connect() as db:
            return db.execute("SELECT COUNT(*) FROM images WHERE status!='trash' AND created>=?",(since,)).fetchone()[0]
    def video_count(self):
        clause = ' OR '.join('lower(path) LIKE ?' for _ in VIDEO_EXT)
        params = ['%' + ext for ext in sorted(VIDEO_EXT)]
        with self.connect() as db:
            return db.execute(f"SELECT COUNT(*) FROM images WHERE status!='trash' AND ({clause})", params).fetchone()[0]
    def update(self, item_id, **values):
        allowed = {'status','title','description','previous_status','favorite','source_url'}
        if not values or not set(values) <= allowed: raise ValueError('Invalid update')
        with self.connect() as db:
            db.execute('UPDATE images SET ' + ','.join(f'{k}=?' for k in values) + ' WHERE id=?', [*values.values(), item_id])
    def trash(self, ids):
        with self.connect() as db:
            for item_id in ids:
                db.execute("UPDATE images SET previous_status=status,status='trash' WHERE id=? AND status!='trash'", (item_id,))
    def restore(self, ids):
        with self.connect() as db:
            for item_id in ids:
                db.execute("UPDATE images SET status=previous_status WHERE id=? AND status='trash'", (item_id,))
    def tags(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                '''SELECT tags.name, tags.key, COUNT(image_tags.image_id) AS count
                   FROM tags JOIN image_tags ON image_tags.tag_id=tags.id
                   GROUP BY tags.id ORDER BY tags.key''')]
    def tags_for(self, item_id):
        with self.connect() as db:
            return [row['name'] for row in db.execute(
                '''SELECT tags.name FROM image_tags JOIN tags ON tags.id=image_tags.tag_id
                   WHERE image_tags.image_id=? ORDER BY tags.key''', (item_id,))]
    def set_tags(self, item_id, names):
        cleaned = clean_tag_names(names)
        with self.connect() as db:
            if not db.execute('SELECT 1 FROM images WHERE id=?', (item_id,)).fetchone():
                return []
            db.execute('DELETE FROM image_tags WHERE image_id=?', (item_id,))
            for name in cleaned:
                key = name.casefold()
                db.execute('INSERT OR IGNORE INTO tags(name,key) VALUES(?,?)', (name, key))
                tag = db.execute('SELECT id FROM tags WHERE key=?', (key,)).fetchone()
                db.execute('INSERT OR IGNORE INTO image_tags(image_id,tag_id) VALUES(?,?)', (item_id, tag['id']))
            db.execute('DELETE FROM tags WHERE id NOT IN (SELECT DISTINCT tag_id FROM image_tags)')
            return [row['name'] for row in db.execute(
                '''SELECT tags.name FROM image_tags JOIN tags ON tags.id=image_tags.tag_id
                   WHERE image_tags.image_id=? ORDER BY tags.key''', (item_id,))]
    def add_tag(self, item_id, name):
        return self.set_tags(item_id, self.tags_for(item_id) + [name])
    def remove_tag(self, item_id, name):
        cleaned = clean_tag_names([name])
        if not cleaned:
            return self.tags_for(item_id)
        key = cleaned[0].casefold()
        return self.set_tags(item_id, [tag for tag in self.tags_for(item_id) if tag.casefold() != key])
    def set_tags_many(self, ids, names):
        """Apply one exact tag set to every selected image in one transaction."""
        cleaned = clean_tag_names(names)
        wanted = {str(item_id) for item_id in ids}
        changed = 0
        with self.connect() as db:
            existing = {row['id'] for row in db.execute('SELECT id FROM images')}
            for item_id in wanted & existing:
                db.execute('DELETE FROM image_tags WHERE image_id=?', (item_id,))
                for name in cleaned:
                    key = name.casefold()
                    db.execute('INSERT OR IGNORE INTO tags(name,key) VALUES(?,?)', (name, key))
                    tag = db.execute('SELECT id FROM tags WHERE key=?', (key,)).fetchone()
                    db.execute('INSERT OR IGNORE INTO image_tags(image_id,tag_id) VALUES(?,?)', (item_id, tag['id']))
                changed += 1
            db.execute('DELETE FROM tags WHERE id NOT IN (SELECT DISTINCT tag_id FROM image_tags)')
        return changed
    def rename_tag(self, key, new_name):
        """Rename a tag or merge it into an existing tag with the same key."""
        cleaned = clean_tag_names(new_name)
        if not cleaned:
            raise ValueError('Название тега не может быть пустым.')
        name = cleaned[0]
        source_key = str(key or '').casefold()
        target_key = name.casefold()
        with self.connect() as db:
            source = db.execute('SELECT id,name FROM tags WHERE key=?', (source_key,)).fetchone()
            if not source:
                return None
            if source_key == target_key:
                db.execute('UPDATE tags SET name=? WHERE id=?', (name, source['id']))
                return name
            target = db.execute('SELECT id,name FROM tags WHERE key=?', (target_key,)).fetchone()
            if target:
                db.execute('INSERT OR IGNORE INTO image_tags(image_id,tag_id) SELECT image_id,? FROM image_tags WHERE tag_id=?',
                           (target['id'], source['id']))
                db.execute('DELETE FROM image_tags WHERE tag_id=?', (source['id'],))
                db.execute('DELETE FROM tags WHERE id=?', (source['id'],))
                return target['name']
            db.execute('UPDATE tags SET name=?, key=? WHERE id=?', (name, target_key, source['id']))
            return name
    def delete_tag(self, key):
        """Remove a tag and its links from every image."""
        normalized = str(key or '').casefold()
        with self.connect() as db:
            row = db.execute('SELECT id FROM tags WHERE key=?', (normalized,)).fetchone()
            if not row:
                return 0
            count = db.execute('SELECT COUNT(*) FROM image_tags WHERE tag_id=?', (row['id'],)).fetchone()[0]
            db.execute('DELETE FROM image_tags WHERE tag_id=?', (row['id'],))
            db.execute('DELETE FROM tags WHERE id=?', (row['id'],))
            return count
    def collections(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                '''SELECT collections.*,
                          (SELECT COUNT(*) FROM images
                           WHERE images.collection_id=collections.id AND images.status!='trash') AS count
                   FROM collections ORDER BY position, key'''
            )]
    def uncategorized_count(self):
        with self.connect() as db:
            return db.execute(
                "SELECT COUNT(*) FROM images WHERE collection_id='' AND status!='trash'"
            ).fetchone()[0]
    def add_collection(self, name, color=''):
        name = clean_collection_name(name)
        key = name.casefold()
        color = clean_collection_color(color)
        with self.connect() as db:
            if db.execute('SELECT 1 FROM collections WHERE key=?', (key,)).fetchone():
                raise ValueError('Коллекция с таким названием уже есть.')
            collection_id = uuid.uuid4().hex
            position = db.execute('SELECT COALESCE(MAX(position),-1)+1 FROM collections').fetchone()[0]
            db.execute('INSERT INTO collections(id,name,key,color,position,created) VALUES(?,?,?,?,?,?)',
                       (collection_id, name, key, color, position, time.time()))
        return collection_id
    def ensure_collection(self, name, color=''):
        key = clean_collection_name(name).casefold()
        for collection in self.collections():
            if collection['key'] == key:
                return collection['id']
        try:
            return self.add_collection(name, color)
        except ValueError:
            for collection in self.collections():
                if collection['key'] == key:
                    return collection['id']
            raise
    def organize_unsorted(self, name='Local', color='#9aa3ad'):
        """Move every photo without a collection into one named collection."""
        collection_id = self.ensure_collection(name, color)
        with self.connect() as db:
            db.execute('UPDATE collections SET position=-1 WHERE id=?', (collection_id,))
            cursor = db.execute("UPDATE images SET collection_id=? WHERE collection_id=''", (collection_id,))
        return collection_id, cursor.rowcount
    def rename_collection(self, collection_id, name):
        name = clean_collection_name(name)
        key = name.casefold()
        with self.connect() as db:
            if not db.execute('SELECT 1 FROM collections WHERE id=?', (collection_id,)).fetchone():
                return None
            if db.execute('SELECT 1 FROM collections WHERE key=? AND id!=?', (key, collection_id)).fetchone():
                raise ValueError('Коллекция с таким названием уже есть.')
            db.execute('UPDATE collections SET name=?, key=? WHERE id=?', (name, key, collection_id))
        return name
    def delete_collection(self, collection_id):
        """Delete a collection but keep its screenshots in Unsorted."""
        with self.connect() as db:
            count = db.execute('SELECT COUNT(*) FROM images WHERE collection_id=?', (collection_id,)).fetchone()[0]
            db.execute("UPDATE images SET collection_id='' WHERE collection_id=?", (collection_id,))
            db.execute('DELETE FROM collections WHERE id=?', (collection_id,))
        return count
    def set_collection(self, ids, collection_id):
        wanted = {str(item_id) for item_id in ids}
        if not wanted:
            return 0
        collection_id = str(collection_id or '')
        with self.connect() as db:
            if collection_id and not db.execute('SELECT 1 FROM collections WHERE id=?', (collection_id,)).fetchone():
                raise ValueError('Коллекция не найдена.')
            changed = 0
            for item_id in wanted:
                cursor = db.execute('UPDATE images SET collection_id=? WHERE id=?', (collection_id, item_id))
                changed += cursor.rowcount
        return changed
    def merge_metadata(self, keep_id, source_ids):
        """Merge tags/favorite/notes/link/collection from duplicate rows."""
        keep = self.get(keep_id)
        if not keep:
            return {}
        sources = [row for row in (self.get(item_id) for item_id in source_ids if item_id != keep_id) if row]
        tags = list(keep.get('tags') or [])
        title = keep.get('title') or ''
        description = keep.get('description') or ''
        favorite = bool(keep.get('favorite'))
        source_url = keep.get('source_url') or ''
        collection = keep.get('collection_id') or ''
        merged_notes = 0
        for row in sources:
            for tag in row.get('tags') or []:
                if tag.casefold() not in {item.casefold() for item in tags}:
                    tags.append(tag)
            favorite = favorite or bool(row.get('favorite'))
            if not title and row.get('title'):
                title = row['title']
            if not source_url and row.get('source_url'):
                source_url = row['source_url']
            if not collection and row.get('collection_id'):
                collection = row['collection_id']
            note = row.get('description') or ''
            if note and note not in description:
                addition = ('\n\n[duplicate] ' if description else '') + note
                if len(description) + len(addition) <= 4096:
                    description += addition
                    merged_notes += 1
        self.update(keep_id, title=title, description=description, favorite=int(favorite), source_url=source_url)
        if tags:
            self.set_tags(keep_id, tags)
        if collection:
            self.set_collection([keep_id], collection)
        return {'tags': len(tags), 'notes': merged_notes, 'favorite': favorite, 'link': bool(source_url)}
    def ocr_available(self):
        from .ocr import binary
        return bool(binary())
    def ocr_languages(self, requested=''):
        from .ocr import resolve_languages
        return resolve_languages(requested)
    def ocr_stats(self):
        with self.connect() as db:
            total = db.execute("SELECT COUNT(*) FROM images WHERE status!='trash'").fetchone()[0]
            indexed = db.execute(
                "SELECT COUNT(*) FROM image_text JOIN images ON images.id=image_text.image_id"
                " WHERE images.status!='trash' AND image_text.indexed_at>0"
            ).fetchone()[0]
            text_images = db.execute(
                "SELECT COUNT(*) FROM image_text JOIN images ON images.id=image_text.image_id"
                " WHERE images.status!='trash' AND image_text.text!=''"
            ).fetchone()[0]
            errors = db.execute(
                "SELECT COUNT(*) FROM image_text JOIN images ON images.id=image_text.image_id"
                " WHERE images.status!='trash' AND image_text.error!=''"
            ).fetchone()[0]
            pending = db.execute(
                '''SELECT COUNT(*) FROM images LEFT JOIN image_text ON image_text.image_id=images.id
                   WHERE images.status!='trash' AND (
                     image_text.image_id IS NULL OR image_text.indexed_at=0 OR
                     (image_text.error!='' AND image_text.attempts<3))'''
            ).fetchone()[0]
            characters = db.execute(
                "SELECT COALESCE(SUM(LENGTH(image_text.text)),0) FROM image_text"
                " JOIN images ON images.id=image_text.image_id WHERE images.status!='trash'"
            ).fetchone()[0]
        return {'total': total, 'indexed': indexed, 'text_images': text_images,
                'errors': errors, 'pending': pending, 'characters': characters}
    def ocr_pending(self, limit=8, force=False):
        """Return images whose text is missing, failed, or older than the file."""
        with self.connect() as db:
            rows = [dict(row) for row in db.execute(
                '''SELECT images.id, images.path, images.created,
                          image_text.text, image_text.source_mtime,
                          image_text.indexed_at, image_text.attempts, image_text.error
                   FROM images LEFT JOIN image_text ON image_text.image_id=images.id
                   WHERE images.status!='trash'
                   ORDER BY images.created DESC'''
            )]
        pending = []
        for row in rows:
            if Path(row['path']).suffix.lower() in VIDEO_EXT:
                continue
            try:
                mtime = Path(row['path']).stat().st_mtime
            except OSError:
                continue
            if not force:
                if row['indexed_at'] and not row['error'] and abs(mtime - (row['source_mtime'] or 0)) < 0.001:
                    continue
                if row['error'] and (row['attempts'] or 0) >= 3:
                    continue
            row['mtime'] = mtime
            pending.append(row)
            if limit and len(pending) >= limit:
                break
        return pending
    def ocr_save(self, item_id, text, language='', source_mtime=0, error=''):
        """Store recognized text; failures keep the previous searchable text."""
        text = str(text or '')[:50000]
        search_text = text.casefold()
        with self.connect() as db:
            if error:
                db.execute(
                    '''INSERT INTO image_text(image_id,text,search_text,language,source_mtime,indexed_at,attempts,error)
                       VALUES(?, '', '', ?, ?, 0, 1, ?)
                       ON CONFLICT(image_id) DO UPDATE SET
                         source_mtime=excluded.source_mtime,
                         attempts=image_text.attempts+1,
                         error=excluded.error''',
                    (item_id, language, float(source_mtime), str(error)))
            else:
                db.execute(
                    '''INSERT INTO image_text(image_id,text,search_text,language,source_mtime,indexed_at,attempts,error)
                       VALUES(?, ?, ?, ?, ?, ?, 0, '')
                       ON CONFLICT(image_id) DO UPDATE SET
                         text=excluded.text, search_text=excluded.search_text,
                         language=excluded.language, source_mtime=excluded.source_mtime,
                         indexed_at=excluded.indexed_at, attempts=0, error='' ''',
                    (item_id, text, search_text, language, float(source_mtime), time.time()))
    def ocr_index(self, item_id, languages=''):
        from .ocr import index_image
        row = self.get(item_id)
        if not row:
            return {'text': '', 'language': '', 'error': 'Снимок не найден.'}
        try:
            mtime = Path(row['path']).stat().st_mtime
        except OSError as error:
            self.ocr_save(item_id, '', error=str(error))
            return {'text': '', 'language': '', 'error': str(error)}
        result = index_image(row['path'], languages)
        self.ocr_save(item_id, result['text'], result['language'], mtime, result['error'])
        return result
    def ocr_index_batch(self, limit=4, languages=''):
        pending = self.ocr_pending(limit=limit)
        indexed = errors = 0
        for row in pending:
            result = self.ocr_index(row['id'], languages)
            if result['error']:
                errors += 1
            else:
                indexed += 1
        stats = self.ocr_stats()
        return {'processed': len(pending), 'indexed': indexed, 'errors': errors,
                'remaining': stats['pending'], 'stats': stats}
    def ocr_clear(self):
        with self.connect() as db:
            count = db.execute('SELECT COUNT(*) FROM image_text').fetchone()[0]
            db.execute('DELETE FROM image_text')
            return count
    def ocr_text(self, item_id):
        with self.connect() as db:
            row = db.execute('SELECT text FROM image_text WHERE image_id=?', (item_id,)).fetchone()
            return row['text'] if row else ''
    def duplicate_groups(self, include_trash=False):
        """Group images with identical bytes using SHA-256.

        Hashing is intentionally on demand: the gallery never pays for it while
        scrolling, and the storage dialog can report exact duplicate groups.
        """
        where = '' if include_trash else " WHERE status!='trash'"
        with self.connect() as db:
            rows = [dict(row) for row in db.execute(
                'SELECT id,path,name,created,status,source FROM images' + where + ' ORDER BY created DESC')]
        by_size = {}
        for row in rows:
            try:
                if not Path(row['path']).is_file():
                    continue
                size = Path(row['path']).stat().st_size
            except OSError:
                continue
            by_size.setdefault(size, []).append(row)
        groups = []
        for size, candidates in by_size.items():
            if len(candidates) < 2:
                continue
            by_hash = {}
            for row in candidates:
                try:
                    digest = _file_digest(row['path'])
                except OSError:
                    continue
                by_hash.setdefault(digest, []).append(row)
            for digest, items in by_hash.items():
                if len(items) > 1:
                    groups.append({
                        'hash': digest,
                        'size': size,
                        'count': len(items),
                        'wasted': size * (len(items) - 1),
                        'rows': items,
                    })
        groups.sort(key=lambda group: (group['wasted'], group['size']), reverse=True)
        return groups
    def storage_stats(self, cache_dir=None):
        with self.connect() as db:
            rows = [dict(row) for row in db.execute('SELECT path,status FROM images')]
        capture_bytes = capture_files = 0
        trash_bytes = trash_files = 0
        missing = 0
        for row in rows:
            path = Path(row['path'])
            try:
                if not path.is_file():
                    missing += 1
                    continue
                size = path.stat().st_size
            except OSError:
                missing += 1
                continue
            if row['status'] == 'trash':
                trash_bytes += size
                trash_files += 1
            else:
                capture_bytes += size
                capture_files += 1
        cache_root = Path(cache_dir) if cache_dir is not None else self.path.parent / 'cache'
        cache_bytes, cache_files = _folder_size(cache_root)
        db_bytes = 0
        for suffix in ('', '-wal', '-shm'):
            try: db_bytes += Path(str(self.path) + suffix).stat().st_size
            except OSError: pass
        backups = self.backup_stats()
        try:
            usage = shutil.disk_usage(self.path.parent)
            free_bytes, disk_bytes = usage.free, usage.total
        except OSError:
            free_bytes = disk_bytes = 0
        return {
            'capture_bytes': capture_bytes, 'capture_files': capture_files,
            'trash_bytes': trash_bytes, 'trash_files': trash_files,
            'cache_bytes': cache_bytes, 'cache_files': cache_files,
            'db_bytes': db_bytes,
            'free_bytes': free_bytes, 'disk_bytes': disk_bytes,
            'missing': missing,
            **backups,
        }
    def delete_permanently(self, ids):
        """Delete image rows and their files, reporting per-file failures.

        Missing files are cleaned from the database.  A file that cannot be
        deleted keeps its row so the user can retry instead of losing the
        database record while the file remains on disk.
        """
        wanted = {str(item_id) for item_id in ids}
        if not wanted:
            return {'deleted': 0, 'files': 0, 'freed': 0, 'failed': []}
        with self.connect() as db:
            rows = [dict(row) for row in db.execute('SELECT id,path,status FROM images')]
            rows = [row for row in rows if row['id'] in wanted]
            result = {'deleted': 0, 'files': 0, 'freed': 0, 'failed': []}
            for row in rows:
                path = Path(row['path'])
                existed = False
                try:
                    if path.is_symlink():
                        existed = True
                        path.unlink()
                    elif path.exists() and not path.is_file():
                        raise OSError('Путь не является файлом.')
                    elif path.is_file():
                        existed = True
                        size = path.stat().st_size
                        path.unlink()
                        result['freed'] += size
                except OSError as error:
                    result['failed'].append({'id': row['id'], 'path': str(path), 'error': str(error)})
                    continue
                db.execute('DELETE FROM image_tags WHERE image_id=?', (row['id'],))
                db.execute('DELETE FROM image_text WHERE image_id=?', (row['id'],))
                db.execute('DELETE FROM images WHERE id=?', (row['id'],))
                result['deleted'] += 1
                result['files'] += 1 if existed else 0
            db.execute('DELETE FROM tags WHERE id NOT IN (SELECT DISTINCT tag_id FROM image_tags)')
            return result
    def empty_trash(self, ids=None):
        """Permanently remove trashed rows and their files."""
        with self.connect() as db:
            rows = [dict(row) for row in db.execute(
                "SELECT id FROM images WHERE status='trash'")]
        selected = {row['id'] for row in rows} if ids is None else {str(item_id) for item_id in ids}
        return self.delete_permanently([row['id'] for row in rows if row['id'] in selected])
    def clear_cache(self, cache_dir=None):
        """Delete thumbnail cache files. They are regenerated on demand."""
        folder = Path(cache_dir) if cache_dir is not None else self.path.parent / 'cache'
        result = {'files': 0, 'freed': 0, 'failed': []}
        if not folder.exists():
            return result
        for path in sorted(folder.rglob('*'), key=lambda item: len(item.parts), reverse=True):
            try:
                if path.is_symlink() or path.is_file():
                    size = path.stat().st_size if path.is_file() and not path.is_symlink() else 0
                    path.unlink()
                    result['files'] += 1
                    result['freed'] += size
                elif path.is_dir():
                    path.rmdir()
            except OSError as error:
                result['failed'].append({'path': str(path), 'error': str(error)})
        return result
    def meta(self, key, default=''):
        with self.connect() as db:
            r = db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
            return r[0] if r else default
    def set_meta(self, key, value):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO meta VALUES(?,?)', (key,str(value)))
    def scan_folder(self, folder):
        from PySide6.QtGui import QImageReader
        count = 0
        with self.connect() as db:
            known = {r[0] for r in db.execute('SELECT path FROM images')}
        for path in Path(folder).rglob('*'):
            suffix = path.suffix.lower()
            if path.is_symlink() or not path.is_file() or path.name.startswith('.') or suffix not in MEDIA_EXT:
                continue
            if any(part in IMPORT_DIRS for part in path.relative_to(folder).parts[:-1]):
                continue
            resolved = str(path.resolve())
            if resolved in known or path.stat().st_mtime > time.time()-2:
                continue
            if suffix in VIDEO_EXT:
                if path.stat().st_size > 0:
                    self.add(path, 'folder'); count += 1
            elif QImageReader(str(path)).canRead():
                self.add(path, 'folder'); count += 1
        return count
    def import_folder(self, source, destination, status='inbox'):
        count = 0
        source, destination = Path(source), Path(destination)
        destination.mkdir(parents=True, exist_ok=True)
        if not source.exists(): return 0
        for path in sorted(source.iterdir()):
            if not path.is_file() or path.suffix.lower() not in IMAGE_EXT: continue
            origin = 'legacy:' + str(path.resolve())
            with self.connect() as db:
                if db.execute('SELECT 1 FROM images WHERE origin=?', (origin,)).fetchone(): continue
            # Stable destination makes an interrupted migration safe to repeat.
            import hashlib
            target = destination / (hashlib.sha256(origin.encode()).hexdigest()[:12] + '_' + path.name)
            temp = target.with_suffix('.part')
            shutil.copy2(path, temp)
            temp.replace(target)
            self.add(target, 'import', status, origin, path.stat().st_mtime)
            count += 1
        return count
    def import_files(self, destination, paths):
        """Copy dropped image files into the capture folder and add them.

        The source path is remembered as the origin, so dropping the same file
        twice is a no-op. Files already inside the capture folder are added
        without copying.
        """
        from PySide6.QtGui import QImageReader
        import hashlib
        destination = Path(destination)
        destination.mkdir(parents=True, exist_ok=True)
        root = destination.resolve()
        result = {'imported': 0, 'skipped': 0, 'failed': 0}
        for raw in paths:
            path = Path(raw)
            temp = None
            try:
                suffix = path.suffix.lower()
                if path.is_symlink() or not path.is_file() or suffix not in MEDIA_EXT:
                    result['failed'] += 1
                    continue
                resolved = path.resolve()
                origin = 'drop:' + str(resolved)
                with self.connect() as db:
                    if db.execute('SELECT 1 FROM images WHERE origin=?', (origin,)).fetchone():
                        result['skipped'] += 1
                        continue
                    if db.execute('SELECT 1 FROM images WHERE path=?', (str(resolved),)).fetchone():
                        result['skipped'] += 1
                        continue
                if suffix in VIDEO_EXT:
                    if resolved.stat().st_size <= 0:
                        result['failed'] += 1
                        continue
                elif not QImageReader(str(resolved)).canRead():
                    result['failed'] += 1
                    continue
                if resolved.is_relative_to(root):
                    target = resolved
                else:
                    name = hashlib.sha256(origin.encode()).hexdigest()[:12] + '_' + path.name
                    target = destination / name
                    temp = target.with_suffix('.part')
                    shutil.copy2(path, temp)
                    temp.replace(target)
                self.add(target, 'drop', 'inbox', origin, path.stat().st_mtime)
                result['imported'] += 1
            except (OSError, ValueError):
                result['failed'] += 1
                try:
                    if temp is not None:
                        temp.unlink(missing_ok=True)
                except OSError:
                    pass
        return result

class Gesture:
    """Buffer a single press, suppress both volume changes on a double press."""
    def __init__(self, interval=.35):
        self.interval = interval
        self.pending = None
        self.held = set()
    def tick(self, now):
        if self.pending and now-self.pending[1] >= self.interval:
            direction, _ = self.pending; self.pending = None
            return [('volume',direction)]
        return []
    def feed(self, direction, value, now):
        out = self.tick(now)
        if value == 0:
            self.held.discard(direction); return out
        if value == 2:
            if self.pending:
                out.append(('volume',self.pending[0])); self.pending = None
            out.append(('volume',direction)); return out
        was_held = direction in self.held
        self.held.add(direction)
        if was_held: return out
        if self.pending:
            old, started = self.pending
            if old == direction and .05 <= now-started < self.interval:
                self.pending = None
                return out+[('double',direction)]
            out.append(('volume',old))
        self.pending = (direction,now)
        return out
