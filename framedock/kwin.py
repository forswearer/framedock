"""Start a KWin PipeWire stream without a portal or Spectacle picker."""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

APP_ID = 'io.framedock.Screencast'


def source_path():
    return Path(__file__).with_name('screencast.c')


def helper_path():
    return Path.home() / '.local/share/framedock/framedock-screencast'


def bundled_helper():
    path = Path(__file__).with_name('framedock-screencast')
    return str(path) if path.is_file() and os.access(path, os.X_OK) else ''


def _compiler():
    return shutil.which('gcc') or shutil.which('cc') or ''


def compile_helper():
    """Build the helper if the source is newer than the installed binary."""
    source = source_path()
    target = helper_path()
    if target.exists() and source.exists() and target.stat().st_mtime >= source.stat().st_mtime:
        return str(target)
    bundled = bundled_helper()
    compiler = _compiler()
    if not compiler or not source.exists():
        return bundled or (str(target) if target.exists() else '')
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix('.tmp')
    try:
        result = subprocess.run(
            [compiler, '-O2', '-o', str(temp), str(source), '-lwayland-client'],
            capture_output=True, timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return bundled_helper() or (str(target) if target.exists() else '')
    if result.returncode != 0 or not temp.exists():
        temp.unlink(missing_ok=True)
        return bundled_helper() or (str(target) if target.exists() else '')
    temp.chmod(0o755)
    temp.replace(target)
    return str(target)


def grant_permission(binary):
    """Let KWin offer screencast to this helper. Exec must be the absolute path."""
    if not binary:
        return
    folder = Path.home() / '.local/share/applications'
    folder.mkdir(parents=True, exist_ok=True)
    entry = folder / f'{APP_ID}.desktop'
    text = (
        '[Desktop Entry]\n'
        'Type=Application\n'
        'Name=FrameDock ScreenCast\n'
        'NoDisplay=true\n'
        f'Exec={binary}\n'
        'X-KDE-Wayland-Interfaces=zkde_screencast_unstable_v1\n'
    )
    if not entry.exists() or entry.read_text(encoding='utf-8') != text:
        entry.write_text(text, encoding='utf-8')
        cache = shutil.which('kbuildsycoca6') or shutil.which('kbuildsycoca5')
        if cache:
            try:
                subprocess.run([cache, '--noincremental'], capture_output=True, timeout=8)
            except (OSError, subprocess.SubprocessError):
                pass
            time.sleep(0.4)


_READY = None


def available():
    global _READY
    if not os.environ.get('WAYLAND_DISPLAY') and os.environ.get('XDG_SESSION_TYPE', '').lower() != 'wayland':
        return False
    if _READY is None:
        _READY = bool(compile_helper())
    return _READY


class KWinStream:
    def __init__(self):
        self.process = None
        self.node = 0

    def start(self, output=''):
        binary = compile_helper()
        if not binary:
            raise RuntimeError('helper-missing')
        grant_permission(binary)
        args = [binary]
        if output:
            args += ['--output', output]
        self.process = subprocess.Popen(
            args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        deadline = time.time() + 6
        line = ''
        while time.time() < deadline:
            if self.process.poll() is not None:
                err = (self.process.stderr.read() if self.process.stderr else '') or 'helper exited'
                raise RuntimeError(err.strip())
            line = self.process.stdout.readline() if self.process.stdout else ''
            if line:
                break
            time.sleep(0.05)
        parts = line.strip().split()
        if len(parts) != 2 or parts[0] != 'READY':
            self.close()
            raise RuntimeError(line.strip() or 'helper timeout')
        self.node = int(parts[1])
        return self.node

    def close(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None
        self.node = 0
