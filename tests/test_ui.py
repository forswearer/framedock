import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtWidgets import QApplication,QDialog
from PySide6.QtCore import QEventLoop,QTimer,QByteArray,QSize,Qt
from PySide6.QtGui import QImage,QColor,QPainter
from framedock.core import Config,Library
from framedock.ui import Window
from framedock.i18n import get_language,set_language,tr,trf

class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.config=Config(self.temp.name);self.config.save(capture_dir=str(Path(self.temp.name)/'captures'))
        self.lib=Library(self.config.root);self.window=Window(self.config,self.lib,services=False)
    def tearDown(self):
        set_language('en');self.window.timer.stop();self.window.close();self.window.deleteLater();self.app.processEvents();self.temp.cleanup()
    def finish_tasks(self):
        loop=QEventLoop();timer=QTimer();timer.timeout.connect(lambda:loop.quit() if not self.window.tasks else None);timer.start(10)
        QTimer.singleShot(1500,loop.quit);loop.exec();timer.stop();self.assertFalse(self.window.tasks)
    def wait_thumbnails(self):
        loop=QEventLoop();timer=QTimer();timer.timeout.connect(lambda:loop.quit() if not self.window.thumbnail_pending else None);timer.start(10)
        QTimer.singleShot(5000,loop.quit);loop.exec();timer.stop();self.app.processEvents()
    def cards(self):
        return [self.window.grid.item(i).data(Qt.UserRole) for i in range(self.window.grid.count()) if self.window.grid.item(i).data(Qt.UserRole)]
    def headers(self):
        return [self.window.grid.item(i) for i in range(self.window.grid.count()) if self.window.grid.item(i).data(Qt.UserRole+1)]
    def test_caption_draft_is_saved_to_its_original_selection(self):
        for name in ['one.png','two.png']:
            path=Path(self.temp.name)/name;path.write_bytes(b'image');self.lib.add(path)
        self.window.refresh(force=True);first=next(self.window.grid.item(i) for i in range(self.window.grid.count()) if self.window.grid.item(i).data(Qt.UserRole));first.setSelected(True);item_id=self.window.selected[0]
        self.window.title_edit.setText('Моя подпись');self.window.metadata_edited();first.setSelected(False)
        self.assertEqual(self.lib.get(item_id)['title'],'Моя подпись')
        self.assertFalse(self.window.inspector.isVisible())

    def test_dropped_image_is_imported_and_overlay_tracks_the_drag(self):
        from PySide6.QtCore import QMimeData,QPoint,QPointF,QUrl,Qt
        from PySide6.QtGui import QDragEnterEvent,QDropEvent
        image=QImage(40,30,QImage.Format_RGB32);image.fill(QColor('#335577'))
        source=Path(self.temp.name)/'incoming.png';self.assertTrue(image.save(str(source)))
        mime=QMimeData();mime.setUrls([QUrl.fromLocalFile(str(source))])
        self.window.show();self.app.processEvents()
        enter=QDragEnterEvent(QPoint(10,10),Qt.CopyAction,mime,Qt.LeftButton,Qt.NoModifier)
        self.window.dragEnterEvent(enter)
        self.assertTrue(enter.isAccepted());self.assertTrue(self.window.drop_overlay.isVisible())
        self.window.dropEvent(QDropEvent(QPointF(10,10),Qt.CopyAction,mime,Qt.LeftButton,Qt.NoModifier))
        self.assertTrue(self.window.drop_overlay.isHidden())
        self.finish_tasks();self.app.processEvents()
        rows=[row for row in self.lib.rows('all') if row['source']=='drop']
        self.assertEqual(len(rows),1)
        self.assertTrue(Path(rows[0]['path']).exists())
    def test_gallery_groups_by_day_and_toggles_sort_order(self):
        import time
        created={
            'first':time.mktime(time.strptime('2026-01-01 12:00','%Y-%m-%d %H:%M')),
            'second':time.mktime(time.strptime('2026-01-01 13:00','%Y-%m-%d %H:%M')),
            'third':time.mktime(time.strptime('2026-01-03 12:00','%Y-%m-%d %H:%M')),
        }
        ids={}
        for name,stamp in created.items():
            path=Path(self.temp.name)/f'{name}.png';path.write_bytes(b'image')
            ids[name]=self.lib.add(path,created=stamp)
        self.config.save(sort_order='newest');self.window.refresh(force=True)
        self.assertEqual(len(self.cards()),3);self.assertEqual(len(self.headers()),2)
        self.assertEqual(self.cards()[0]['id'],ids['third'])
        self.assertFalse(self.headers()[0].flags() & Qt.ItemIsSelectable)
        self.assertTrue(self.window.group_button.isChecked())
        self.assertEqual(self.window.group_button.text(),'By date')
        self.window.toggle_sort()
        self.assertEqual(self.window.config.get('sort_order'),'oldest')
        self.assertEqual(Config(self.config.root).get('sort_order'),'oldest')
        self.assertEqual(self.cards()[0]['id'],ids['first'])
        self.assertEqual(self.window.sort_button.text(),'Oldest first')
        self.window.toggle_group()
        self.assertFalse(self.window.config.get('group_by_day'))
        self.assertFalse(self.window.group_button.isChecked())
        self.assertEqual(self.headers(),[]);self.assertEqual(len(self.cards()),3)
        self.assertFalse(Config(self.config.root).get('group_by_day'))
        self.window.toggle_group()
        self.assertTrue(self.window.group_button.isChecked())
        self.assertEqual(len(self.headers()),2)
    def test_clipboard_image_is_imported_as_a_new_screenshot(self):
        image=QImage(48,32,QImage.Format_RGB32);image.fill(QColor('#335577'))
        self.app.clipboard().setImage(image)
        item_id=self.window.import_clipboard()
        row=self.lib.get(item_id)
        self.assertEqual(row['source'],'clipboard')
        self.assertTrue(Path(row['path']).exists())
        self.assertEqual(self.lib.counts().get('inbox'),1)
    def test_rail_keeps_only_gallery_notes_and_settings(self):
        self.assertEqual(set(self.window.nav_buttons),{'gallery','notes','settings'})
        self.assertFalse(hasattr(self.window,'lock_overlay'))
    def test_collection_and_library_views_are_exclusive(self):
        collection_id=self.lib.add_collection('Games')
        self.window.rebuild_collection_buttons()
        self.window.show_collection(collection_id)
        self.assertEqual(self.window.active_view,'collection:'+collection_id)
        self.assertEqual(self.window.current_filter,'all')
        self.assertEqual(self.window.active_collection,collection_id)
        self.assertTrue(self.window.view_buttons['collection:'+collection_id].isChecked())
        self.window.show_gallery('all')
        self.assertEqual(self.window.active_view,'all')
        self.assertEqual(self.window.active_collection,'')
        self.assertTrue(self.window.view_buttons['all'].isChecked())
        self.assertFalse(self.window.view_buttons['collection:'+collection_id].isChecked())
        self.window.show_gallery('recent')
        self.assertEqual(self.window.active_view,'recent')
        self.assertEqual(self.window.current_filter,'recent')
        self.assertTrue(self.window.view_buttons['recent'].isChecked())
    def test_tag_editor_filters_and_search_finds_tags(self):
        path=Path(self.temp.name)/'tagged.png';path.write_bytes(b'image');item_id=self.lib.add(path)
        self.lib.set_tags(item_id,['Work','Home']);self.window.refresh(force=True)
        self.window.select_id(item_id)
        self.assertEqual(self.window.tags_edit.text(),'Home, Work')
        self.assertTrue(self.window.tags_edit.isEnabled())
        self.window.tags_edit.setText('Work, Urgent')
        self.window.tags_edited(self.window.tags_edit.text())
        self.window.save_tags()
        self.assertEqual(self.lib.tags_for(item_id),['Urgent','Work'])
        self.assertEqual(self.cards()[0]['tags'],['Urgent','Work'])
        self.window.set_tag_filter('URGENT')
        self.assertEqual(len(self.cards()),1)
        self.assertEqual(self.window.active_tag,'urgent')
        self.assertEqual(self.window.tag_button.text(),'#Urgent')
        self.assertTrue(self.window.tag_button.isChecked())
        self.window.search.setText('urgent');self.window.apply_search();self.app.processEvents()
        self.assertEqual(len(self.cards()),1)
        self.window.search.clear();self.window.set_tag_filter('');self.app.processEvents()
        self.assertEqual(len(self.cards()),1)
        self.assertFalse(self.window.tag_button.isChecked())
        trashed=Path(self.temp.name)/'tagged-trash.png';trashed.write_bytes(b'image');trashed_id=self.lib.add(trashed)
        self.lib.set_tags(trashed_id,['old']);self.lib.trash([trashed_id])
        self.window.set_tag_filter('old')
        self.assertEqual(self.window.grid.count(),0)
        self.assertEqual(self.window.empty.title.text(),'No screenshots with this tag')
        self.assertEqual(self.window.empty.action.text(),'Clear tag filter')
        self.window.empty.action.click();self.assertEqual(self.window.active_tag,'')
        self.window.select_id(item_id)
        self.window.tags_edit.setText('x'*33)
        self.window.tags_edited(self.window.tags_edit.text())
        self.window.save_tags()
        self.assertIn('longer than 32',self.window.toast.text())
    def test_collection_tabs_filter_and_inspector_assigns_photos(self):
        ids=[]
        for name in ('collect-one.png','collect-two.png'):
            path=Path(self.temp.name)/name;path.write_bytes(b'image');ids.append(self.lib.add(path))
        collection=self.lib.add_collection('Elden Ring','#5fd0c0')
        self.lib.set_collection([ids[0]],collection)
        self.window.rebuild_collection_buttons();self.window.show_gallery('all');self.window.show_collection(collection)
        self.assertEqual([row['id'] for row in self.cards()],[ids[0]])
        self.window.show_collection('')
        self.assertEqual(len(self.cards()),2)
        self.window.select_id(ids[1])
        self.window.move_selected_to_collection(collection);self.app.processEvents()
        self.assertEqual(self.lib.get(ids[1])['collection_id'],collection)
    def test_editor_renders_annotations_and_saves_a_copy(self):
        from framedock.editor import EditorDialog
        path=Path(self.temp.name)/'editable.png'
        canvas=QImage(320,180,QImage.Format_RGB32);canvas.fill(QColor('#ffffff'));canvas.save(str(path),'PNG')
        dialog=EditorDialog(path,self.config,self.lib,self.window)
        dialog.canvas.annotations=[
            {'kind':'rect','x1':10,'y1':10,'x2':160,'y2':70,'color':'#ff6464'},
            {'kind':'arrow','x1':20,'y1':150,'x2':250,'y2':100,'color':'#e8b06a'},
            {'kind':'pixelate','x1':180,'y1':20,'x2':300,'y2':90,'color':'#5fd0c0'},
            {'kind':'text','x1':15,'y1':120,'x2':15,'y2':120,'text':'Edited','color':'#222222'},
        ]
        rendered=dialog.canvas.render_result()
        self.assertFalse(rendered.isNull());self.assertEqual(rendered.size(),canvas.size())
        dialog.save_copy()
        self.assertIsNotNone(dialog.saved_id)
        saved=self.lib.get(dialog.saved_id)
        self.assertTrue(Path(saved['path']).exists())
        self.assertTrue(saved['name'].startswith('edit-'))
        dialog.close()
    def test_editor_pixelation_and_redaction_change_pixels(self):
        from framedock.editor import EditorCanvas
        image=QImage(100,100,QImage.Format_RGB32);painter=QPainter(image)
        for y in range(100):
            for x in range(100):painter.setPen(QColor((x*7)%255,(y*11)%255,(x+y)*3%255));painter.drawPoint(x,y)
        painter.end()
        canvas=EditorCanvas(image);canvas.annotations=[{'kind':'pixelate','x1':10,'y1':10,'x2':90,'y2':90,'color':'#5fd0c0'}]
        output=canvas.render_result();same=sum(1 for y in range(20,80) for x in range(20,80) if output.pixelColor(x,y)==image.pixelColor(x,y));self.assertEqual(same,0)
        canvas.annotations=[{'kind':'redact','x1':10,'y1':10,'x2':90,'y2':90,'color':'#000000'}]
        output=canvas.render_result();black=sum(1 for y in range(20,80) for x in range(20,80) if output.pixelColor(x,y)==QColor('#000000'));self.assertEqual(black,3600)
    def test_archived_photo_shows_source_link_only_when_known(self):
        path=Path(self.temp.name)/'archived.png';path.write_bytes(b'image');item_id=self.lib.add(path)
        self.lib.update(item_id,status='archived')
        self.window.show_gallery('all');self.window.select_id(item_id);self.app.processEvents()
        self.assertTrue(self.window.source_link.isHidden())
        self.assertIn('Screenshot',self.window.item_info.text())
    def test_favorite_updates_the_selected_photo_and_filter(self):
        path=Path(self.temp.name)/'favorite.png';path.write_bytes(b'image');item_id=self.lib.add(path)
        self.window.show_gallery('all');self.window.select_id(item_id);self.app.processEvents()
        self.window.favorite_button.click();self.app.processEvents()
        self.assertEqual(self.lib.get(item_id)['favorite'],1)
        self.assertTrue(self.window.favorite_button.isChecked())
        self.window.show_gallery('favorites');self.assertEqual([row['id'] for row in self.cards()],[item_id])
    def test_notes_autosave_are_searchable_and_can_be_cleared(self):
        path=Path(self.temp.name)/'noted.png';path.write_bytes(b'image');item_id=self.lib.add(path)
        self.window.show_gallery('all');self.window.select_id(item_id);self.app.processEvents()
        self.window.description.setPlainText('A very important note');self.window.flush_metadata()
        self.assertEqual(self.lib.get(item_id)['description'],'A very important note')
        self.assertIn('Saved',self.window.notes_status.text())
        self.assertIn('21 / 4096',self.window.notes_count.text())
        self.window.search.setText('important');self.window.apply_search();self.app.processEvents();self.assertEqual([row['id'] for row in self.cards()],[item_id])
        self.window.search.clear();self.window.select_id(item_id);self.window.clear_notes();self.window.flush_metadata()
        self.assertEqual(self.lib.get(item_id)['description'],'')
    def test_long_note_draft_survives_selection_change(self):
        first=Path(self.temp.name)/'draft-one.png';second=Path(self.temp.name)/'draft-two.png'
        first.write_bytes(b'image');second.write_bytes(b'image');first_id=self.lib.add(first);second_id=self.lib.add(second)
        self.window.show_gallery('all');self.window.select_id(first_id);self.app.processEvents()
        text='x'*4097;self.window.description.setPlainText(text);self.window.flush_metadata()
        self.assertEqual(self.lib.get(first_id)['description'],'')
        self.assertIn('Draft not saved',self.window.notes_status.text())
        self.window.select_id(second_id);self.app.processEvents();self.window.select_id(first_id);self.app.processEvents()
        self.assertEqual(self.window.description.toPlainText(),text)
    def test_ocr_text_is_searchable_and_shown_in_inspector(self):
        path=Path(self.temp.name)/'ocr.png';path.write_bytes(b'image');item_id=self.lib.add(path)
        self.lib.ocr_save(item_id,'Invoice total 42\nMeeting notes in Aurora','eng+rus',path.stat().st_mtime)
        self.window.refresh(force=True)
        self.window.search.setText('invoice');self.window.apply_search();self.app.processEvents()
        self.assertEqual([row['id'] for row in self.cards()],[item_id])
        self.window.select_id(item_id)
        self.assertIn('Invoice total 42',self.window.ocr_label.text())
        self.assertFalse(self.window.ocr_label.isHidden())
        self.window.search.setText('invoice missing');self.window.apply_search();self.app.processEvents()
        self.assertEqual(self.cards(),[])
    def test_multiple_selection_uses_batch_tag_editor(self):
        ids=[]
        for name in ('batch-one.png','batch-two.png'):
            path=Path(self.temp.name)/name;path.write_bytes(b'image');ids.append(self.lib.add(path))
        self.lib.set_tags(ids[0],['Work']);self.lib.set_tags(ids[1],['Home','Work'])
        self.window.refresh(force=True);self.window.select_ids(ids);self.app.processEvents()
        self.assertEqual(self.window.inspector_stack.currentIndex(),2)
        self.assertIn('2',self.window.multi_title.text())
        self.window.select_id(ids[0]);self.app.processEvents()
        self.assertEqual(self.window.inspector_stack.currentIndex(),1)
        self.assertEqual(self.window.tags_edit.text(),'Work')
        self.window.toggle_select_mode(True);self.window.select_all_photos();self.app.processEvents()
        self.assertTrue(self.window.select_mode);self.assertEqual(self.window.inspector_stack.currentIndex(),2)
    def test_empty_trash_requires_confirmation_before_deleting_files(self):
        path=Path(self.temp.name)/'trash-me.png';path.write_bytes(b'image');item_id=self.lib.add(path);self.lib.trash([item_id])
        self.window.show_gallery('trash');self.app.processEvents()
        class FakeMessageBox:
            Warning=1;DestructiveRole=2;RejectRole=3
            def __init__(self,parent=None):self.clicked=None;self.delete=None
            def setIcon(self,*args):pass
            def setWindowTitle(self,*args):pass
            def setText(self,text):self.text=text
            def setInformativeText(self,text):self.info=text
            def addButton(self,text,role):
                button=object();self.delete=button if role==self.DestructiveRole else self.delete
                if role==self.RejectRole:self.cancel=button
                return button
            def setDefaultButton(self,button):pass
            def exec(self):self.clicked=self.delete if FakeMessageBox.confirm else self.cancel
            def clickedButton(self):return self.clicked
        FakeMessageBox.confirm=False
        with patch('framedock.ui.QMessageBox',FakeMessageBox):self.window.empty_trash()
        self.assertTrue(path.exists());self.assertEqual(self.lib.get(item_id)['status'],'trash')
        FakeMessageBox.confirm=True
        with patch('framedock.ui.QMessageBox',FakeMessageBox):self.window.empty_trash()
        self.assertFalse(path.exists());self.assertIsNone(self.lib.get(item_id));self.assertEqual(self.lib.rows('trash'),[])
    def test_keep_newest_moves_duplicates_to_trash_and_merges_metadata(self):
        old=Path(self.temp.name)/'dup-old.png';new=Path(self.temp.name)/'dup-new.png'
        old.write_bytes(b'same-bytes');new.write_bytes(b'same-bytes')
        old_id=self.lib.add(old,created=1000);new_id=self.lib.add(new,created=2000)
        self.lib.set_tags(old_id,['old']);self.lib.set_tags(new_id,['new'])
        self.lib.update(old_id,description='old note');self.lib.update(new_id,description='new note')
        self.window.refresh(force=True)
        groups=self.lib.duplicate_groups();self.assertEqual(len(groups),1)
        class FakeItem:
            def data(self,role):return groups[0]
        class FakeMessageBox:
            Warning=1;AcceptRole=2;RejectRole=3;confirm=True
            def __init__(self,parent=None):self.clicked=None;self.delete=None
            def setIcon(self,*args):pass
            def setWindowTitle(self,*args):pass
            def setText(self,*args):pass
            def setInformativeText(self,*args):pass
            def addButton(self,text,role):
                button=object()
                if role==self.AcceptRole:self.delete=button
                if role==self.RejectRole:self.cancel=button
                return button
            def setDefaultButton(self,button):pass
            def exec(self):self.clicked=self.delete if FakeMessageBox.confirm else self.cancel
            def clickedButton(self):return self.clicked
        with patch('framedock.ui.QMessageBox',FakeMessageBox):self.window.remove_duplicate_extras(None,FakeItem())
        self.assertTrue(old.exists());self.assertTrue(new.exists())
        self.assertEqual(self.lib.get(old_id)['status'],'trash')
        kept=self.lib.get(new_id);self.assertEqual(set(kept['tags']),{'old','new'});self.assertIn('old note',kept['description'])
    def test_thumbnail_cache_can_be_cleared_from_storage(self):
        cache=Path(self.config.root)/'cache'/'thumbnails';cache.mkdir(parents=True);thumb=cache/'thumb.png';thumb.write_bytes(b'cache')
        class FakeMessageBox:
            Question=1;AcceptRole=2;RejectRole=3;confirm=True
            def __init__(self,parent=None):self.clicked=None;self.clear=None
            def setIcon(self,*args):pass
            def setWindowTitle(self,*args):pass
            def setText(self,*args):pass
            def setInformativeText(self,*args):pass
            def addButton(self,text,role):
                button=object()
                if role==self.AcceptRole:self.clear=button
                if role==self.RejectRole:self.cancel=button
                return button
            def setDefaultButton(self,button):pass
            def exec(self):self.clicked=self.clear if FakeMessageBox.confirm else self.cancel
            def clickedButton(self):return self.clicked
        with patch('framedock.ui.QMessageBox',FakeMessageBox):self.window.clear_thumbnail_cache()
        self.assertFalse(thumb.exists());self.assertIn('Cache cleared',self.window.toast.text())
    def test_search_empty_state_offers_clear_action(self):
        self.window.search.setText('zzz');self.window.apply_search()
        self.assertEqual(self.window.empty.title.text(),'No matches')
        self.assertIn('zzz',self.window.empty.hint.text())
        self.assertFalse(self.window.empty.hint.text().startswith('Ничего'))
        self.assertFalse(self.window.empty.action.isHidden())
        self.assertEqual(self.window.empty.action.text(),'Clear search')
        self.window.empty.action.click()
        self.assertEqual(self.window.search.text(),'')
        self.assertEqual(self.window.empty.title.text(),tr('Библиотека пуста'))
        self.assertEqual(self.window.empty.action.text(),'Take a screenshot')
    def test_filter_empty_state_uses_contextual_text(self):
        self.window.show_gallery('trash')
        self.assertEqual(self.window.empty.title.text(),'Trash is empty')
        self.assertTrue(self.window.empty.action.isHidden())
        self.window.show_gallery('favorites')
        self.assertEqual(self.window.empty.title.text(),tr('В избранном пусто'))
    def test_unshown_window_keeps_previously_saved_geometry(self):
        self.config.save(window_geometry='AQBC');self.window.services=True
        with patch.object(type(self.window),'saveGeometry',return_value=QByteArray()):self.window.save_geometry()
        self.assertEqual(Config(self.config.root).get('window_geometry'),'AQBC')
    def test_thumbnail_is_generated_once_at_card_size(self):
        image=QImage(1600,1000,QImage.Format_RGB32);image.fill(QColor('#335577'))
        path=Path(self.temp.name)/'big.png';image.save(str(path))
        self.lib.add(path);self.window.refresh(force=True)
        self.assertTrue(self.window.thumbnail(str(path)).isNull())
        self.wait_thumbnails()
        pix=self.window.thumbnail(str(path))
        self.assertFalse(pix.isNull())
        self.assertLessEqual(pix.width(),self.window.thumbnail_size.width())
        self.assertLessEqual(pix.height(),self.window.thumbnail_size.height())
        files=list((self.config.root/'cache'/'thumbnails').glob('*.jpg'))
        self.assertEqual(len(files),1)
        again=self.window.thumbnail(str(path))
        self.assertEqual(again.cacheKey(),pix.cacheKey())
        first=self.window.card_pixmap(pix,QSize(229,143))
        second=self.window.card_pixmap(pix,QSize(229,143))
        self.assertIs(first,second)
        self.assertLessEqual(first.width(),229)
        self.assertLessEqual(first.height(),143)
    def test_cover_size_fills_card_unless_crop_is_too_large(self):
        from framedock.ui import cover_size
        box=QSize(320,200)
        self.assertEqual(cover_size(QSize(1920,1080),box),QSize(355,200))
        self.assertEqual(cover_size(QSize(1080,2400),box),QSize(90,200))
        self.assertEqual(cover_size(QSize(0,0),box),QSize(0,0))
    def test_card_pixmap_is_cropped_to_the_card(self):
        from PySide6.QtGui import QPixmap
        image=QImage(1920,1080,QImage.Format_RGB32);image.fill(QColor('#446688'))
        pix=QPixmap.fromImage(image);card=self.window.card_pixmap(pix,QSize(229,143))
        self.assertEqual((card.width(),card.height()),(229,143))
    def test_inspector_only_takes_space_with_a_selection(self):
        path=Path(self.temp.name)/'lonely.png';path.write_bytes(b'image');item_id=self.lib.add(path)
        self.window.show_gallery('all');self.app.processEvents()
        self.assertTrue(self.window.inspector.isHidden())
        self.window.select_id(item_id);self.app.processEvents()
        self.assertFalse(self.window.inspector.isHidden())
        self.window.grid.clearSelection();self.app.processEvents()
        self.assertTrue(self.window.inspector.isHidden())
        self.window.toggle_select_mode(True);self.app.processEvents()
        self.assertFalse(self.window.inspector.isHidden())
    def test_sidebar_counts_are_kept_out_of_the_label(self):
        path=Path(self.temp.name)/'counted.png';path.write_bytes(b'image');self.lib.add(path)
        self.window.show_gallery('all');self.app.processEvents()
        button=self.window.view_buttons['all']
        self.assertEqual(button.text(),tr('Все фото'))
        self.assertEqual(button.count,1)
    def test_search_waits_for_a_typing_pause(self):
        for name in ('alpha.png','beta.png'):
            path=Path(self.temp.name)/name;path.write_bytes(b'image');self.lib.add(path)
        self.window.show_gallery('all');self.app.processEvents()
        self.window.search.setText('alpha')
        self.assertEqual(len(self.cards()),2)
        self.assertTrue(self.window.search_timer.isActive())
        self.window.apply_search()
        self.assertEqual([row['name'] for row in self.cards()],['alpha.png'])
        self.window.search.setText('')
        self.assertEqual(len(self.cards()),2)
    def test_trash_offers_undo(self):
        path=Path(self.temp.name)/'oops.png';path.write_bytes(b'image');item_id=self.lib.add(path)
        self.window.show_gallery('all');self.window.select_id(item_id);self.app.processEvents()
        self.window.trash_selected()
        self.assertEqual(self.lib.get(item_id)['status'],'trash')
        self.assertFalse(self.window.toast_action.isHidden())
        self.window.toast_action.click();self.app.processEvents()
        self.assertNotEqual(self.lib.get(item_id)['status'],'trash')
        self.assertEqual(self.window.selected,[item_id])
    def make_images(self,specs):
        paths=[];ids=[]
        for name,size,color in specs:
            image=QImage(*size,QImage.Format_RGB32);image.fill(QColor(color))
            path=Path(self.temp.name)/name;self.assertTrue(image.save(str(path)));paths.append(str(path));ids.append(self.lib.add(path))
        return paths,ids
    def test_viewer_shortcuts_trash_and_favorite(self):
        from framedock.viewer import ImageViewer
        paths,ids=self.make_images([('view-0.png',(40,30),'#335577'),('view-1.png',(40,30),'#553377')])
        viewer=ImageViewer(self.window,paths,0,ids=ids,can_trash=True)
        viewer.toggle_favorite();self.assertEqual(self.lib.get(ids[0])['favorite'],1)
        viewer.update_caption();self.assertIn('★',viewer.caption.text())
        viewer.trash_current()
        self.assertEqual(self.lib.get(ids[0])['status'],'trash');self.assertEqual(viewer.ids,[ids[1]]);self.assertEqual(viewer.trashed,[ids[0]])
        viewer.deleteLater();self.app.processEvents()
    def test_viewer_opens_in_window_and_closes_back(self):
        paths,ids=self.make_images([('open-0.png',(400,200),'#335577'),('open-1.png',(200,400),'#773355')])
        self.window.resize(1200,800);self.window.show();self.window.show_gallery('all');self.app.processEvents()
        self.window.select_id(ids[0]);viewer=self.window.open_image()
        self.assertIsNotNone(viewer);self.assertIs(viewer.parentWidget(),self.window.root)
        self.assertEqual(viewer.geometry(),self.window.root.rect())
        from PySide6.QtTest import QTest
        QTest.qWait(320);self.assertAlmostEqual(viewer.progress,1.0)
        self.assertIsNone(self.window.open_image())  # only one viewer at a time
        QTest.keyClick(viewer,Qt.Key_Right);viewer.wait_loaded()
        current=viewer.ids[viewer.index]
        QTest.keyClick(viewer,Qt.Key_Escape);QTest.qWait(300)
        self.assertIsNone(self.window.viewer)
        self.assertEqual(self.window.selected,[current])
        self.window.hide()
    def test_viewer_zoom_follows_the_cursor_and_is_bounded(self):
        from framedock.viewer import ImageViewer,MAX_ZOOM
        from PySide6.QtCore import QPointF
        paths,ids=self.make_images([('big.png',(3000,2000),'#335577'),('tall.png',(200,400),'#773355')])
        viewer=ImageViewer(self.window,paths,0,ids=ids);viewer.resize(900,700);viewer.wait_loaded()
        self.assertTrue(viewer.full);self.assertTrue(viewer.fit)
        self.assertLess(viewer.fit_scale(),1.0)
        viewer.zoom_to(1.0,animate=False);self.assertFalse(viewer.fit);self.assertAlmostEqual(viewer.effective_scale(),1.0)
        viewer.cursor=QPointF(0,0);left=viewer.image_rect()
        self.assertAlmostEqual(left.x(),0.0);self.assertAlmostEqual(left.y(),0.0)
        viewer.cursor=QPointF(900,700);right=viewer.image_rect()
        self.assertAlmostEqual(right.right(),900.0);self.assertAlmostEqual(right.bottom(),700.0)
        viewer.zoom_to(99,animate=False);self.assertAlmostEqual(viewer.effective_scale(),MAX_ZOOM)
        viewer.zoom_to(.0001,animate=False);self.assertTrue(viewer.fit)
        viewer.toggle_zoom();viewer.zoom_anim.setCurrentTime(viewer.zoom_anim.duration());self.app.processEvents()
        self.assertFalse(viewer.fit);self.assertGreaterEqual(viewer.zoom,1.0)
        viewer.step(1);self.assertEqual(viewer.index,1);self.assertTrue(viewer.fit)
        viewer.step(1);self.assertEqual(viewer.index,0)
        viewer.deleteLater()
        missing=ImageViewer(self.window,[str(Path(self.temp.name)/'missing.png')],0);missing.wait_loaded()
        self.assertTrue(missing.pixmap.isNull());missing.deleteLater();self.app.processEvents()
    def test_viewer_zooms_only_while_the_button_is_held(self):
        from framedock.viewer import ImageViewer
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        paths,ids=self.make_images([('hold.png',(3000,2000),'#335577')])
        viewer=ImageViewer(self.window,paths,0,ids=ids);viewer.resize(900,700);viewer.show();viewer.wait_loaded();self.addCleanup(viewer.close)
        viewer.open_anim.setCurrentTime(1000);viewer.progress=1.0
        center=viewer.image_rect().center().toPoint()
        QTest.mousePress(viewer,Qt.LeftButton,Qt.NoModifier,center)
        viewer.zoom_anim.setCurrentTime(viewer.zoom_anim.duration());self.app.processEvents()
        self.assertFalse(viewer.fit);self.assertTrue(viewer.holding)
        # While held, the top-left corner of the window shows the top-left of the picture.
        # (QTest treats QPoint(0,0) as "the centre", so use the first pixel.)
        QTest.mouseMove(viewer,QPoint(1,1));self.app.processEvents()
        held=viewer.image_rect()
        self.assertLess(abs(held.x()),held.width()*.01);self.assertLess(abs(held.y()),held.height()*.01)
        QTest.mouseRelease(viewer,Qt.LeftButton,Qt.NoModifier,QPoint(1,1))
        viewer.zoom_anim.setCurrentTime(viewer.zoom_anim.duration());self.app.processEvents()
        self.assertTrue(viewer.fit);self.assertFalse(viewer.holding)
        # Wheel zoom stays, and the picture does not follow a free mouse.
        viewer.cursor=viewer.image_rect().center();viewer.zoom_to(1.0,animate=False);before=viewer.image_rect()
        QTest.mouseMove(viewer,QPoint(880,690));self.app.processEvents()
        self.assertEqual(viewer.image_rect(),before)
        viewer.deleteLater();self.app.processEvents()
    def test_tween_reaches_its_end_value(self):
        from framedock.motion import Tween,frame_interval
        self.assertLessEqual(frame_interval(),17)
        tween=Tween(None,60);values=[];done=[]
        tween.valueChanged.connect(values.append);tween.finished.connect(lambda:done.append(1))
        tween.setStartValue(0);tween.setEndValue(10);tween.start()
        from PySide6.QtTest import QTest
        QTest.qWait(150)
        self.assertEqual(done,[1]);self.assertAlmostEqual(values[-1],10.0);self.assertEqual(tween.state(),Tween.Stopped)
    def test_grid_keeps_its_columns_when_the_panel_opens(self):
        paths,ids=self.make_images([(f'col-{i}.png',(64,40),'#446688') for i in range(6)])
        self.window.resize(1360,880);self.window.show();self.window.show_gallery('all');self.app.processEvents()
        width=self.window.grid.viewport().width()-8
        before=max(1,width//self.window.card_size().width())
        self.window.select_id(ids[0])
        from PySide6.QtTest import QTest
        QTest.qWait(260)
        self.assertTrue(self.window.inspector.isVisible())
        width=self.window.grid.viewport().width()-8
        self.assertEqual(width//self.window.card_size().width(),before)
        self.window.zoom_cards(1);self.assertEqual(self.config.get('tile_size'),285)
        self.window.hide()
    def test_cards_drag_out_as_file_urls(self):
        path=Path(self.temp.name)/'share.png';path.write_bytes(b'image');item_id=self.lib.add(path)
        self.window.show_gallery('all');self.window.select_id(item_id);self.app.processEvents()
        mime=self.window.grid.mimeData(self.window.grid.selectedItems())
        self.assertEqual([url.toLocalFile() for url in mime.urls()],[str(path.resolve())])
    def test_capture_folder_watch_includes_day_folders(self):
        from PySide6.QtCore import QFileSystemWatcher
        root=Path(self.config.captures);(root/'2026-12-28').mkdir(parents=True);(root/'Импорт').mkdir()
        self.window.folder_watcher=QFileSystemWatcher();self.window.watch_captures()
        watched=set(self.window.folder_watcher.directories())
        self.assertIn(str(root),watched);self.assertIn(str(root/'2026-12-28'),watched);self.assertNotIn(str(root/'Импорт'),watched)
    def test_backup_settings_reject_library_folders_and_warn_about_same_drive(self):
        # Choosing a schedule without a folder is refused and the choice reverts.
        self.window.backup_interval.setCurrentIndex(self.window.backup_interval.findData(7))
        self.assertEqual(self.config.get('backup_days'),0);self.assertEqual(self.window.backup_interval.currentData(),0)
        self.window.backup_folder.setText(str(self.config.root/'backups'));self.window.save_backup_settings()
        self.assertEqual(self.config.get('backup_dir',''),'');self.assertEqual(self.window.backup_folder.text(),'')
        outside=Path(self.temp.name).parent/('fd-backup-'+Path(self.temp.name).name);outside.mkdir()
        try:
            self.window.backup_folder.setText(str(outside));self.window.save_backup_settings()
            self.window.backup_interval.setCurrentIndex(self.window.backup_interval.findData(7))
            self.assertEqual(self.config.get('backup_dir'),str(outside.resolve()));self.assertEqual(self.config.get('backup_days'),7)
            self.assertIn('same drive',self.window.backup_status.text())
        finally:outside.rmdir()
        self.window.update_backup_status()
        self.assertIn('unavailable',self.window.backup_status.text())
    def test_thumbnail_cache_version_clears_stale_files(self):
        directory=self.config.root/'cache'/'thumbnails';directory.mkdir(parents=True,exist_ok=True)
        stale=directory/'stale.png';stale.write_bytes(b'old')
        self.lib.set_meta('thumbnail_cache_version','ancient')
        self.window.prepare_thumbnail_cache()
        self.assertFalse(stale.exists())
        self.assertEqual(self.lib.meta('thumbnail_cache_version'),self.window.thumbnail_version)
    def test_bulk_tags_leave_mixed_tags_alone(self):
        from framedock.ui import bulk_tags_for_row
        states=[('Home',Qt.PartiallyChecked),('Work',Qt.Checked),('Old',Qt.Unchecked)]
        self.assertEqual(bulk_tags_for_row(['Home','Keep'],states),['Home','Keep','Work'])
        self.assertEqual(bulk_tags_for_row(['Work'],states),['Work'])
    def test_capture_error_and_cancel_restore_the_window(self):
        self.window.resize(1200,800);self.window.show();self.app.processEvents()
        self.window._capture_restore=True;self.window._capture_hidden=True;self.window.hide();self.app.processEvents()
        self.assertFalse(self.window.isVisible())
        self.window.capture_failed('Захват не выполнен.')
        self.assertTrue(self.window.isVisible())
        self.window._capture_restore=True;self.window._capture_hidden=True;self.window.hide();self.app.processEvents()
        self.window.capture_cancelled()
        self.assertTrue(self.window.isVisible())
        self.window.hide()
    def test_viewer_double_click_keeps_actual_size(self):
        from framedock.viewer import ImageViewer
        from PySide6.QtTest import QTest
        paths,ids=self.make_images([('dbl.png',(3000,2000),'#335577')])
        viewer=ImageViewer(self.window,paths,0,ids=ids);viewer.resize(900,700);viewer.show();viewer.wait_loaded();self.addCleanup(viewer.close)
        viewer.open_anim.setCurrentTime(1000);viewer.progress=1.0
        self.assertTrue(viewer.fit)
        center=viewer.image_rect().center().toPoint()
        QTest.mouseDClick(viewer,Qt.LeftButton,Qt.NoModifier,center)
        viewer.zoom_anim.setCurrentTime(viewer.zoom_anim.duration());self.app.processEvents()
        self.assertFalse(viewer.fit)
        self.assertAlmostEqual(viewer.effective_scale(),1.0/viewer.dpr())
        viewer.deleteLater();self.app.processEvents()
    def test_crop_keeps_collection_and_tags(self):
        from framedock.ui import CropCanvas
        paths,ids=self.make_images([('crop-src.png',(80,60),'#335577')])
        collection=self.lib.add_collection('Work','#5fd0c0')
        self.lib.set_collection(ids,collection);self.lib.set_tags(ids[0],['keep'])
        self.window.show_gallery('all');self.window.select_id(ids[0]);self.app.processEvents()
        cropped=QImage(20,16,QImage.Format_RGB32);cropped.fill(QColor('#ffffff'))
        with patch('framedock.ui.QDialog.exec',return_value=QDialog.Accepted), patch.object(CropCanvas,'cropped',return_value=cropped):
            self.window.crop()
        rows=[row for row in self.lib.rows('all') if row['source']=='crop']
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['collection_id'],collection)
        self.assertEqual(rows[0]['tags'],['keep'])
        self.assertEqual(Path(rows[0]['path']).parent.name,time.strftime('%Y-%m-%d'))

class LanguageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.config=Config(self.temp.name);self.lib=Library(self.config.root)
    def tearDown(self):
        set_language('en')
        if getattr(self,'window',None):
            self.window.timer.stop();self.window.close();self.window.deleteLater();self.app.processEvents()
        self.temp.cleanup()
    def test_language_is_saved_and_applied_after_restart(self):
        self.config.save(language='ru');self.window=Window(self.config,self.lib,services=False)
        self.assertEqual(self.window.windowTitle(),'Снимки')
        self.assertEqual(self.window.edit_button.toolTip(),'Редактировать')
        self.assertEqual(self.window.language.currentData(),'ru')
        self.assertTrue(self.window.advanced_panel.isHidden())
        self.window.toggle_advanced();self.assertFalse(self.window.advanced_panel.isHidden())
        self.assertEqual(get_language(),'ru')
        self.window.language.setCurrentIndex(self.window.language.findData('en'))
        self.assertEqual(Config(self.config.root).get('language'),'en')
        self.assertEqual(get_language(),'ru')
        self.window.timer.stop();self.window.close();self.window.deleteLater();self.app.processEvents()
        self.window=Window(self.config,self.lib,services=False)
        self.assertEqual(self.window.windowTitle(),'Screenshots')
        self.assertEqual(self.window.edit_button.toolTip(),'Edit')
        self.assertEqual(get_language(),'en')
        self.assertEqual(tr('Редактировать'),'Edit')
        self.assertEqual(trf('Ничего не совпало с «{query}».',query='abc'),'Nothing matches “abc”.')
        self.assertEqual(trf('Выбрано: {count}',count=3),'Selected: 3')
        self.assertEqual(trf('{count} снимков',count=2),'2 screenshots')
    def test_ukrainian_language_is_saved_and_applied_after_restart(self):
        self.config.save(language='uk');self.window=Window(self.config,self.lib,services=False)
        self.assertEqual(self.window.windowTitle(),'Знімки')
        self.assertEqual(self.window.edit_button.toolTip(),'Редагувати')
        self.assertEqual(self.window.language.currentData(),'uk')
        self.assertEqual(get_language(),'uk')
        self.assertEqual(tr('Запись (F7)'),'Запис (F7)')
        self.assertEqual(trf('Выбрано: {count}',count=3),'Вибрано: 3')
        self.window.language.setCurrentIndex(self.window.language.findData('en'))
        self.assertEqual(Config(self.config.root).get('language'),'en')
