"""Talk to OBS Studio for optional screen recording.

FrameDock keeps its own OBS profile and scene collection, starts OBS in the
tray, records through the local websocket, then copies the file into the
library.  If FrameDock launched OBS, it also closes that process afterwards.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import subprocess
import time
import uuid
from pathlib import Path

PROFILE = 'FrameDock'
SCENE = 'FrameDock'
PORT = 4455


def obs_command():
    from shutil import which
    if which('obs'):
        return ['obs']
    if which('obs-studio'):
        return ['obs-studio']
    if which('flatpak'):
        try:
            result = subprocess.run(
                ['flatpak', 'info', 'com.obsproject.Studio'],
                capture_output=True, timeout=4,
            )
            if result.returncode == 0:
                return ['flatpak', 'run', 'com.obsproject.Studio']
        except (OSError, subprocess.SubprocessError):
            pass
    return []


def obs_binary():
    command = obs_command()
    return command[0] if command else ''


def config_root():
    if obs_command()[:1] == ['flatpak']:
        return Path.home() / '.var/app/com.obsproject.Studio/config/obs-studio'
    return Path.home() / '.config' / 'obs-studio'


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def _read_json(path):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def ensure_profile(output_dir, fps=60, width=1920, height=1080, root=None):
    """Create or refresh the FrameDock OBS profile, scene and websocket."""
    root = Path(root or config_root())
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    fps = 30 if int(fps) == 30 else 60
    width = max(640, int(width or 1920))
    height = max(360, int(height or 1080))

    global_ini = root / 'global.ini'
    if not global_ini.exists():
        _write(global_ini, '[General]\nFirstRun=false\nEnableAutoUpdates=false\n')
    else:
        text = global_ini.read_text(encoding='utf-8', errors='replace')
        if 'FirstRun=true' in text:
            _write(global_ini, text.replace('FirstRun=true', 'FirstRun=false'))
        elif 'FirstRun=' not in text:
            _write(global_ini, text.rstrip() + '\nFirstRun=false\n')
    text = global_ini.read_text(encoding='utf-8', errors='replace')
    if 'SysTrayMinimizeToTray=' not in text:
        if '[BasicWindow]' not in text:
            text = text.rstrip() + '\n\n[BasicWindow]\n'
        text = text.rstrip() + '\nSysTrayEnabled=true\nSysTrayMinimizeToTray=true\n'
        _write(global_ini, text)

    profile_dir = root / 'basic' / 'profiles' / PROFILE
    _write(profile_dir / 'basic.ini', '\n'.join([
        '[General]',
        f'Name={PROFILE}',
        '',
        '[Output]',
        'Mode=Simple',
        'FilenameFormatting=FrameDock_%CCYY-%MM-%DD_%hh-%mm-%ss',
        'DelayEnable=false',
        'Reconnect=false',
        '',
        '[SimpleOutput]',
        'FilePath=' + str(output_dir),
        'RecFormat2=mkv',
        'VBitrate=8000',
        'ABitrate=160',
        'Preset=veryfast',
        'RecEncoder=x264',
        'StreamEncoder=x264',
        'RecQuality=Stream',
        '',
        '[Video]',
        f'BaseCX={width}',
        f'BaseCY={height}',
        f'OutputCX={width}',
        f'OutputCY={height}',
        'FPSType=0',
        f'FPSCommon={fps}',
        '',
        '[Audio]',
        'SampleRate=48000',
        'ChannelSetup=Stereo',
        '',
    ]))

    def _audio_source(name, source_id):
        return {
            'prev_ver': 536870914,
            'name': name,
            'uuid': str(uuid.uuid4()),
            'id': source_id,
            'versioned_id': source_id,
            'settings': {'device_id': 'default'},
            'mixers': 255,
            'sync': 0,
            'flags': 0,
            'volume': 1.0,
            'balance': 0.5,
            'enabled': True,
            'muted': False,
            'push-to-mute': False,
            'push-to-mute-delay': 0,
            'push-to-talk': False,
            'push-to-talk-delay': 0,
            'hotkeys': {},
            'deinterlace_mode': 0,
            'deinterlace_field_order': 0,
            'monitoring_type': 0,
            'private_settings': {},
        }

    def _add_audio_sources(data):
        sources = data.get('sources') if isinstance(data, dict) else None
        if not isinstance(sources, list):
            return False
        ids = {item.get('id') for item in sources if isinstance(item, dict)}
        changed = False
        if 'pulse_output_capture' not in ids and 'pipewire_output_capture' not in ids:
            sources.append(_audio_source('Desktop Audio', 'pulse_output_capture'))
            changed = True
        if 'pulse_input_capture' not in ids and 'pipewire_input_capture' not in ids:
            sources.append(_audio_source('Mic', 'pulse_input_capture'))
            changed = True
        return changed

    source_uuid = str(uuid.uuid4())
    scene_uuid = str(uuid.uuid4())
    collection = {
        'name': PROFILE,
        'sources': [
            {
                'prev_ver': 536870914,
                'name': 'Screen',
                'uuid': source_uuid,
                'id': 'pipewire-screen-capture-source',
                'versioned_id': 'pipewire-screen-capture-source',
                'settings': {'ShowCursor': True},
                'mixers': 0,
                'sync': 0,
                'flags': 0,
                'volume': 1.0,
                'balance': 0.5,
                'enabled': True,
                'muted': False,
                'push-to-mute': False,
                'push-to-mute-delay': 0,
                'push-to-talk': False,
                'push-to-talk-delay': 0,
                'hotkeys': {},
                'deinterlace_mode': 0,
                'deinterlace_field_order': 0,
                'monitoring_type': 0,
                'private_settings': {},
            },
            {
                'prev_ver': 536870914,
                'name': SCENE,
                'uuid': scene_uuid,
                'id': 'scene',
                'versioned_id': 'scene',
                'settings': {
                    'id_counter': 1,
                    'custom_size': False,
                    'items': [{
                        'name': 'Screen',
                        'source_uuid': source_uuid,
                        'visible': True,
                        'locked': False,
                        'rot': 0.0,
                        'scale_ref': {'x': float(width), 'y': float(height)},
                        'align': 5,
                        'bounds_type': 2,
                        'bounds_align': 0,
                        'bounds_crop': False,
                        'crop_left': 0, 'crop_top': 0, 'crop_right': 0, 'crop_bottom': 0,
                        'id': 1,
                        'group_item_backup': False,
                        'pos': {'x': 0.0, 'y': 0.0},
                        'scale': {'x': 1.0, 'y': 1.0},
                        'bounds': {'x': float(width), 'y': float(height)},
                        'scale_filter': 'disable',
                        'blend_method': 'default',
                        'blend_type': 'normal',
                        'show_transition': {'duration': 0},
                        'hide_transition': {'duration': 0},
                        'private_settings': {},
                    }],
                },
                'mixers': 0,
                'sync': 0,
                'flags': 0,
                'volume': 1.0,
                'balance': 0.5,
                'enabled': True,
                'muted': False,
                'push-to-mute': False,
                'push-to-mute-delay': 0,
                'push-to-talk': False,
                'push-to-talk-delay': 0,
                'hotkeys': {},
                'deinterlace_mode': 0,
                'deinterlace_field_order': 0,
                'monitoring_type': 0,
                'private_settings': {},
            },
        ],
        'groups': [],
        'scene_order': [{'name': SCENE}],
        'current_scene': SCENE,
        'current_program_scene': SCENE,
        'canvases': [],
        'current_transition': 'Fade',
        'transition_duration': 300,
        'transitions': [],
        'quick_transitions': [],
        'saved_projectors': [],
        'preview_locked': False,
        'scaling_enabled': False,
        'scaling_level': 0,
        'scaling_off_x': 0.0,
        'scaling_off_y': 0.0,
        'modules': {},
    }
    _add_audio_sources(collection)
    scenes = root / 'basic' / 'scenes'
    scenes.mkdir(parents=True, exist_ok=True)
    scene_path = scenes / f'{PROFILE}.json'
    # Keep an existing collection so OBS can reuse the PipeWire restore token.
    # Audio sources are added beside it; the screen source itself is left alone.
    if not scene_path.exists():
        scene_path.write_text(json.dumps(collection, indent=2), encoding='utf-8')
    else:
        existing = _read_json(scene_path)
        if existing and _add_audio_sources(existing):
            scene_path.write_text(json.dumps(existing, indent=2), encoding='utf-8')

    plugin = root / 'plugin_config' / 'obs-websocket' / 'config.json'
    current = _read_json(plugin)
    if not current:
        current = {
            'alerts_enabled': False,
            'auth_required': False,
            'first_load': False,
            'server_enabled': True,
            'server_port': PORT,
            'server_password': '',
        }
        plugin.parent.mkdir(parents=True, exist_ok=True)
        plugin.write_text(json.dumps(current, indent=2), encoding='utf-8')
    elif not current.get('server_enabled'):
        current['server_enabled'] = True
        current.setdefault('server_port', PORT)
        plugin.write_text(json.dumps(current, indent=2), encoding='utf-8')
    return current


def websocket_settings(root=None):
    data = _read_json(Path(root or config_root()) / 'plugin_config' / 'obs-websocket' / 'config.json')
    return {
        'enabled': bool(data.get('server_enabled', True)),
        'port': int(data.get('server_port') or PORT),
        'password': str(data.get('server_password') or ''),
        'auth': bool(data.get('auth_required')),
    }


def _obs_processes():
    found = []
    proc = Path('/proc')
    if not proc.exists():
        return found
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            raw = (entry / 'cmdline').read_bytes()
        except OSError:
            continue
        args = [part.decode('utf-8', 'replace') for part in raw.split(b'\0') if part]
        if not args:
            continue
        names = [Path(arg).name for arg in args[:6]]
        if any(name in ('obs', 'obs-studio') for name in names) or 'com.obsproject.Studio' in args:
            found.append((int(entry.name), args))
    return found


def obs_running():
    if _obs_processes():
        return True
    try:
        result = subprocess.run(['pgrep', '-x', 'obs'], capture_output=True, timeout=2)
        if result.returncode == 0:
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        result = subprocess.run(['pgrep', '-x', 'obs-studio'], capture_output=True, timeout=2)
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def framedock_obs_running():
    for _pid, args in _obs_processes():
        if '--profile' in args and PROFILE in args:
            return True
        if '--collection' in args and PROFILE in args:
            return True
    return False


def stop_framedock_obs():
    for pid, args in _obs_processes():
        if PROFILE not in args:
            continue
        if '--profile' not in args and '--collection' not in args:
            continue
        try:
            os.kill(pid, 15)
        except OSError:
            pass
    deadline = time.time() + 4
    while time.time() < deadline and framedock_obs_running():
        time.sleep(0.2)
    if framedock_obs_running():
        for pid, args in _obs_processes():
            if PROFILE in args and ('--profile' in args or '--collection' in args):
                try:
                    os.kill(pid, 9)
                except OSError:
                    pass


def launch_obs():
    command = obs_command()
    if not command:
        raise RuntimeError('missing-obs')
    args = command + [
        '--disable-shutdown-check', '--minimize-to-tray',
        '--profile', PROFILE, '--collection', PROFILE, '--scene', SCENE,
    ]
    return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class ObsClient:
    """Minimal obs-websocket 5 client. Only the recording calls are needed."""

    def __init__(self, host='127.0.0.1', port=PORT, password=''):
        self.host = host
        self.port = int(port)
        self.password = password or ''
        self.sock = None
        self._buf = b''
        self._id = 0

    def connect(self, timeout=3):
        self.close()
        self._buf = b''
        sock = socket.create_connection((self.host, self.port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            f'GET / HTTP/1.1\r\nHost: {self.host}:{self.port}\r\n'
            'Upgrade: websocket\r\nConnection: Upgrade\r\n'
            f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n'
        )
        sock.sendall(request.encode())
        header = b''
        while b'\r\n\r\n' not in header:
            chunk = sock.recv(4096)
            if not chunk:
                raise OSError('OBS websocket closed during handshake')
            header += chunk
        head, _, rest = header.partition(b'\r\n\r\n')
        if b'101' not in head.split(b'\r\n', 1)[0]:
            raise OSError('OBS websocket handshake failed')
        # OBS often sends Hello in the same packet as the HTTP upgrade.
        self._buf = rest
        sock.settimeout(1)
        self.sock = sock
        hello = self._recv_until(time.time() + max(3, timeout))
        if hello.get('op') != 0:
            raise OSError('OBS websocket hello missing')
        identify = {'rpcVersion': 1}
        auth = (hello.get('d') or {}).get('authentication')
        if auth:
            if not self.password:
                raise OSError('OBS websocket password required')
            secret = base64.b64encode(hashlib.sha256((self.password + auth['salt']).encode()).digest()).decode()
            identify['authentication'] = base64.b64encode(
                hashlib.sha256((secret + auth['challenge']).encode()).digest()
            ).decode()
        self._send({'op': 1, 'd': identify})
        identified = self._recv_until(time.time() + max(3, timeout))
        if identified.get('op') != 2:
            raise OSError('OBS websocket identify failed')

    def _recv_until(self, deadline):
        while True:
            try:
                return self._recv()
            except TimeoutError:
                if time.time() >= deadline:
                    raise
                continue

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None
        self._buf = b''

    def request(self, request_type, data=None, timeout=8):
        self._id += 1
        request_id = str(self._id)
        payload = {'requestType': request_type, 'requestId': request_id}
        if data:
            payload['requestData'] = data
        self._send({'op': 6, 'd': payload})
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                message = self._recv()
            except TimeoutError:
                continue
            if message.get('op') != 7:
                continue
            body = message.get('d') or {}
            if body.get('requestId') != request_id:
                continue
            status = body.get('requestStatus') or {}
            if not status.get('result'):
                raise OSError(status.get('comment') or request_type + ' failed')
            return body.get('responseData') or {}
        raise TimeoutError(request_type)

    def _send(self, payload):
        raw = json.dumps(payload).encode()
        header = bytearray([0x81])
        mask_bit = 0x80
        length = len(raw)
        if length < 126:
            header.append(mask_bit | length)
        elif length < 65536:
            header.append(mask_bit | 126)
            header.extend(struct.pack('!H', length))
        else:
            header.append(mask_bit | 127)
            header.extend(struct.pack('!Q', length))
        mask = os.urandom(4)
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(raw))
        self.sock.sendall(header + masked)

    def _recv(self):
        header = self._read(2)
        opcode = header[0] & 0x0F
        length = header[1] & 0x7F
        masked = header[1] & 0x80
        if length == 126:
            length = struct.unpack('!H', self._read(2))[0]
        elif length == 127:
            length = struct.unpack('!Q', self._read(8))[0]
        mask = self._read(4) if masked else b''
        data = self._read(length)
        if masked:
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        if opcode == 0x8:
            raise OSError('OBS websocket closed')
        if opcode == 0x9:
            return self._recv()
        return json.loads(data.decode())

    def _read(self, size):
        while len(self._buf) < size:
            try:
                piece = self.sock.recv(size - len(self._buf))
            except socket.timeout:
                raise TimeoutError('OBS websocket read timed out')
            if not piece:
                raise OSError('OBS websocket closed')
            self._buf += piece
        data, self._buf = self._buf[:size], self._buf[size:]
        return data


def wait_for_client(port, password, timeout=20):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        client = ObsClient(port=port, password=password)
        try:
            client.connect(timeout=1.5)
            return client
        except OSError as exc:
            last = exc
            client.close()
            time.sleep(0.4)
    raise OSError(str(last) if last else 'OBS websocket timeout')
