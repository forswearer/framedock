import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import json
import socket
import tempfile
import threading
import time
import unittest
from PySide6.QtCore import QEventLoop, QTimer
from pathlib import Path
from unittest.mock import patch

from framedock.core import Config, Library
from framedock.obs import ObsClient, ensure_profile
from framedock.record import Recorder, _ffmpeg_x11_args, _gst_args, audio_devices, is_video, recording_backend
from framedock.ui import Window
from PySide6.QtWidgets import QApplication


class RecordHelpersTests(unittest.TestCase):
    def test_video_suffixes(self):
        self.assertTrue(is_video('clip.webm'))
        self.assertTrue(is_video('clip.MP4'))
        self.assertFalse(is_video('shot.png'))

    def test_backend_prefers_kwin_then_gpu_recorder(self):
        with patch('framedock.record._wayland', return_value=True), \
             patch('framedock.kwin.available', return_value=True), \
             patch('framedock.record.pipewire_encoder_ready', return_value=True):
            self.assertEqual(recording_backend(), 'kwin')
        with patch('framedock.record._wayland', return_value=False), \
             patch('framedock.record._which', side_effect=lambda name: '/usr/bin/' + name if name == 'gpu-screen-recorder' else ''):
            self.assertEqual(recording_backend(), 'gsr')
        with patch('framedock.record._wayland', return_value=True), \
             patch('framedock.kwin.available', return_value=False), \
             patch('framedock.record._which', side_effect=lambda name: '/usr/bin/spectacle' if name == 'spectacle' else ''):
            self.assertEqual(recording_backend(), '')

    def test_obs_engine_needs_obs(self):
        with patch('framedock.record._wayland', return_value=False), \
             patch('framedock.obs.obs_binary', return_value=''):
            self.assertEqual(recording_backend('obs'), '')
        with patch('framedock.record._wayland', return_value=False), \
             patch('framedock.obs.obs_binary', return_value='/usr/bin/obs'):
            self.assertEqual(recording_backend('obs'), 'obs')

    def test_obs_engine_on_wayland_records_without_obs(self):
        with patch('framedock.record._wayland', return_value=True), \
             patch('framedock.kwin.available', return_value=True), \
             patch('framedock.record.pipewire_encoder_ready', return_value=True), \
             patch('framedock.obs.obs_binary', return_value='/usr/bin/obs'):
            self.assertEqual(recording_backend('obs'), 'kwin')

    def test_obs_profile_is_written_for_framedock(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'obs'
            output = Path(temp) / 'out'
            settings = ensure_profile(output, fps=30, width=1280, height=720, root=root)
            self.assertTrue((root / 'basic' / 'profiles' / 'FrameDock' / 'basic.ini').exists())
            scene = (root / 'basic' / 'scenes' / 'FrameDock.json').read_text(encoding='utf-8')
            self.assertIn('pipewire-screen-capture-source', scene)
            self.assertIn('pulse_output_capture', scene)
            self.assertIn('pulse_input_capture', scene)
            self.assertIn(str(output), (root / 'basic' / 'profiles' / 'FrameDock' / 'basic.ini').read_text(encoding='utf-8'))
            self.assertTrue(settings.get('server_enabled'))
            profile = (root / 'basic' / 'profiles' / 'FrameDock' / 'basic.ini').read_text(encoding='utf-8')
            self.assertIn('FPSCommon=30', profile)
            self.assertIn('RecFormat2=mkv', profile)
            self.assertIn(str(output), profile)
            self.assertIn('FirstRun=false', (root / 'global.ini').read_text(encoding='utf-8'))
            scene_path = root / 'basic' / 'scenes' / 'FrameDock.json'
            scene_path.write_text('{"keep": true}', encoding='utf-8')
            ensure_profile(output, fps=30, width=1280, height=720, root=root)
            self.assertEqual(scene_path.read_text(encoding='utf-8'), '{"keep": true}')
            scene_path.write_text(json.dumps({
                'sources': [{'name': 'Screen', 'id': 'pipewire-screen-capture-source', 'settings': {'RestoreToken': 'kept'}}],
            }), encoding='utf-8')
            ensure_profile(output, fps=30, width=1280, height=720, root=root)
            saved = json.loads(scene_path.read_text(encoding='utf-8'))
            screen = next(item for item in saved['sources'] if item['id'] == 'pipewire-screen-capture-source')
            self.assertEqual(screen['settings']['RestoreToken'], 'kept')
            self.assertIn('pulse_output_capture', {item['id'] for item in saved['sources']})

    def test_audio_devices_are_desktop_monitor_and_microphone(self):
        listing = '1 sink.monitor PipeWire\n2 mic PipeWire\n'
        def fake_pactl(*args):
            if args[:3] == ('list', 'short', 'sources'):
                return listing
            if args == ('get-default-sink',):
                return 'sink\n'
            if args == ('get-default-source',):
                return 'mic\n'
            return ''
        with patch('framedock.record._pactl', side_effect=fake_pactl):
            self.assertEqual(audio_devices(), ['sink.monitor', 'mic'])

    def test_recording_pipeline_keeps_desktop_audio(self):
        with patch('framedock.record.gst_encoder', return_value='x264enc'), \
             patch('framedock.record.gst_audio_encoder', return_value='avenc_aac'), \
             patch('framedock.record._gst_has', return_value=True):
            pipeline = _gst_args(7, 30, '/tmp/clip.mp4', devices=['sink.monitor', 'mic'])
        self.assertIn('device=sink.monitor', pipeline)
        self.assertIn('device=mic', pipeline)
        self.assertIn('audiomixer', pipeline)
        self.assertIn('pass=qual', pipeline)
        self.assertIn('quantizer=18', pipeline)
        video_only = _ffmpeg_x11_args(30, '/tmp/clip.mp4', 'libx264', devices=[])
        self.assertNotIn('-f', [video_only[i] for i, item in enumerate(video_only) if video_only[max(i - 1, 0)] == 'pulse'])
        with_audio = _ffmpeg_x11_args(30, '/tmp/clip.mp4', 'libx264', devices=['sink.monitor', 'mic'])
        pulse_at = with_audio.index('-f', with_audio.index('x11grab') + 1)
        self.assertEqual(with_audio[pulse_at:pulse_at + 2], ['-f', 'pulse'])
        self.assertLess(with_audio.index('sink.monitor'), with_audio.index('libx264'))

    def test_obs_client_keeps_hello_sent_with_the_handshake(self):
        server = socket.socket()
        server.bind(('127.0.0.1', 0))
        server.listen(1)
        port = server.getsockname()[1]
        hello = json.dumps({'op': 0, 'd': {'obsWebSocketVersion': '5.0.0', 'rpcVersion': 1}}).encode()
        identified = json.dumps({'op': 2, 'd': {'negotiatedRpcVersion': 1}}).encode()

        def frame(payload):
            return bytes([0x81, len(payload)]) + payload

        def serve():
            conn, _addr = server.accept()
            data = b''
            while b'\r\n\r\n' not in data:
                data += conn.recv(4096)
            # Hello shares the packet with the HTTP upgrade. The client used
            # to discard those bytes and then wait forever for a second Hello.
            conn.sendall(b'HTTP/1.1 101 Switching Protocols\r\n\r\n' + frame(hello))
            conn.settimeout(3)
            try:
                conn.recv(4096)
            except socket.timeout:
                pass
            conn.sendall(frame(identified))
            conn.close()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        client = ObsClient(port=port)
        client.connect(timeout=3)
        self.assertIsNotNone(client.sock)
        client.close()
        thread.join(timeout=3)
        server.close()

    def test_obs_client_waits_when_hello_arrives_late(self):
        server = socket.socket()
        server.bind(('127.0.0.1', 0))
        server.listen(1)
        port = server.getsockname()[1]
        hello = json.dumps({'op': 0, 'd': {'obsWebSocketVersion': '5.0.0', 'rpcVersion': 1}}).encode()
        identified = json.dumps({'op': 2, 'd': {'negotiatedRpcVersion': 1}}).encode()

        def frame(payload):
            return bytes([0x81, len(payload)]) + payload

        def serve():
            conn, _addr = server.accept()
            data = b''
            while b'\r\n\r\n' not in data:
                data += conn.recv(4096)
            conn.sendall(b'HTTP/1.1 101 Switching Protocols\r\n\r\n')
            time.sleep(1.4)
            conn.sendall(frame(hello))
            conn.settimeout(3)
            try:
                conn.recv(4096)
            except socket.timeout:
                pass
            conn.sendall(frame(identified))
            conn.close()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        client = ObsClient(port=port)
        client.connect(timeout=3)
        self.assertIsNotNone(client.sock)
        client.close()
        thread.join(timeout=3)
        server.close()


class RecordWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = Config(self.temp.name)
        self.config.save(capture_dir=str(Path(self.temp.name) / 'captures'))
        self.lib = Library(self.config.root)
        self.window = Window(self.config, self.lib, services=False)

    def tearDown(self):
        self.window.timer.stop()
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.temp.cleanup()

    def test_record_hotkey_toggles_without_starting_a_screenshot(self):
        with patch.object(self.window.recorder, 'start') as start, patch.object(self.window.capture, 'take') as take:
            self.window.take('record')
            loop = QEventLoop()
            QTimer.singleShot(700, loop.quit)
            loop.exec()
            start.assert_called_once_with('screen')
            take.assert_not_called()

    def test_second_f7_plays_the_stop_cue_before_the_file_is_saved(self):
        self.window.recorder.process = object()
        with patch.object(self.window.recorder, 'stop') as stop, patch.object(self.window, 'play_record_sound') as play:
            self.window.take('record')
            stop.assert_called_once()
            play.assert_called_once_with('stop')
        self.window.recorder.process = None

    def test_saved_recording_does_not_play_the_stop_cue_again(self):
        with patch.object(self.window, 'play_record_sound') as play, patch.object(self.window, 'refresh'), patch.object(self.window, 'select_id'):
            self.window.recording_finished('clip')
            play.assert_not_called()

    def test_screenshot_during_recording_uses_the_fast_png_path(self):
        self.window.recorder.process = object()
        with patch.object(self.window.capture, 'take') as take:
            self.window.take('capture')
            self.assertTrue(self.window.capture.fast)
            take.assert_called_once_with('capture')
        self.window.recorder.process = None

    def test_videos_view_keeps_recordings_in_date_order(self):
        older = Path(self.temp.name) / 'old.mp4'
        newer = Path(self.temp.name) / 'new.webm'
        photo = Path(self.temp.name) / 'shot.png'
        older.write_bytes(b'video')
        newer.write_bytes(b'video')
        photo.write_bytes(b'image')
        old_id = self.lib.add(older, 'recording', created=10)
        new_id = self.lib.add(newer, 'recording', created=20)
        self.lib.add(photo, created=15)
        from PySide6.QtCore import Qt
        self.window.show_gallery('videos')
        self.app.processEvents()
        cards = [self.window.grid.item(i).data(Qt.UserRole) for i in range(self.window.grid.count())]
        cards = [row for row in cards if row]
        self.assertEqual([row['id'] for row in cards], [new_id, old_id])
        self.assertEqual(self.window.view_buttons['videos'].count, 2)
        self.window.show_gallery('all')
        self.app.processEvents()
        mixed = [self.window.grid.item(i).data(Qt.UserRole) for i in range(self.window.grid.count())]
        mixed = [row['name'] for row in mixed if row]
        self.assertEqual(mixed, ['new.webm', 'shot.png', 'old.mp4'])
