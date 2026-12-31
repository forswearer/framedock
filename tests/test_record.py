import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from framedock.core import Config, Library
from framedock.record import Recorder, is_video, recording_backend
from framedock.ui import Window
from PySide6.QtWidgets import QApplication


class RecordHelpersTests(unittest.TestCase):
    def test_video_suffixes(self):
        self.assertTrue(is_video('clip.webm'))
        self.assertTrue(is_video('clip.MP4'))
        self.assertFalse(is_video('shot.png'))

    def test_backend_prefers_gpu_recorder_then_spectacle(self):
        with patch('framedock.record._which', side_effect=lambda name: '/usr/bin/' + name if name == 'gpu-screen-recorder' else ''):
            self.assertEqual(recording_backend(), 'gsr')
        with patch('framedock.record._which', side_effect=lambda name: '/usr/bin/spectacle' if name == 'spectacle' else ''):
            self.assertEqual(recording_backend(), 'spectacle')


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
            start.assert_called_once_with('screen')
            take.assert_not_called()

    def test_screenshot_during_recording_uses_the_fast_png_path(self):
        self.window.recorder.process = object()
        with patch.object(self.window.capture, 'take') as take:
            self.window.take('capture')
            self.assertTrue(self.window.capture.fast)
            take.assert_called_once_with('capture')
        self.window.recorder.process = None
