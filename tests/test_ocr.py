import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtGui import QColor, QImage

from framedock.core import Library

FAKE_TESSERACT = '''#!/usr/bin/python3
import os
import sys

if "--list-langs" in sys.argv:
    print("List of available languages (2):")
    print("eng")
    print("rus")
    sys.exit(0)

if os.environ.get("FAKE_OCR_FAIL"):
    print("simulated recognition failure", file=sys.stderr)
    sys.exit(1)

header = ["level", "page_num", "block_num", "par_num", "line_num", "word_num",
          "left", "top", "width", "height", "conf", "text"]
print("\\t".join(header))
if os.environ.get("FAKE_OCR_EMPTY"):
    sys.exit(0)
words = [
    ("Project", "95.0"), ("Aurora", "92.0"), ("noise", "5.0"),
    ("Совещание", "88.0"), ("завтра", "87.0"), ("queued", "91.0"),
]
for index, (word, confidence) in enumerate(words):
    print("\\t".join(["5", "1", "1", "1", "1", str(index),
                      "0", "0", "10", "10", confidence, word]))
'''


class OCRTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = Library(self.root)
        self.fake = self.root / 'fake-tesseract'
        self.fake.write_text(FAKE_TESSERACT, encoding='utf-8')
        self.fake.chmod(0o755)
        self.env = patch.dict(os.environ, {'FRAMEDOCK_TESSERACT': str(self.fake)}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.image = self.root / 'shot.png'
        canvas = QImage(320, 120, QImage.Format_RGB32)
        canvas.fill(QColor('#ffffff'))
        self.assertTrue(canvas.save(str(self.image), 'PNG'))

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_languages_are_configured_and_fall_back(self):
        self.assertTrue(self.db.ocr_available())
        self.assertEqual(self.db.ocr_languages('rus'), 'rus')
        self.assertEqual(self.db.ocr_languages('eng+rus'), 'eng+rus')
        self.assertEqual(self.db.ocr_languages('deu'), 'eng+rus')
        self.assertEqual(self.db.ocr_languages(''), 'eng+rus')

    def test_index_stores_text_and_search_matches_terms(self):
        item = self.db.add(self.image)
        result = self.db.ocr_index(item)
        self.assertEqual(result['error'], '')
        self.assertEqual(result['language'], 'eng+rus')
        text = self.db.ocr_text(item)
        self.assertIn('Project', text)
        self.assertIn('Совещание', text)
        self.assertNotIn('noise', text)
        self.assertEqual([row['id'] for row in self.db.rows('all', 'project')], [item])
        self.assertEqual([row['id'] for row in self.db.rows('all', 'совещание')], [item])
        self.assertEqual([row['id'] for row in self.db.rows('all', 'project aurora')], [item])
        self.assertEqual(self.db.rows('all', 'project missing'), [])
        self.assertIn('Project', self.db.rows('all', 'project')[0]['ocr_snippet'])

    def test_stats_pending_and_reindex_after_file_change(self):
        item = self.db.add(self.image)
        self.assertEqual(self.db.ocr_stats()['pending'], 1)
        self.db.ocr_index(item)
        stats = self.db.ocr_stats()
        self.assertEqual((stats['total'], stats['indexed'], stats['pending']), (1, 1, 0))
        self.assertEqual(self.db.ocr_pending(), [])
        os.utime(self.image, (self.image.stat().st_atime, self.image.stat().st_mtime + 10))
        self.assertEqual(len(self.db.ocr_pending()), 1)
        self.db.ocr_index(item)
        self.assertEqual(self.db.ocr_pending(), [])
        self.assertEqual(self.db.ocr_clear(), 1)
        self.assertEqual(self.db.ocr_stats()['indexed'], 0)

    def test_failure_keeps_previous_text_and_stops_retrying(self):
        item = self.db.add(self.image)
        self.db.ocr_index(item)
        os.utime(self.image, (self.image.stat().st_atime, self.image.stat().st_mtime + 10))
        with patch.dict(os.environ, {'FAKE_OCR_FAIL': '1'}):
            for _ in range(3):
                result = self.db.ocr_index(item)
                self.assertNotEqual(result['error'], '')
        self.assertIn('Project', self.db.ocr_text(item))
        self.assertGreaterEqual(self.db.ocr_stats()['errors'], 1)
        self.assertEqual(self.db.ocr_pending(), [])

    def test_images_without_text_are_marked_as_processed(self):
        item = self.db.add(self.image)
        with patch.dict(os.environ, {'FAKE_OCR_EMPTY': '1'}):
            result = self.db.ocr_index(item)
        self.assertEqual(result['error'], '')
        self.assertEqual(self.db.ocr_text(item), '')
        stats = self.db.ocr_stats()
        self.assertEqual(stats['indexed'], 1)
        self.assertEqual(stats['pending'], 0)
        self.assertEqual(self.db.ocr_pending(), [])
    def test_trash_is_skipped_and_permanent_delete_removes_text(self):
        item = self.db.add(self.image)
        self.db.ocr_index(item)
        self.db.trash([item])
        self.assertEqual(self.db.ocr_stats()['total'], 0)
        self.assertEqual(self.db.ocr_stats()['indexed'], 0)
        self.assertEqual(self.db.ocr_pending(), [])
        self.db.restore([item])
        self.assertEqual(self.db.ocr_stats()['indexed'], 1)
        self.db.trash([item])
        self.assertEqual(self.db.delete_permanently([item])['deleted'], 1)
        self.assertEqual(self.db.ocr_text(item), '')


if __name__ == '__main__':
    unittest.main()
