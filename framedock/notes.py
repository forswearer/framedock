"""Local notes store: rich text, drawings, tags and search.

Notes are stored in a single JSON document with private permissions.  This is
intentionally a convenience feature, not an encrypted vault; encryption can be
added later without changing the note model.
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path


class NotesError(Exception):
    pass


class NotesStore:
    def __init__(self, root):
        self.root = Path(root)
        self.path = self.root / 'notes.json'
        self.recovered = False
        self.corrupt_backup = None
        self.data = self._empty()
        self._load()

    @staticmethod
    def _empty():
        now = time.time()
        return {'version': 2, 'notes': [], 'created': now, 'updated': now}

    def _load(self):
        if not self.path.exists():
            return
        try:
            value = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(value, dict):
                raise ValueError('notes root must be an object')
            self.data = value
            self.data.pop('folders', None)
            self.data['version'] = 2
            self.data.setdefault('notes', [])
            self.data.setdefault('created', time.time())
            self.data.setdefault('updated', time.time())
            notes = self.data['notes']
            if not isinstance(notes, list) or any(not isinstance(note, dict) for note in notes):
                raise ValueError('notes must be a list of objects')
            for note in notes:
                note.pop('folder', None)
        except (OSError, UnicodeError, ValueError):
            self.recovered = True
            backup = self.path.with_name('notes.corrupt-' + time.strftime('%Y%m%d-%H%M%S') + '.json')
            try:
                shutil.copy2(self.path, backup)
                self.corrupt_backup = backup
            except OSError:
                pass
            self.data = self._empty()
            try:
                self.save()
            except OSError:
                pass

    def save(self):
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        try: os.chmod(self.root, 0o700)
        except OSError: pass
        self.data['updated'] = time.time()
        fd, temporary = tempfile.mkstemp(prefix='.notes-', suffix='.tmp', dir=self.root)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                fd = None
                json.dump(self.data, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
            try: os.chmod(self.path, 0o600)
            except OSError: pass
        except BaseException:
            if fd is not None:
                try: os.close(fd)
                except OSError: pass
            try: os.unlink(temporary)
            except OSError: pass
            raise

    def tags(self):
        values = {}
        for note in self.data.get('notes', []):
            for tag in note.get('tags', []):
                key = str(tag).casefold()
                values.setdefault(key, str(tag))
        return [values[key] for key in sorted(values)]

    def notes(self):
        return sorted(self.data.get('notes', []),
                      key=lambda note: (not bool(note.get('pinned')), -float(note.get('updated', 0))))

    def note(self, note_id):
        return next((note for note in self.data.get('notes', []) if note.get('id') == note_id), None)

    def add_note(self, title=''):
        now = time.time()
        note = {'id': uuid.uuid4().hex, 'title': str(title or ''), 'body_html': '',
                'drawing': {'version': 1, 'strokes': []},
                'tags': [], 'pinned': False, 'created': now, 'updated': now}
        self.data.setdefault('notes', []).append(note)
        self.save()
        return note

    def update_note(self, note_id, **values):
        note = self.note(note_id)
        if note is None:
            raise NotesError('Заметка не найдена.')
        allowed = {'title', 'body_html', 'drawing', 'tags', 'pinned'}
        for key, value in values.items():
            if key not in allowed:
                continue
            if key == 'title':
                note[key] = str(value or '')[:512]
            elif key == 'body_html':
                note[key] = str(value or '')
            elif key == 'drawing':
                note[key] = value if isinstance(value, dict) else {'version': 1, 'strokes': []}
            elif key == 'tags':
                cleaned = []
                seen = set()
                for tag in value or []:
                    name = ' '.join(str(tag).strip().lstrip('#').split())
                    if name and len(name) <= 32 and name.casefold() not in seen:
                        seen.add(name.casefold()); cleaned.append(name)
                note[key] = cleaned[:32]
            elif key == 'pinned':
                note[key] = bool(value)
        note['updated'] = time.time()
        self.save()
        return note

    def delete_note(self, note_id):
        notes = self.data.setdefault('notes', [])
        kept = [note for note in notes if note.get('id') != note_id]
        if len(kept) == len(notes):
            return False
        self.data['notes'] = kept
        self.save()
        return True

    @staticmethod
    def note_text(note):
        source = re.sub(r'<(style|head|script)\b.*?</\1>', ' ', str(note.get('body_html', '')), flags=re.S | re.I)
        text = html.unescape(re.sub(r'<[^>]+>', ' ', source))
        drawing = note.get('drawing') or {}
        for stroke in drawing.get('strokes', []):
            if stroke.get('kind') == 'text':
                text += ' ' + str(stroke.get('text', ''))
        text = ' '.join(text.split())
        return re.sub(r'\s+([,.;:!?])', r'\1', text)

    @staticmethod
    def drawing_count(note):
        return len((note.get('drawing') or {}).get('strokes') or [])

    def search(self, query='', tag=None, pinned_only=False):
        terms = [term for term in str(query or '').casefold().split() if term]
        results = []
        for note in self.data.get('notes', []):
            if pinned_only and not note.get('pinned'):
                continue
            if tag and not any(str(item).casefold() == str(tag).casefold() for item in note.get('tags', [])):
                continue
            haystack = ' '.join([str(note.get('title', '')), self.note_text(note),
                                 ' '.join(str(item) for item in note.get('tags', []))]).casefold()
            if all(term in haystack for term in terms):
                results.append(note)
        return sorted(results, key=lambda note: (not bool(note.get('pinned')), -float(note.get('updated', 0))))
