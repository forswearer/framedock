"""Screen recording with the cheapest encoder the machine can offer.

Recording never walks KWin ScreenShot2 in a loop: that path copies every
frame through the CPU and stalls the compositor.  The backends below keep
frames on the GPU when they can, and fall back in this order:

1. gpu-screen-recorder, if it is installed — DMA-BUF capture and hardware encode
2. Spectacle, which on KDE already records through KPipeWire
3. ffmpeg with VAAPI, NVENC or QSV, and x11grab only on an X11 session
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from .core import VIDEO_EXT


def is_video(path) -> bool:
    return Path(path).suffix.lower() in VIDEO_EXT


def _which(name):
    return shutil.which(name) or ''


def _encoder_works(name):
    ffmpeg = _which('ffmpeg')
    if not ffmpeg:
        return False
    try:
        result = subprocess.run(
            [ffmpeg, '-hide_banner', '-loglevel', 'error', '-f', 'lavfi',
             '-i', 'color=size=64x64:rate=1', '-frames:v', '1', '-c:v', name, '-f', 'null', '-'],
            capture_output=True, timeout=6,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def pick_encoder():
    """Return the first hardware H.264 encoder that can actually start."""
    for name in ('h264_nvenc', 'h264_vaapi', 'h264_qsv'):
        if _encoder_works(name):
            return name
    if _which('ffmpeg'):
        return 'libx264'
    return ''


def recording_backend():
    if _which('gpu-screen-recorder'):
        return 'gsr'
    if _which('spectacle'):
        return 'spectacle'
    if _which('ffmpeg') and os.environ.get('XDG_SESSION_TYPE', '').lower() != 'wayland':
        return 'ffmpeg'
    return ''


def video_poster(path, target, size=480):
    """Write a JPEG poster frame for a recording. Returns True on success."""
    ffmpeg = _which('ffmpeg')
    if not ffmpeg:
        return False
    target = Path(target)
    try:
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temp = target.with_suffix('.tmp.jpg')
        result = subprocess.run(
            [ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-ss', '0',
             '-i', str(path), '-frames:v', '1',
             '-vf', f'scale={int(size)}:-2', str(temp)],
            capture_output=True, timeout=12,
        )
        if result.returncode == 0 and temp.exists() and temp.stat().st_size:
            temp.replace(target)
            return True
        temp.unlink(missing_ok=True)
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def _gsr_args(mode, fps, target):
    window = {'region': 'region', 'window': 'focused', 'screen': 'screen'}.get(mode, 'screen')
    return ['gpu-screen-recorder', '-w', window, '-f', str(fps), '-c', 'mp4', '-o', str(target)]


def _spectacle_args(mode, target):
    kind = {'region': 'r', 'window': 'w'}.get(mode, 's')
    return ['spectacle', '--background', '--nonotify', '--record', kind, '--output', str(target)]


def _ffmpeg_args(mode, fps, target, encoder):
    display = os.environ.get('DISPLAY') or ':0'
    args = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
            '-f', 'x11grab', '-framerate', str(fps), '-i', display]
    if encoder == 'h264_vaapi':
        args += ['-vaapi_device', '/dev/dri/renderD128', '-vf', 'format=nv12,hwupload', '-c:v', encoder]
    elif encoder in ('h264_nvenc', 'h264_qsv'):
        args += ['-c:v', encoder, '-preset', 'fast']
    else:
        args += ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p']
    args += ['-movflags', '+faststart', str(target)]
    return args


class Recorder(QObject):
    started = Signal()
    finished = Signal(str)
    error = Signal(str)

    def __init__(self, config, library):
        super().__init__()
        self.config = config
        self.library = library
        self.process = None
        self.target = None
        self.backend = ''
        self._stopping = False
        self._exit_code = 0
        self._watch = QTimer(self)
        self._watch.setInterval(400)
        self._watch.timeout.connect(self._check_output)

    @property
    def busy(self):
        return self.process is not None

    def toggle(self, mode='screen'):
        if self.busy:
            self.stop()
            return
        self.start(mode)

    def start(self, mode='screen'):
        if self.busy:
            self.error.emit('Запись уже идёт.')
            return
        backend = recording_backend()
        if not backend:
            self.error.emit('Для записи экрана нужен Spectacle, gpu-screen-recorder или ffmpeg.')
            return
        import uuid
        from PySide6.QtCore import QDateTime
        folder = self.config.captures / QDateTime.currentDateTime().toString('yyyy-MM-dd')
        folder.mkdir(parents=True, exist_ok=True)
        suffix = '.mp4' if backend in ('gsr', 'ffmpeg') else '.webm'
        self.target = folder / ('Recording_' + QDateTime.currentDateTime().toString('HH-mm-ss-zzz') + '_' + uuid.uuid4().hex[:6] + suffix)
        fps = int(self.config.get('record_fps', 60) or 60)
        if backend == 'gsr':
            args = _gsr_args(mode, fps, self.target)
        elif backend == 'spectacle':
            args = _spectacle_args(mode, self.target)
        else:
            args = _ffmpeg_args(mode, fps, self.target, pick_encoder() or 'libx264')
        self.backend = backend
        self._stopping = False
        self.process = QProcess(self)
        self.process.setProgram(args[0])
        self.process.setArguments(args[1:])
        self.process.finished.connect(self._done)
        self.process.errorOccurred.connect(self._failed)
        self.process.start()
        if not self.process.waitForStarted(2500):
            self.process.deleteLater()
            self.process = None
            self.error.emit('Не удалось начать запись экрана.')
            return
        self._watch.start()
        self.started.emit()

    def stop(self):
        if not self.process or self._stopping:
            return
        self._stopping = True
        pid = int(self.process.processId() or 0)
        if pid:
            try:
                os.kill(pid, signal.SIGINT)
            except OSError:
                pass
        elif self.backend == 'spectacle':
            # Spectacle treats a second recording request as stop.
            QProcess.startDetached('spectacle', ['--record', 's'])
        QTimer.singleShot(8000, self._force_stop)

    def _force_stop(self):
        if self.process and self.process.state() != QProcess.NotRunning:
            self.process.kill()

    def _check_output(self):
        # Spectacle in background mode can hand the file over and exit on its own
        # after the tray icon is clicked; pick that up even without our stop().
        if self.process and self.process.state() == QProcess.NotRunning:
            self._done(self.process.exitCode(), None)

    def _failed(self, _):
        if not self.process:
            return
        self._watch.stop()
        self.process.deleteLater()
        self.process = None
        if self.target:
            Path(self.target).unlink(missing_ok=True)
        self.error.emit('Не удалось начать запись экрана.')

    def _done(self, code, *_args):
        if not self.process:
            return
        self._watch.stop()
        self.process.deleteLater()
        self.process = None
        target = self.target
        self.target = None
        self._exit_code = code
        if target and (not Path(target).exists() or Path(target).stat().st_size == 0) and self._stopping:
            QTimer.singleShot(600, lambda path=target: self._accept_file(path))
            return
        self._accept_file(target)

    def _accept_file(self, target):
        if target and Path(target).exists() and Path(target).stat().st_size > 0:
            try:
                item_id = self.library.add(target, 'recording')
            except Exception:
                self.error.emit('Не удалось сохранить запись.')
                return
            self.finished.emit(item_id)
            return
        if target:
            Path(target).unlink(missing_ok=True)
        if self._stopping or self._exit_code == 0:
            self.error.emit('Запись не сохранилась.')
        else:
            self.error.emit('Запись экрана прервалась.')
