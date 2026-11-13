import json
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import tempfile
import unittest
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from framedock.core import Config, Library
from framedock.notes import NotesError, NotesStore
from framedock.notes_ui import InfiniteCanvas, NotesTextEdit
from framedock.ui import Window
from framedock.i18n import set_language


class NotesStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = NotesStore(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_note_crud_persists_across_reopen(self):
        note = self.store.add_note('Games', 'Elden Ring')
        self.store.update_note(note['id'], body_html='<p>Boss: <b>Malenia</b></p>',
                               tags=['souls', '#boss', 'souls', 'x' * 40], pinned=True)
        reopened = NotesStore(self.root)
        saved = reopened.note(note['id'])
        self.assertEqual(saved['title'], 'Elden Ring')
        self.assertEqual(saved['folder'], 'Games')
        self.assertEqual(saved['tags'], ['souls', 'boss'])
        self.assertTrue(saved['pinned'])
        self.assertEqual(reopened.path.stat().st_mode & 0o777, 0o600)

    def test_search_matches_title_body_tags_and_canvas_text(self):
        one = self.store.add_note('', 'Shopping')
        self.store.update_note(one['id'], body_html='<p>Buy milk and bread</p>', tags=['home'])
        two = self.store.add_note('', 'Schema')
        self.store.update_note(two['id'], drawing={'version': 1, 'strokes': [
            {'kind': 'text', 'x': 10, 'y': 10, 'text': 'Discord gateway'}]})
        self.assertEqual([n['id'] for n in self.store.search('milk')], [one['id']])
        self.assertEqual([n['id'] for n in self.store.search('home')], [one['id']])
        self.assertEqual([n['id'] for n in self.store.search('gateway')], [two['id']])
        self.assertEqual(self.store.search('nothing'), [])

    def test_search_does_not_leak_generated_html_css(self):
        note = self.store.add_note('', 'Styled')
        self.store.update_note(note['id'], body_html='<html><head><style>p { color: red; }</style></head>'
                                                     '<body><p>Visible words</p></body></html>')
        self.assertNotIn('color', NotesStore.note_text(note))
        self.assertIn('Visible words', NotesStore.note_text(note))

    def test_pinned_notes_sort_first_then_by_update_time(self):
        old = self.store.add_note('', 'Old')
        new = self.store.add_note('', 'New')
        self.store.update_note(old['id'], pinned=True)
        self.assertEqual([n['id'] for n in self.store.notes()][0], old['id'])
        self.store.update_note(new['id'], body_html='<p>changed</p>')
        self.assertEqual(self.store.notes()[0]['id'], old['id'])

    def test_folders_rename_delete_and_keep_notes(self):
        self.store.add_folder('Work')
        note = self.store.add_note('Work', 'Plan')
        self.store.rename_folder('Work', 'Projects')
        self.assertEqual(self.store.note(note['id'])['folder'], 'Projects')
        self.store.delete_folder('Projects')
        self.assertEqual(self.store.folders(), [])
        self.assertEqual(self.store.note(note['id'])['folder'], '')
        with self.assertRaises(NotesError):
            self.store.add_folder('   ')

    def test_delete_note_and_unknown_note_error(self):
        note = self.store.add_note('', 'Temporary')
        self.assertTrue(self.store.delete_note(note['id']))
        self.assertFalse(self.store.delete_note(note['id']))
        with self.assertRaises(NotesError):
            self.store.update_note('missing', title='nope')

    def test_corrupt_file_is_backed_up_and_store_starts_empty(self):
        self.store.path.write_text('{broken', encoding='utf-8')
        recovered = NotesStore(self.root)
        self.assertTrue(recovered.recovered)
        self.assertTrue(recovered.corrupt_backup.exists())
        self.assertEqual(recovered.notes(), [])


class NotesTextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_checklist_toggles_from_marker(self):
        edit = NotesTextEdit()
        edit.setPlainText('task')
        edit.toggle_checklist()
        self.assertTrue(edit.toPlainText().startswith('☐ '))
        edit.toggle_checklist()
        self.assertTrue(edit.toPlainText().startswith('☑ '))

    def test_canvas_zoom_is_anchored_and_resettable(self):
        canvas = InfiniteCanvas()
        canvas.resize(400, 300)
        before = canvas._world(QPointF(200, 150))
        event = QWheelEvent(QPointF(200, 150), QPointF(200, 150), QPoint(0, 0), QPoint(0, 120),
                            Qt.NoButton, Qt.ControlModifier, Qt.NoScrollPhase, False)
        canvas.wheelEvent(event)
        self.assertGreater(canvas.scale, 1.0)
        after = canvas._world(QPointF(200, 150))
        self.assertAlmostEqual(before.x(), after.x(), places=3)
        canvas.reset_zoom()
        self.assertEqual(canvas.scale, 1.0)


class NotesPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_language('en')
        self.temp = tempfile.TemporaryDirectory()
        self.config = Config(self.temp.name)
        self.config.save(capture_dir=str(Path(self.temp.name) / 'captures'))
        self.lib = Library(self.config.root)
        self.window = Window(self.config, self.lib, services=False)
        self.window.resize(1280, 820)
        self.window.show()
        self.window.show_page('notes')
        self.app.processEvents()
        self.page = self.window.notes_page

    def tearDown(self):
        self.window.timer.stop()
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.temp.cleanup()

    def test_create_edit_search_and_reopen_note(self):
        self.page.new_note()
        self.page.title_edit.setText('Release plan')
        self.page.text_edit.setHtml('<p>Ship <b>notes</b></p>')
        self.page.tags_edit.setText('work, release')
        self.page.store.add_folder('Work')
        self.page.refresh_filters()
        self.page.folder_combo.setCurrentIndex(self.page.folder_combo.findData('Work'))
        self.page.save_note()
        note = self.page.store.note(self.page.current_note_id)
        self.assertEqual(note['title'], 'Release plan')
        self.assertEqual(note['tags'], ['work', 'release'])
        self.assertEqual(note['folder'], 'Work')
        self.page.search.setText('ship')
        self.app.processEvents()
        self.assertEqual(self.page.notes.count(), 1)
        reopened = NotesStore(self.config.root)
        self.assertEqual(reopened.notes()[0]['title'], 'Release plan')

    def test_canvas_strokes_are_saved_with_the_note(self):
        self.page.new_note()
        self.page.title_edit.setText('Diagram')
        self.page.canvas.strokes = [
            {'kind': 'rect', 'x1': 10, 'y1': 10, 'x2': 90, 'y2': 60, 'color': '#e8b06a', 'width': 3},
            {'kind': 'text', 'x': 15, 'y': 40, 'text': 'API', 'color': '#f4f1ea', 'size': 18},
        ]
        self.page.save_note()
        note = self.page.store.note(self.page.current_note_id)
        self.assertEqual(len(note['drawing']['strokes']), 2)
        self.assertEqual(self.page.store.search('API')[0]['id'], self.page.current_note_id)

    def test_lock_overlay_hides_and_unlocks_the_app(self):
        self.window.lock_app()
        self.app.processEvents()
        self.assertTrue(self.window.lock_overlay.isVisible())
        self.window.unlock_app()
        self.app.processEvents()
        self.assertFalse(self.window.lock_overlay.isVisible())

    def test_new_note_does_not_copy_the_previous_note(self):
        first = self.page.store.add_note('', 'First')
        self.page.store.update_note(first['id'], body_html='<p>keep me</p>', tags=['one'])
        self.page.refresh_filters()
        self.page.notes.setCurrentRow(0)
        self.app.processEvents()
        self.page.new_note()
        self.app.processEvents()
        self.assertNotEqual(self.page.current_note_id, first['id'])
        self.assertEqual(self.page.store.note(first['id'])['title'], 'First')
        self.assertEqual(self.page.store.note(first['id'])['tags'], ['one'])
        self.assertEqual(self.page.store.note(self.page.current_note_id)['title'], '')
        self.assertEqual(self.page.store.note(self.page.current_note_id)['tags'], [])

    def test_refresh_filters_keeps_the_current_note_folder(self):
        self.page.store.add_folder('Work')
        note = self.page.store.add_note('Work', 'Keep folder')
        self.page.refresh_filters()
        self.page.notes.setCurrentRow(0)
        self.app.processEvents()
        self.assertEqual(self.page.folder_combo.currentData(), 'Work')
        self.page.refresh_filters()
        self.app.processEvents()
        self.assertEqual(self.page.store.note(note['id'])['folder'], 'Work')

    def test_folder_filter_and_pin_shortcut(self):
        work = self.page.store.add_folder('Work')
        note = self.page.store.add_note(work, 'Pinned plan')
        self.page.store.update_note(note['id'], pinned=True)
        self.page.refresh_filters()
        index = next(i for i in range(self.page.folders.count())
                     if self.page.folders.item(i).data(Qt.UserRole) == '__pinned__')
        self.page.folders.setCurrentRow(index)
        self.app.processEvents()
        self.assertEqual(self.page.notes.count(), 1)
        self.assertEqual(self.page.notes.item(0).data(Qt.UserRole), note['id'])


if __name__ == '__main__':
    unittest.main()
