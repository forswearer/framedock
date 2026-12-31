"""Local screenshot text recognition through the Tesseract command line.

The recognizer deliberately stays optional: when Tesseract is not installed,
the library works exactly as before and the UI shows that text search is
unavailable.  Everything runs locally; no image ever leaves the machine.
"""
from __future__ import annotations

import csv
import io
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

# Screenshots with very large text blocks are downscaled before recognition.
# 2600 px keeps small UI labels readable while bounding memory and run time.
MAX_DIMENSION = 2600
OCR_TIMEOUT = 45
MIN_CONFIDENCE = 30.0
MAX_TEXT = 50000
_LANGUAGE_CACHE = {}


def binary():
    """Return the Tesseract executable, honouring the test/override variable."""
    return shutil.which(os.environ.get('FRAMEDOCK_TESSERACT') or 'tesseract') or ''


def installed_languages(executable=None):
    executable = executable or binary()
    if not executable:
        return []
    cached = _LANGUAGE_CACHE.get(executable)
    if cached is not None:
        return cached
    try:
        result = subprocess.run(
            [executable, '--list-langs'],
            capture_output=True, text=True, timeout=15, check=False,
            env={**os.environ, 'OMP_THREAD_LIMIT': '1'},
        )
    except (OSError, subprocess.SubprocessError):
        return []
    languages = []
    for line in result.stdout.splitlines():
        line = line.strip()
        if not line or ':' in line or line.startswith('List of available'):
            continue
        if line.replace('_', '').replace('-', '').isalnum():
            languages.append(line)
    languages = sorted(set(languages))
    _LANGUAGE_CACHE[executable] = languages
    return languages


def resolve_languages(requested='', executable=None):
    """Pick configured languages, then English + Russian, then any available."""
    installed = installed_languages(executable)
    if not installed:
        return ''
    requested = str(requested or '').replace(',', '+').replace(' ', '+')
    wanted = [part for part in requested.split('+') if part]
    valid = [part for part in wanted if part in installed]
    if valid:
        return '+'.join(valid)
    from .i18n import get_language
    wanted = ('eng', 'ukr', 'rus') if get_language() == 'uk' else ('eng', 'rus')
    preferred = [name for name in wanted if name in installed]
    if preferred:
        return '+'.join(preferred)
    return installed[0]


def _prepare_image(path, target, threshold_target=None):
    """Load with EXIF orientation, bound the size, normalise dark UIs."""
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QImageReader

    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > MAX_DIMENSION:
        scale = MAX_DIMENSION / max(size.width(), size.height())
        reader.setScaledSize(QSize(max(1, round(size.width() * scale)),
                                   max(1, round(size.height() * scale))))
    image = reader.read()
    if image.isNull():
        raise ValueError('Не удалось прочитать изображение для распознавания.')
    image = image.convertToFormat(image.Format.Format_Grayscale8)
    data = memoryview(image.constBits())
    if data:
        step = max(1, len(data) // 200000)
        average = sum(data[::step]) / max(1, len(range(0, len(data), step)))
        # Tesseract is trained on dark text over a light background.  Invert
        # dark-theme screenshots so menus and terminals remain searchable.
        if average < 96:
            image.invertPixels()
    if not image.save(str(target), 'PNG'):
        raise ValueError('Не удалось подготовить изображение для распознавания.')
    if threshold_target is not None:
        _save_threshold(image, threshold_target)


def _save_threshold(image, target, threshold=180):
    """High-contrast fallback for white text on gradients and busy photos."""
    from PySide6.QtGui import QImage

    raw = bytes(image.constBits())
    table = bytes(0 if value < threshold else 255 for value in range(256))
    filtered = raw.translate(table)
    output = QImage(filtered, image.width(), image.height(), image.bytesPerLine(),
                    QImage.Format.Format_Grayscale8)
    if output.isNull() or not output.save(str(target), 'PNG'):
        raise ValueError('Не удалось подготовить изображение для распознавания.')


def _parse_tsv(output, minimum_confidence=MIN_CONFIDENCE):
    """Turn Tesseract TSV into line-preserving text without low-confidence noise."""
    lines = []
    current_key = None
    for row in csv.reader(io.StringIO(output), delimiter='\t'):
        if len(row) < 12 or row[0] != '5':
            continue
        text = row[11].strip()
        if not text:
            continue
        try:
            confidence = float(row[10])
        except ValueError:
            continue
        if confidence < minimum_confidence:
            continue
        key = (row[2], row[3], row[4])
        if key != current_key:
            lines.append([])
            current_key = key
        lines[-1].append(text)
    return '\n'.join(' '.join(line) for line in lines if line)


def _clean_text(text):
    text = str(text or '').replace('\x0c', '\n').replace('\ufeff', '')
    cleaned = []
    for line in text.splitlines():
        line = ' '.join(line.split())
        if line:
            cleaned.append(line)
    return '\n'.join(cleaned)[:MAX_TEXT]


def run_tesseract(image_path, languages):
    executable = binary()
    if not executable:
        raise RuntimeError('Tesseract не установлен.')
    command = [executable, str(image_path), 'stdout', '-l', languages,
               '--psm', '3', '-c', 'tessedit_create_tsv=1']
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=OCR_TIMEOUT,
            check=False, env={**os.environ, 'OMP_THREAD_LIMIT': '1'},
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError('Распознавание текста заняло слишком много времени.') from error
    if result.returncode != 0:
        message = (result.stderr or '').strip().splitlines()
        raise RuntimeError(message[-1] if message else 'Tesseract завершился с ошибкой.')
    if not result.stdout.startswith('level\tpage_num'):
        return _clean_text(result.stdout)
    return _clean_text(_parse_tsv(result.stdout))


def index_image(path, requested_languages=''):
    """Recognize one image and return text, language and a printable error."""
    path = Path(path)
    try:
        languages = resolve_languages(requested_languages)
        if not languages:
            raise RuntimeError('Не установлен языковой пакет Tesseract.')
        with tempfile.TemporaryDirectory(prefix='framedock-ocr-') as folder:
            prepared = Path(folder) / 'page.png'
            thresholded = Path(folder) / 'page-threshold.png'
            _prepare_image(path, prepared, thresholded)
            text = run_tesseract(prepared, languages)
            # Busy gradients and photos often hide otherwise readable text from
            # the default pass.  Retry with a high-contrast copy only when the
            # first result is weak, so the common case stays fast.
            if len(text.split()) < 2:
                fallback = run_tesseract(thresholded, languages)
                if len(fallback) > len(text):
                    text = fallback
        return {'text': text, 'language': languages, 'error': ''}
    except (OSError, ValueError, RuntimeError) as error:
        return {'text': '', 'language': '', 'error': str(error)}


def snippet(text, limit=280, query=''):
    """One-line preview for tooltips and the inspector, centred on a match."""
    value = ' '.join(str(text or '').split())
    if query:
        lowered = value.casefold()
        positions = [lowered.find(term) for term in str(query).casefold().split() if term]
        positions = [position for position in positions if position >= 0]
        if positions:
            position = min(positions)
            if position > limit // 3:
                start = max(0, position - limit // 3)
                value = '…' + value[start:]
    return value if len(value) <= limit else value[:limit].rstrip() + '…'
