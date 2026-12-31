"""Screen recording with the cheapest encoder the machine can offer.

Recording never walks KWin ScreenShot2 in a loop: that path copies every
frame through the CPU and stalls the compositor.  The default backends keep
frames on the GPU when they can, and start without asking the user to click
a monitor:

1. KWin screencast on Wayland, which records the current output without a click
2. gpu-screen-recorder, if it is installed
3. ffmpeg x11grab on an X11 session

OBS is a separate optional engine.  It is used only when the user turns it on.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QDateTime, QObject, QTimer, Signal

from .core import VIDEO_EXT
from . import kwin as kwinmod
from . import obs as obsmod


def is_video(path) -> bool:
    return Path(path).suffix.lower() in VIDEO_EXT


def _which(name):
    return shutil.which(name) or ''


def _wayland():
    return os.environ.get('XDG_SESSION_TYPE', '').lower() == 'wayland' or bool(os.environ.get('WAYLAND_DISPLAY'))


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


def portal_available():
    try:
        import dbus
        return bool(dbus.SessionBus().name_has_owner('org.freedesktop.portal.Desktop'))
    except Exception:
        return False


def _gst_has(element):
    inspect = _which('gst-inspect-1.0')
    if not inspect:
        return True
    try:
        result = subprocess.run([inspect, element], capture_output=True, timeout=4)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def gst_encoder():
    for name in ('x264enc', 'openh264enc', 'vp8enc'):
        if _gst_has(name):
            return name
    return ''


def gst_audio_encoder():
    for name in ('avenc_aac', 'fdkaacenc', 'voaacenc'):
        if _gst_has(name):
            return name
    return ''


def _pactl(*args):
    pactl = _which('pactl')
    if not pactl:
        return ''
    try:
        result = subprocess.run([pactl, *args], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return ''
    if result.returncode != 0:
        return ''
    return result.stdout


def audio_devices():
    """Desktop playback and the microphone, the same pair OBS records."""
    names = []
    for line in _pactl('list', 'short', 'sources').splitlines():
        parts = line.split()
        if len(parts) >= 2:
            names.append(parts[1])
    if not names:
        return []
    sink = _pactl('get-default-sink').strip().splitlines()
    source = _pactl('get-default-source').strip().splitlines()
    sink = sink[0].strip() if sink else ''
    source = source[0].strip() if source else ''
    chosen = []
    monitor = sink + '.monitor' if sink else ''
    if monitor in names:
        chosen.append(monitor)
    else:
        for name in names:
            if name.endswith('.monitor'):
                chosen.append(name)
                break
    if source in names and source not in chosen and not source.endswith('.monitor'):
        chosen.append(source)
    return chosen


def gst_pipewire_ready():
    return bool(_which('gst-launch-1.0') and _gst_has('pipewiresrc') and gst_encoder())


def ffmpeg_pipewire_ready():
    ffmpeg = _which('ffmpeg')
    if not ffmpeg:
        return False
    try:
        result = subprocess.run(
            [ffmpeg, '-hide_banner', '-h', 'demuxer=pipewire'],
            capture_output=True, timeout=4,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    text = (result.stdout + result.stderr).lower()
    return result.returncode == 0 and b'pipewire' in text


def portal_ready():
    return portal_available() and (gst_pipewire_ready() or ffmpeg_pipewire_ready())


def pipewire_encoder_ready():
    return gst_pipewire_ready() or ffmpeg_pipewire_ready()


def recording_backend(engine='builtin'):
    # OBS on Wayland asks which screen to share and shows its own errors.
    # F7 has to start from one key, so Wayland records through KWin instead.
    if engine == 'obs' and _wayland():
        if kwinmod.available() and pipewire_encoder_ready():
            return 'kwin'
        if _which('gpu-screen-recorder'):
            return 'gsr'
        return ''
    if engine == 'obs':
        return 'obs' if obsmod.obs_binary() else ''
    if _wayland() and kwinmod.available() and pipewire_encoder_ready():
        return 'kwin'
    if _which('gpu-screen-recorder'):
        return 'gsr'
    if _which('ffmpeg') and not _wayland():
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
    return [
        'gpu-screen-recorder', '-w', window, '-f', str(fps), '-c', 'mp4',
        '-a', 'default_output', '-a', 'default_input', '-o', str(target),
    ]


def _spectacle_args(mode, target):
    kind = {'region': 'r', 'window': 'w'}.get(mode, 's')
    return ['spectacle', '--background', '--nonotify', '--record', kind, '--output', str(target)]


def _ffmpeg_video(args, encoder):
    if encoder == 'h264_vaapi':
        args += ['-vaapi_device', '/dev/dri/renderD128', '-vf', 'format=nv12,hwupload', '-c:v', encoder]
    elif encoder in ('h264_nvenc', 'h264_qsv'):
        args += ['-c:v', encoder, '-preset', 'fast']
    else:
        args += ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-pix_fmt', 'yuv420p']
    return args


def _ffmpeg_finish(args, encoder, devices, target):
    devices = [device for device in devices if device]
    for device in devices:
        args += ['-f', 'pulse', '-thread_queue_size', '1024', '-i', device]
    args = _ffmpeg_video(args, encoder)
    if len(devices) == 1:
        args += ['-map', '0:v:0', '-map', '1:a:0', '-c:a', 'aac', '-b:a', '160k']
    elif devices:
        pads = ''.join(f'[{index + 1}:a]' for index in range(len(devices)))
        args += [
            '-filter_complex',
            f'{pads}amix=inputs={len(devices)}:duration=longest:dropout_transition=0[a]',
            '-map', '0:v:0', '-map', '[a]', '-c:a', 'aac', '-b:a', '160k',
        ]
    args += ['-movflags', '+faststart', str(target)]
    return args


def _ffmpeg_x11_args(fps, target, encoder, devices=None):
    display = os.environ.get('DISPLAY') or ':0'
    args = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
            '-f', 'x11grab', '-framerate', str(fps), '-i', display]
    if devices is None:
        devices = audio_devices()
    return _ffmpeg_finish(args, encoder, devices, target)


def _gst_audio_tail(devices, audio_encoder):
    encoded = [audio_encoder, 'bitrate=160000', '!', 'aacparse', '!', 'queue', '!', 'mux.']
    if len(devices) == 1:
        return [
            'pulsesrc', f'device={devices[0]}', '!', 'queue', '!',
            'audioconvert', '!', 'audioresample', '!',
            'audio/x-raw,rate=48000,channels=2', '!', *encoded,
        ]
    tail = [
        'audiomixer', 'name=mix', 'latency=100000000', '!',
        'audioconvert', '!', 'audioresample', '!',
        'audio/x-raw,rate=48000,channels=2', '!', *encoded,
    ]
    for device in devices:
        tail += ['pulsesrc', f'device={device}', '!', 'queue', '!', 'audioconvert', '!', 'mix.']
    return tail


def _gst_args(node, fps, target, fd=None, devices=None):
    encoder = gst_encoder() or 'x264enc'
    if devices is None:
        devices = audio_devices()
    devices = [device for device in devices if device]
    audio_encoder = gst_audio_encoder() if devices and _gst_has('pulsesrc') else ''
    source = ['pipewiresrc', f'path={int(node)}', 'do-timestamp=true', 'keepalive-time=1000']
    if fd is not None:
        source.insert(1, f'fd={int(fd)}')
    video = [
        *source, '!', 'videoconvert', '!', 'videorate', '!',
        f'video/x-raw,format=I420,framerate={int(fps)}/1', '!',
    ]
    if encoder == 'vp8enc':
        video += ['vp8enc', 'deadline=1', '!']
        mux = 'webmmux'
    elif encoder == 'openh264enc':
        video += ['openh264enc', 'bitrate=12000000', '!', 'h264parse', '!']
        mux = 'mp4mux'
    else:
        # Default x264enc is CBR at 2048 kbit/s, which smears screen text.
        video += ['x264enc', 'pass=qual', 'quantizer=18', 'speed-preset=veryfast', f'key-int-max={int(fps) * 2}',
                  '!', 'h264parse', '!']
        mux = 'mp4mux'
    if not audio_encoder or mux != 'mp4mux':
        return ['gst-launch-1.0', '-e', *video, mux, '!', 'filesink', f'location={target}']
    return [
        'gst-launch-1.0', '-e',
        mux, 'name=mux', '!', 'filesink', f'location={target}',
        *video, 'queue', '!', 'mux.',
        *_gst_audio_tail(devices, audio_encoder),
    ]


def _ffmpeg_pipewire_args(node, fps, target, encoder, devices=None):
    args = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
            '-f', 'pipewire', '-framerate', str(fps), '-i', str(node)]
    if devices is None:
        devices = audio_devices()
    return _ffmpeg_finish(args, encoder, devices, target)


class ScreenCast:
    """One xdg-desktop-portal ScreenCast session."""

    def __init__(self):
        self.bus = None
        self.session = ''
        self.fd = None
        self.node = 0
        self.restore_token = ''

    def open(self, restore_token=''):
        import dbus
        from dbus.mainloop.glib import DBusGMainLoop
        from gi.repository import GLib

        DBusGMainLoop(set_as_default=True)
        self.bus = dbus.SessionBus()
        portal = self.bus.get_object('org.freedesktop.portal.Desktop', '/org/freedesktop/portal/desktop')
        screencast = dbus.Interface(portal, 'org.freedesktop.portal.ScreenCast')
        sender = self.bus.get_unique_name()[1:].replace('.', '_')

        def request(token):
            return f'/org/freedesktop/portal/desktop/request/{sender}/{token}'

        def wait(path, timeout):
            loop = GLib.MainLoop()
            box = {}

            def on_response(response, results):
                box['response'] = int(response)
                box['results'] = results
                loop.quit()

            self.bus.add_signal_receiver(
                on_response, signal_name='Response',
                dbus_interface='org.freedesktop.portal.Request', path=path,
            )
            GLib.timeout_add_seconds(int(timeout), loop.quit)
            loop.run()
            return box

        session_token = 'framedock' + uuid.uuid4().hex[:8]
        create_token = 'create' + uuid.uuid4().hex[:8]
        screencast.CreateSession({
            'handle_token': create_token,
            'session_handle_token': session_token,
        })
        created = wait(request(create_token), 20)
        if created.get('response') != 0:
            raise RuntimeError('portal-create')
        self.session = str(created['results'].get('session_handle') or '')
        if not self.session:
            raise RuntimeError('portal-session')

        select_token = 'select' + uuid.uuid4().hex[:8]
        options = {
            'handle_token': select_token,
            'types': dbus.UInt32(1),
            'multiple': False,
            'cursor_mode': dbus.UInt32(2),
            'persist_mode': dbus.UInt32(2),
        }
        if restore_token:
            options['restore_token'] = str(restore_token)
        screencast.SelectSources(self.session, options)
        selected = wait(request(select_token), 20)
        if selected.get('response') != 0:
            raise RuntimeError('portal-select')

        start_token = 'start' + uuid.uuid4().hex[:8]
        screencast.Start(self.session, '', {'handle_token': start_token})
        started = wait(request(start_token), 120)
        if started.get('response') != 0:
            raise RuntimeError('portal-cancel')
        results = started.get('results') or {}
        streams = results.get('streams') or []
        if not streams:
            raise RuntimeError('portal-stream')
        self.node = int(streams[0][0])
        self.restore_token = str(results.get('restore_token') or restore_token or '')
        remote = screencast.OpenPipeWireRemote(self.session, {})
        self.fd = remote.take() if hasattr(remote, 'take') else int(remote)
        return self

    def close(self):
        if self.session and self.bus is not None:
            try:
                import dbus
                session = self.bus.get_object('org.freedesktop.portal.Desktop', self.session)
                dbus.Interface(session, 'org.freedesktop.portal.Session').Close()
            except Exception:
                pass
        if self.fd is not None:
            try:
                os.close(int(self.fd))
            except OSError:
                pass
        self.fd = None
        self.session = ''
        self.bus = None


class Recorder(QObject):
    started = Signal()
    finished = Signal(str)
    error = Signal(str)
    _portal_ok = Signal(int)
    _portal_err = Signal()
    _obs_ok = Signal()
    _obs_err = Signal()
    _obs_done = Signal(str)

    def __init__(self, config, library):
        super().__init__()
        self.config = config
        self.library = library
        self.process = None
        self.target = None
        self.backend = ''
        self.mode = 'screen'
        self._stopping = False
        self._starting = False
        self._exit_code = 0
        self._started_at = 0
        self._cast = None
        self._kwin = None
        self._obs = None
        self._obs_proc = None
        self._obs_owned = False
        self._obs_error = ''
        self._watch = QTimer(self)
        self._watch.setInterval(400)
        self._watch.timeout.connect(self._check_output)
        self._portal_ok.connect(self._portal_ready)
        self._portal_err.connect(self._portal_failed)
        self._obs_ok.connect(self._obs_started)
        self._obs_err.connect(self._obs_failed)
        self._obs_done.connect(self._obs_stopped)

    @property
    def busy(self):
        return self._starting or self.process is not None or self._obs is not None

    def toggle(self, mode='screen'):
        if self.busy:
            self.stop()
            return
        self.start(mode)

    def start(self, mode='screen'):
        if self.busy:
            self.error.emit('Запись уже идёт.')
            return
        engine = self.config.get('record_engine', 'builtin')
        if engine == 'obs' and obsmod.framedock_obs_running():
            obsmod.stop_framedock_obs()
        backend = recording_backend(engine)
        if not backend:
            if engine == 'obs' and not _wayland():
                self.error.emit('Для записи через OBS нужен OBS Studio.')
            else:
                self.error.emit('Для записи экрана нужен GStreamer с PipeWire. Поставь pipewire-gstreamer и gstreamer1-plugins-good.')
            return
        folder = self.config.captures / QDateTime.currentDateTime().toString('yyyy-MM-dd')
        folder.mkdir(parents=True, exist_ok=True)
        suffix = '.webm' if backend == 'spectacle' else '.mp4'
        self.target = folder / ('Recording_' + QDateTime.currentDateTime().toString('HH-mm-ss-zzz') + '_' + uuid.uuid4().hex[:6] + suffix)
        self.backend = backend
        self.mode = mode
        self._stopping = False
        self._exit_code = 0
        self._started_at = time.time()
        fps = int(self.config.get('record_fps', 60) or 60)
        if backend == 'obs':
            self._starting = True
            threading.Thread(target=self._start_obs, args=(fps,), daemon=True).start()
            return
        if backend == 'kwin' and mode == 'screen':
            self._starting = True
            threading.Thread(target=self._start_kwin, args=(fps,), daemon=True).start()
            return
        if backend == 'kwin':
            backend = 'gsr' if _which('gpu-screen-recorder') else ''
            if not backend:
                self.error.emit('Запись области и окна сейчас доступна через gpu-screen-recorder.')
                return
            self.backend = backend
        self._launch_process(backend, mode, fps)

    def _launch_process(self, backend, mode, fps, pass_fds=()):
        if backend == 'gsr':
            args = _gsr_args(mode, fps, self.target)
        elif backend == 'spectacle':
            args = _spectacle_args(mode, self.target)
        elif backend == 'gst':
            node = self._kwin.node if self._kwin else self._cast.node
            fd = pass_fds[0] if pass_fds else None
            args = _gst_args(node, fps, self.target, fd=fd)
        elif backend == 'pipewire':
            node = self._kwin.node if self._kwin else self._cast.node
            args = _ffmpeg_pipewire_args(node, fps, self.target, pick_encoder() or 'libx264')
        else:
            args = _ffmpeg_x11_args(fps, self.target, pick_encoder() or 'libx264', devices=audio_devices())
        try:
            self.process = subprocess.Popen(
                args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                pass_fds=tuple(pass_fds), start_new_session=True,
            )
        except OSError:
            self.process = None
            self._starting = False
            self._close_cast()
            self.error.emit('Не удалось начать запись экрана.')
            return
        self._starting = False
        self._watch.start()
        self.started.emit()

    def _start_kwin(self, fps):
        stream = kwinmod.KWinStream()
        try:
            stream.start()
        except Exception:
            stream.close()
            self._portal_err.emit()
            return
        self._kwin = stream
        self._portal_ok.emit(int(fps))

    def _start_portal(self, fps):
        token = str(self.config.get('screencast_token') or '')
        cast = ScreenCast()
        try:
            try:
                cast.open(token)
            except Exception:
                if token:
                    self.config.save(screencast_token='')
                    cast.close()
                    cast = ScreenCast()
                    cast.open('')
                else:
                    raise
        except Exception:
            self._portal_err.emit()
            return
        self._cast = cast
        if cast.restore_token:
            self.config.save(screencast_token=cast.restore_token)
        self._portal_ok.emit(int(fps))

    def _portal_ready(self, fps):
        if self._stopping or (not self._kwin and (not self._cast or self._cast.fd is None)):
            self._starting = False
            self._close_cast()
            if self._stopping:
                self.error.emit('')
            return
        if gst_pipewire_ready():
            self.backend = 'gst'
            if self.target and gst_encoder() == 'vp8enc':
                self.target = Path(self.target).with_suffix('.webm')
            fds = (int(self._cast.fd),) if self._cast and self._cast.fd is not None else ()
            self._launch_process('gst', 'screen', fps, pass_fds=fds)
            return
        if ffmpeg_pipewire_ready():
            self.backend = 'pipewire'
            self._launch_process('pipewire', 'screen', fps)
            return
        self._portal_failed()

    def _portal_failed(self):
        self._starting = False
        self._close_cast()
        if self._stopping:
            self.error.emit('')
        else:
            self.error.emit('Не удалось начать запись экрана.')

    def _start_obs(self, fps):
        proc = None
        owned = False
        client = None
        try:
            output = self.config.root / 'obs-out'
            settings = obsmod.ensure_profile(output, fps=fps)
            password = str(settings.get('server_password') or '')
            port = int(settings.get('server_port') or obsmod.PORT)
            if not obsmod.obs_running():
                proc = obsmod.launch_obs()
                owned = True
            try:
                client = obsmod.wait_for_client(port, password, timeout=22)
            except OSError:
                # A previous F7 can leave our OBS in the tray with the
                # websocket still closed. Restart that process once.
                if owned or not obsmod.framedock_obs_running():
                    raise
                obsmod.stop_framedock_obs()
                proc = obsmod.launch_obs()
                owned = True
                client = obsmod.wait_for_client(port, password, timeout=22)
            try:
                client.request('SetCurrentProfile', {'profileName': obsmod.PROFILE}, timeout=15)
            except OSError:
                pass
            try:
                client.request('SetCurrentSceneCollection', {'sceneCollectionName': obsmod.PROFILE}, timeout=20)
            except OSError:
                pass
            try:
                client.request('SetCurrentProgramScene', {'sceneName': obsmod.SCENE}, timeout=8)
            except OSError:
                pass
            output = self.config.root / 'obs-out'
            output.mkdir(parents=True, exist_ok=True)
            try:
                client.request('SetRecordDirectory', {'recordDirectory': str(output)}, timeout=8)
            except OSError:
                pass
            status = {}
            try:
                status = client.request('GetRecordStatus')
            except OSError:
                status = {}
            if not status.get('outputActive'):
                try:
                    client.request('StartRecord', timeout=8)
                except (OSError, TimeoutError):
                    pass
            deadline = time.time() + 20
            active = False
            while time.time() < deadline:
                try:
                    status = client.request('GetRecordStatus', timeout=4)
                except (OSError, TimeoutError):
                    time.sleep(0.3)
                    continue
                if status.get('outputActive'):
                    active = True
                    break
                time.sleep(0.3)
            if not active:
                raise OSError('OBS did not start recording')
        except Exception as exc:
            if client is not None:
                client.close()
            self._obs_proc = proc
            self._obs_owned = owned
            self._obs_error = str(exc)
            self._obs_err.emit()
            return
        self._obs = client
        self._obs_proc = proc
        self._obs_owned = owned
        self._obs_ok.emit()

    def _obs_started(self):
        self._starting = False
        if self._stopping:
            self.stop()
            return
        self._watch.start()
        self.started.emit()

    def _obs_failed(self):
        self._starting = False
        proc = self._obs_proc
        owned = self._obs_owned
        self._obs_proc = None
        self._obs_owned = False
        if owned and proc and proc.poll() is None:
            proc.terminate()
        if self._stopping:
            self.error.emit('')
        elif 'did not start recording' in (self._obs_error or ''):
            self.error.emit('OBS не начал запись. Если система спрашивала экран, подтверди его и нажми F7 ещё раз.')
        else:
            self.error.emit('Не удалось связаться с OBS. Закрой OBS и нажми F7 ещё раз.')

    def stop(self):
        if self._starting:
            self._stopping = True
            return
        if not self.busy or self._stopping:
            return
        self._stopping = True
        if self._obs is not None:
            threading.Thread(target=self._stop_obs, daemon=True).start()
            return
        if self.backend == 'spectacle':
            kind = {'region': 'r', 'window': 'w'}.get(self.mode, 's')
            try:
                subprocess.Popen(
                    ['spectacle', '--background', '--nonotify', '--record', kind],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except OSError:
                pass
        if self.process and self.process.poll() is None:
            try:
                os.killpg(self.process.pid, signal.SIGINT)
            except OSError:
                try:
                    self.process.send_signal(signal.SIGINT)
                except OSError:
                    pass
        QTimer.singleShot(8000, self._force_stop)

    def _stop_obs(self):
        path = ''
        client = self._obs
        try:
            if client is not None:
                data = client.request('StopRecord', timeout=12)
                path = str(data.get('outputPath') or '')
        except Exception:
            path = ''
        self._obs_done.emit(path)

    def _obs_stopped(self, path):
        self._watch.stop()
        client = self._obs
        self._obs = None
        if client is not None:
            client.close()
        if self._obs_owned and self._obs_proc is not None:
            if self._obs_proc.poll() is None:
                self._obs_proc.terminate()
                try:
                    self._obs_proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    self._obs_proc.kill()
                    try:
                        self._obs_proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        pass
        self._obs_proc = None
        self._obs_owned = False
        target = self.target
        self.target = None
        source = Path(path) if path else None
        if source and source.exists() and source.stat().st_size and target:
            try:
                if source.resolve() != Path(target).resolve():
                    shutil.move(str(source), str(target))
            except OSError:
                target = source
        self._accept_file(target)

    def _force_stop(self):
        if self.process and self.process.poll() is None:
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except OSError:
                self.process.kill()

    def _check_output(self):
        if self._obs is not None:
            return
        if self.process and self.process.poll() is not None:
            self._done(self.process.returncode)

    def _done(self, code):
        if not self.process:
            return
        self._watch.stop()
        self.process = None
        self._close_cast()
        target = self.target
        self.target = None
        self._exit_code = code if code is not None else 0
        if target and (not Path(target).exists() or Path(target).stat().st_size == 0):
            found = self._find_loose_recording()
            if found:
                target = found
        if target and (not Path(target).exists() or Path(target).stat().st_size == 0) and self._stopping:
            QTimer.singleShot(600, lambda path=target: self._accept_file(path))
            return
        self._accept_file(target)

    def _find_loose_recording(self):
        if self.backend != 'spectacle':
            return None
        roots = [Path.home() / 'Videos', Path.home() / 'Видео', self.config.captures]
        newest = None
        newest_mtime = self._started_at - 1
        for root in roots:
            if not root.exists():
                continue
            for path in root.rglob('*'):
                if path.suffix.lower() not in VIDEO_EXT:
                    continue
                try:
                    mtime = path.stat().st_mtime
                except OSError:
                    continue
                if mtime >= newest_mtime and path.stat().st_size:
                    newest = path
                    newest_mtime = mtime
        return newest

    def _close_cast(self):
        if self._cast is not None:
            self._cast.close()
            self._cast = None
        if self._kwin is not None:
            self._kwin.close()
            self._kwin = None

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
