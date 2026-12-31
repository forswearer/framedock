import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from framedock.core import Config,Library,Gesture,load_image,backup_database,restore_snapshot
from framedock.notes import NotesStore
from framedock.i18n import file_count,set_language

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.config=Config(self.root); self.config.save(capture_dir=str(self.root/'shots'))
        self.db=Library(self.root)
    def tearDown(self):self.tmp.cleanup()
    def add(self,name='test.png'):
        path=self.root/name; path.write_bytes(b'image'); return self.db.add(path)
    def test_recording_is_stored_and_skipped_by_ocr(self):
        path=self.root/'clip.webm'; path.write_bytes(b'video-bytes')
        item=self.db.add(path,'recording')
        self.assertEqual(self.db.get(item)['source'],'recording')
        self.assertEqual(self.db.ocr_pending(),[])
        photo=self.add('shot.png')
        self.assertEqual([row['id'] for row in self.db.rows('videos')],[item])
        self.assertEqual(self.db.video_count(),1)
        self.assertEqual({row['id'] for row in self.db.rows('all')},{item,photo})
        folder=self.root/'shots'; folder.mkdir()
        old=folder/'Recording_old.mp4'; old.write_bytes(b'video-bytes')
        import os,time
        os.utime(old,(time.time()-10,time.time()-10))
        self.assertEqual(self.db.scan_folder(folder),1)
    def test_new_capture_is_in_library(self):
        item=self.add(); self.assertEqual(self.db.get(item)['status'],'inbox')
        self.assertEqual([r['id'] for r in self.db.rows('all')],[item])
    def test_stuck_send_states_are_cleared_on_open(self):
        items=[self.add(f'{state}.png') for state in ('queued','sending','failed','uncertain')]
        for item,state in zip(items,('queued','sending','failed','uncertain')):
            self.db.update(item,status=state)
        sent=self.add('sent.png'); self.db.update(sent,status='sent')
        reopened=Library(self.root)
        self.assertTrue(all(reopened.get(item)['status']=='inbox' for item in items))
        self.assertEqual(reopened.get(sent)['status'],'sent')
        reopened.trash([sent]); reopened.restore([sent]); self.assertEqual(reopened.get(sent)['status'],'sent')
    def test_scheduled_backup_writes_to_chosen_folder_and_prunes_only_its_own(self):
        import os,time,zipfile
        self.add('keep.png')
        target=self.root/'external';target.mkdir()
        foreign=target/'my-other-backup.zip';foreign.write_bytes(b'mine')
        self.assertFalse(self.db.auto_backup_due(str(target),0))
        self.assertTrue(self.db.auto_backup_due(str(target),7))
        old=[]
        for day in (1,2,3):
            archive=target/f'FrameDock-full-2026-01-0{day}.zip';archive.write_bytes(b'old')
            os.utime(archive,(time.time()-day*86400,)*2);old.append(archive)
        result=self.db.auto_backup(target)
        made=Path(result['path'])
        self.assertTrue(made.exists());self.assertEqual(made.parent,target)
        with zipfile.ZipFile(made) as bundle:self.assertIn('manifest.json',bundle.namelist())
        remaining=sorted(path.name for path in target.glob('FrameDock-full-*.zip'))
        self.assertEqual(len(remaining),2);self.assertIn(made.name,remaining);self.assertIn(old[0].name,remaining)
        self.assertTrue(foreign.exists())
        self.assertFalse(self.db.auto_backup_due(str(target),7))
        self.assertTrue(self.db.auto_backup_due(str(target),7,now=time.time()+8*86400))
        with self.assertRaises(FileNotFoundError):self.db.auto_backup(self.root/'unplugged')
    def test_backup_settings_are_validated(self):
        self.config.save(backup_days=5,backup_dir=None)
        self.assertEqual(self.config.get('backup_days'),0);self.assertEqual(self.config.get('backup_dir'),'')
        self.config.save(backup_days=7,backup_dir='/mnt/usb')
        self.assertEqual(Config(self.root).get('backup_days'),7)
    def test_safe_trash_and_restore(self):
        item=self.add(); path=Path(self.db.get(item)['path']); self.db.trash([item]); self.assertTrue(path.exists())
        self.assertEqual(self.db.rows('inbox'),[]); self.db.restore([item]); self.assertEqual(self.db.get(item)['status'],'inbox')
    def test_migration_is_repeatable_and_non_destructive(self):
        folder=self.root/'legacy'; folder.mkdir(); original=folder/'a.png'; original.write_bytes(b'original')
        self.assertEqual(self.db.import_folder(folder,self.root/'new','archived'),1)
        self.assertEqual(self.db.import_folder(folder,self.root/'new','archived'),0)
        self.assertEqual(original.read_bytes(),b'original'); self.assertEqual(len(self.db.rows('archived')),1)
    def test_dropped_images_are_copied_once_and_invalid_files_are_rejected(self):
        from PySide6.QtGui import QImage,QColor
        source=self.root/'drop';source.mkdir()
        image=QImage(32,20,QImage.Format_RGB32);image.fill(QColor('#335577'))
        first=source/'one.png';self.assertTrue(image.save(str(first)))
        bad=source/'note.txt';bad.write_text('not an image',encoding='utf-8')
        destination=self.root/'shots'
        result=self.db.import_files(destination,[first,bad])
        self.assertEqual(result,{'imported':1,'skipped':0,'failed':1})
        rows=self.db.rows('all');self.assertEqual(len(rows),1)
        target=Path(rows[0]['path']);self.assertTrue(target.exists())
        self.assertEqual(target.parent,destination.resolve());self.assertNotEqual(target,first)
        again=self.db.import_files(destination,[first])
        self.assertEqual(again,{'imported':0,'skipped':1,'failed':0})
        self.assertEqual(len(self.db.rows('all')),1)
    def test_rows_can_be_sorted_oldest_first(self):
        for name,stamp in [('old.png',1000),('new.png',2000)]:
            path=self.root/name;path.write_bytes(b'image');self.db.add(path,created=stamp)
        self.assertEqual([r['name'] for r in self.db.rows('all',order='oldest')],['old.png','new.png'])
        self.assertEqual([r['name'] for r in self.db.rows('all',order='newest')],['new.png','old.png'])
    def test_full_size_image_loading_applies_exif_orientation(self):
        from PySide6.QtGui import QImage,QColor,QPainter
        image=QImage(20,10,QImage.Format_RGB32);image.fill(QColor('#ff0000'))
        painter=QPainter(image);painter.fillRect(10,0,10,10,QColor('#0000ff'));painter.end()
        path=self.root/'oriented.jpg';self.assertTrue(image.save(str(path),'JPEG',95))
        # Minimal APP1 block: orientation 6 means "rotate 90 degrees clockwise".
        payload=(b'Exif\x00\x00'+b'II*\x00'+struct.pack('<I',8)+struct.pack('<H',1)
                 +struct.pack('<HHI',0x0112,3,1)+struct.pack('<H',6)+b'\x00\x00'+struct.pack('<I',0))
        segment=b'\xff\xe1'+struct.pack('>H',len(payload)+2)+payload
        raw=path.read_bytes();path.write_bytes(raw[:2]+segment+raw[2:])
        loaded=load_image(path)
        self.assertEqual((loaded.width(),loaded.height()),(10,20))
        top=loaded.pixelColor(0,2);bottom=loaded.pixelColor(0,17)
        self.assertGreater(top.red(),top.blue())
        self.assertGreater(bottom.blue(),bottom.red())
        self.assertTrue(load_image(self.root/'missing.jpg').isNull())
    def test_tags_are_case_insensitive_searchable_and_persisted(self):
        item=self.add(); revision=self.db.revision()
        self.db.set_tags(item,['Work','home','work'])
        self.assertEqual(self.db.tags_for(item),['home','Work'])
        self.assertGreater(self.db.revision(),revision)
        self.assertEqual([r['id'] for r in self.db.rows('inbox','work')],[item])
        self.assertEqual([r['id'] for r in self.db.rows('inbox',tag='WORK')],[item])
        self.assertEqual(self.db.rows('inbox',tag='missing'),[])
        self.assertEqual(self.db.tags(),[{'name':'home','key':'home','count':1},{'name':'Work','key':'work','count':1}])
        reopened=Library(self.root)
        self.assertEqual(reopened.rows('inbox')[0]['tags'],['home','Work'])
        self.assertEqual(reopened.remove_tag(item,'HOME'),['Work'])
        self.assertEqual(reopened.tags(),[{'name':'Work','key':'work','count':1}])
        with self.assertRaises(ValueError):reopened.set_tags(item,['x'*33])
        with self.assertRaises(ValueError):reopened.set_tags(item,[f'tag-{i}' for i in range(51)])
    def test_tags_can_be_set_for_many_images_and_renamed_or_deleted(self):
        first=self.add('first.png');second=self.add('second.png');third=self.add('third.png')
        self.db.set_tags(first,['Work','home']);self.db.set_tags(second,['work']);self.db.set_tags(third,['keep'])
        self.assertEqual(self.db.set_tags_many([first,second],['Work','Shared']),2)
        self.assertEqual(self.db.tags_for(first),['Shared','Work']);self.assertEqual(self.db.tags_for(second),['Shared','Work'])
        self.assertEqual(self.db.tags_for(third),['keep'])
        self.assertEqual(self.db.tags(),[{'name':'keep','key':'keep','count':1},{'name':'Shared','key':'shared','count':2},{'name':'Work','key':'work','count':2}])
        self.assertEqual(self.db.rename_tag('work','Project'),'Project')
        self.assertEqual(self.db.tags_for(first),['Project','Shared'])
        self.assertEqual(self.db.rename_tag('project','shared'),'Shared')
        self.assertEqual(self.db.tags_for(first),['Shared'])
        self.assertEqual(self.db.delete_tag('shared'),2)
        self.assertEqual(self.db.tags(),[{'name':'keep','key':'keep','count':1}])
        self.assertIsNone(self.db.rename_tag('missing','name'))
        with self.assertRaises(ValueError):self.db.rename_tag('keep','')
    def test_collections_filter_and_survive_rename_and_delete(self):
        first=self.add('first.png');second=self.add('second.png')
        souls=self.db.add_collection('Elden Ring','#5fd0c0')
        work=self.db.add_collection('Work','#e8b06a')
        self.assertEqual(self.db.set_collection([first],souls),1)
        self.assertEqual(self.db.set_collection([second],work),1)
        self.assertEqual([r['id'] for r in self.db.rows('all',collection=souls)],[first])
        self.assertEqual([r['id'] for r in self.db.rows('all',collection=work)],[second])
        self.assertEqual(self.db.rows('all',collection='__none__'),[])
        self.assertEqual(self.db.collections()[0]['count'],1)
        self.assertEqual(self.db.rename_collection(souls,'Souls'),'Souls')
        self.assertEqual(self.db.collections()[0]['name'],'Souls')
        self.assertEqual(self.db.delete_collection(work),1)
        self.assertEqual(self.db.collections()[0]['name'],'Souls')
        self.assertEqual(self.db.uncategorized_count(),1)
        self.assertEqual(self.db.get(second)['collection_id'],'')
        self.assertEqual(self.db.ensure_collection('Souls'),souls)
        self.assertEqual(len([c for c in self.db.collections() if c['key']=='souls']),1)
        local,moved=self.db.organize_unsorted('Local')
        self.assertEqual(moved,1)
        self.assertEqual(self.db.uncategorized_count(),0)
        self.assertEqual(self.db.get(second)['collection_id'],local)
        with self.assertRaises(ValueError):self.db.add_collection('souls')
        with self.assertRaises(ValueError):self.db.add_collection('   ')
        with self.assertRaises(ValueError):self.db.set_collection([first],'missing')
    def test_favorites_can_be_saved_and_filtered(self):
        item=self.add('favorite.png')
        self.db.update(item,favorite=1)
        self.assertEqual(self.db.rows('favorites')[0]['id'],item)
        self.assertEqual(self.db.favorite_count(),1)
        self.db.update(item,favorite=0)
        self.assertEqual(self.db.rows('favorites'),[])
        self.assertEqual(self.db.favorite_count(),0)
    def test_permanent_deletion_handles_files_outside_trash_and_failures(self):
        duplicate=self.add('duplicate.png');other=self.add('other.png');folder=self.root/'folder';folder.mkdir()
        directory_item=self.db.add(folder);self.db.set_tags(duplicate,['unique'])
        result=self.db.delete_permanently([duplicate,directory_item])
        self.assertEqual(result['deleted'],1);self.assertEqual(len(result['failed']),1)
        self.assertFalse((self.root/'duplicate.png').exists());self.assertIsNone(self.db.get(duplicate))
        self.assertEqual(self.db.get(directory_item)['status'],'inbox');self.assertEqual(self.db.tags(),[])
        self.assertTrue((self.root/'other.png').exists());self.assertIsNotNone(self.db.get(other))
    def test_cache_can_be_cleared_and_database_backups_are_pruned(self):
        import sqlite3
        cache=self.root/'cache'/'thumbnails';nested=cache/'nested';nested.mkdir(parents=True)
        (cache/'one.png').write_bytes(b'a'*11);(nested/'two.png').write_bytes(b'b'*7)
        result=self.db.clear_cache(cache)
        self.assertEqual(result['files'],2);self.assertEqual(result['freed'],18);self.assertEqual(result['failed'],[])
        self.assertFalse((cache/'one.png').exists());self.assertFalse((nested/'two.png').exists())
        folder=self.root/'backups';folder.mkdir()
        for name in ('library-20200101.sqlite3','library-20200102.sqlite3','library-20200103.sqlite3'):
            (folder/name).write_bytes(b'old')
        backup=self.db.backup_if_due(keep=2)
        self.assertTrue(backup.exists());self.assertEqual(len(list(folder.glob('library-*.sqlite3'))),2)
        self.assertEqual(self.db.backup_if_due(keep=2),backup)
        stats=self.db.storage_stats(cache)
        self.assertGreater(stats['db_bytes'],0);self.assertEqual(stats['backup_files'],2);self.assertGreater(stats['backup_bytes'],0)
        restored=sqlite3.connect(backup)
        self.assertEqual(restored.execute('SELECT COUNT(*) FROM images').fetchone()[0],len(self.db.rows('all')))
        restored.close()
    def test_pre_upgrade_backup_is_private_and_readable(self):
        import sqlite3
        self.add('before-upgrade.png')
        target=backup_database(self.root,'pre-test')
        self.assertTrue(target.exists());self.assertEqual(target.stat().st_mode & 0o777,0o600)
        restored=sqlite3.connect(target)
        self.assertEqual(restored.execute('SELECT COUNT(*) FROM images').fetchone()[0],len(self.db.rows('all')))
        restored.close()
    def test_recent_rows_exclude_old_and_trashed_images(self):
        import time
        now=time.time()
        fresh=self.root/'fresh.png';fresh.write_bytes(b'image');fresh_id=self.db.add(fresh,created=now-2*86400)
        old=self.root/'old.png';old.write_bytes(b'image');self.db.add(old,created=now-40*86400)
        trashed=self.root/'trashed.png';trashed.write_bytes(b'image');trashed_id=self.db.add(trashed,created=now-1*86400);self.db.trash([trashed_id])
        rows=self.db.rows('recent',since=now-7*86400)
        self.assertEqual([row['id'] for row in rows],[fresh_id])
    def test_full_snapshot_restores_files_and_metadata(self):
        import hashlib
        item=self.add('snapshot.png');self.db.set_tags(item,['keep']);self.db.update(item,description='note',favorite=1)
        NotesStore(self.root).add_note('Snapshot note')
        collection=self.db.add_collection('Games','#5fd0c0');self.db.set_collection([item],collection)
        archive=self.root/'full-backup.zip';result=self.db.snapshot(archive)
        self.assertEqual(result['present'],1);self.assertTrue(archive.exists())
        destination=self.root/'restored';report=restore_snapshot(archive,destination)
        self.assertEqual(report['restored'],1)
        restored=Library(destination);row=restored.get(item)
        self.assertIsNotNone(row);self.assertEqual(row['description'],'note');self.assertEqual(row['favorite'],1)
        self.assertEqual(row['tags'],['keep']);self.assertTrue(Path(row['path']).exists())
        self.assertEqual(hashlib.sha256(Path(row['path']).read_bytes()).hexdigest(),hashlib.sha256((self.root/'snapshot.png').read_bytes()).hexdigest())
        notes=json.loads((destination/'notes.json').read_text(encoding='utf-8'))
        self.assertEqual(notes['notes'][0]['title'],'Snapshot note')
        restored.close()
        self.assertFalse(any(path.name.startswith('framedock-restore-') for path in self.root.iterdir()))
    def test_restore_without_database_leaves_destination_reusable(self):
        import zipfile
        archive=self.root/'broken.zip'
        with zipfile.ZipFile(archive,'w') as bundle:
            bundle.writestr('manifest.json',json.dumps({'database':{'file':'library.sqlite3'},'files':[]}))
        destination=self.root/'restored-missing'
        with self.assertRaises(ValueError):
            restore_snapshot(archive,destination)
        self.assertFalse(destination.exists())
        archive_ok=self.root/'full-ok.zip';self.add('restore-ok.png');self.db.snapshot(archive_ok)
        report=restore_snapshot(archive_ok,destination)
        self.assertEqual(report['restored'],1)
    def test_add_rejects_a_second_path_with_the_same_origin(self):
        first=self.root/'origin-a.png';second=self.root/'origin-b.png'
        first.write_bytes(b'image-a');second.write_bytes(b'image-b')
        item=self.db.add(first,origin='drop:/same')
        with self.assertRaises(ValueError):
            self.db.add(second,origin='drop:/same')
        self.assertEqual(self.db.get(item)['path'],str(first.resolve()))
        self.assertIsNone(next((row for row in self.db.rows('all') if row['path']==str(second.resolve())),None))
    def test_snapshots_in_backups_folder_are_rotated_and_counted(self):
        import os,time
        self.add('rotate.png');folder=self.root/'backups';folder.mkdir(exist_ok=True)
        outside=self.root/'full-outside.zip';self.db.snapshot(outside)
        old=[]
        for index in range(3):
            path=folder/f'full-2020-01-0{index+1}.zip';path.write_bytes(b'old')
            stamp=time.time()-(10-index)*3600;os.utime(path,(stamp,stamp));old.append(path)
        result=self.db.snapshot(folder/'full-new.zip')
        remaining=sorted(path.name for path in folder.glob('full-*.zip'))
        self.assertEqual(remaining,['full-2020-01-03.zip','full-new.zip'])
        self.assertEqual(len(result['pruned']),2);self.assertTrue(outside.exists())
        stats=self.db.backup_stats()
        self.assertEqual(stats['snapshot_files'],2);self.assertGreater(stats['snapshot_bytes'],0)
    def test_duplicate_groups_use_exact_file_bytes(self):
        paths=[]
        for name,data in [('one.png',b'same'),('two.png',b'same'),('three.png',b'different')]:
            path=self.root/name;path.write_bytes(data);paths.append(self.db.add(path))
        groups=self.db.duplicate_groups()
        self.assertEqual(len(groups),1)
        self.assertEqual(groups[0]['hash'],__import__('hashlib').sha256(b'same').hexdigest())
        self.assertEqual(groups[0]['count'],2);self.assertEqual(groups[0]['wasted'],4)
        self.assertEqual({row['id'] for row in groups[0]['rows']},{paths[0],paths[1]})
        self.db.trash([paths[1]])
        self.assertEqual(self.db.duplicate_groups(),[])
        self.assertEqual(self.db.duplicate_groups(include_trash=True)[0]['count'],2)
    def test_storage_stats_and_empty_trash_are_safe(self):
        live=self.add('live.png');gone=self.add('gone.png');missing=self.add('missing.png')
        Path(self.db.get(gone)['path']).write_bytes(b'gone-data')
        Path(self.db.get(missing)['path']).unlink()
        cache=self.root/'cache'/'thumbnails';cache.mkdir(parents=True);(cache/'one.png').write_bytes(b'cache-data')
        self.db.trash([gone,missing])
        stats=self.db.storage_stats(cache)
        self.assertEqual(stats['capture_files'],1);self.assertEqual(stats['trash_files'],1)
        self.assertEqual(stats['capture_bytes'],5);self.assertEqual(stats['trash_bytes'],9)
        self.assertEqual(stats['cache_bytes'],10);self.assertEqual(stats['cache_files'],1);self.assertEqual(stats['missing'],1)
        result=self.db.empty_trash()
        self.assertEqual(result['deleted'],2);self.assertEqual(result['files'],1);self.assertEqual(result['freed'],9);self.assertEqual(result['failed'],[])
        self.assertTrue(Path(self.db.get(live)['path']).exists());self.assertFalse((self.root/'gone.png').exists())
        self.assertIsNone(self.db.get(gone));self.assertIsNone(self.db.get(missing))
        self.assertEqual(self.db.rows('trash'),[]);self.assertTrue((cache/'one.png').exists())
    def test_empty_trash_can_target_selected_rows_and_keeps_failed_files(self):
        first=self.add('first.png');second=self.add('second.png');folder=self.root/'folder';folder.mkdir()
        directory_item=self.db.add(folder);self.db.trash([first,second,directory_item])
        result=self.db.empty_trash([first,directory_item])
        self.assertEqual(result['deleted'],1);self.assertEqual(len(result['failed']),1)
        self.assertFalse((self.root/'first.png').exists());self.assertTrue((self.root/'second.png').exists())
        self.assertEqual(self.db.get(directory_item)['status'],'trash')
        self.assertEqual(self.db.get(second)['status'],'trash')
        self.assertEqual(self.db.empty_trash([second])['deleted'],1)
        remaining=self.db.rows('trash');self.assertEqual(len(remaining),1);self.assertEqual(remaining[0]['id'],directory_item)
    def test_search_is_unicode_case_insensitive(self):
        item=self.add(); self.db.update(item,title='Привет Мир',description='Ёлка и СНЕГ')
        self.assertEqual([r['id'] for r in self.db.rows('inbox','привет')],[item])
        self.assertEqual([r['id'] for r in self.db.rows('inbox','ПРИВЕТ')],[item])
        self.assertEqual([r['id'] for r in self.db.rows('inbox','ёлка')],[item])
        self.assertEqual([r['id'] for r in self.db.rows('inbox','снег')],[item])
        self.assertEqual(self.db.rows('inbox','%'),[])

class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def test_file_count_uses_language_plural_rules(self):
        set_language('en')
        self.assertEqual(file_count(0),'0 files');self.assertEqual(file_count(1),'1 file');self.assertEqual(file_count(2),'2 files')
        set_language('ru')
        self.assertEqual(file_count(1),'1 файл');self.assertEqual(file_count(3),'3 файла');self.assertEqual(file_count(11),'11 файлов')
        self.assertEqual(file_count(21),'21 файл');self.assertEqual(file_count(22),'22 файла')
        set_language('uk')
        self.assertEqual(file_count(1),'1 файл');self.assertEqual(file_count(3),'3 файли');self.assertEqual(file_count(11),'11 файлів')
        set_language('en')
    def test_corrupt_settings_are_backed_up_and_recovered(self):
        path=self.root/'settings.json';path.write_text('{not json',encoding='utf-8')
        config=Config(self.root)
        self.assertTrue(config.recovered)
        self.assertIsNotNone(config.corrupt_backup)
        self.assertTrue(config.corrupt_backup.exists())
        self.assertEqual(config.get('language'),'en')
        self.assertEqual(config.get('theme'),'studio')
        self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['language'],'en')
    def test_settings_types_are_coerced(self):
        (self.root/'settings.json').write_text(json.dumps({
            'tile_size':'large','sound':'yes','hub_enabled':'0','language':'xx',
            'capture_scope':'bad','tile_size':0,'channels':[{'id':'1','name':'a'}],'category_id':'1','quick_enabled':True,
            'shortcuts':{'capture':'F9'},'accent_override':'nope','double_interval':'999'}),encoding='utf-8')
        config=Config(self.root)
        self.assertEqual(config.get('tile_size'),160)
        self.assertTrue(config.get('sound'))
        for key in ('hub_enabled','channels','category_id','quick_enabled'):
            self.assertIsNone(config.get(key))
        self.assertEqual(config.get('language'),'en')
        self.assertEqual(config.get('capture_scope'),'fullscreen')
        self.assertEqual(config.get('shortcuts')['capture'],'F9')
        self.assertEqual(config.get('shortcuts')['region'],'F9')
        self.assertEqual(config.get('accent_override'),'')
        self.assertEqual(config.get('double_interval'),600)
    def test_recent_days_is_validated(self):
        config=Config(self.root);config.save(recent_days=7)
        self.assertEqual(Config(self.root).get('recent_days'),7)
        config.save(recent_days=999)
        self.assertEqual(Config(self.root).get('recent_days'),30)
    def test_old_shortcut_defaults_are_migrated(self):
        (self.root/'settings.json').write_text(json.dumps({'shortcuts':{
            'capture':'F10','region':'Shift+F10','review':'Ctrl+F10','quick':'Ctrl+Shift+F10'}}),encoding='utf-8')
        config=Config(self.root)
        shortcuts=config.get('shortcuts')
        self.assertEqual(shortcuts['capture'],'F10')
        self.assertEqual(shortcuts['capture_shift'],'Shift+F10')
        self.assertEqual(shortcuts['capture_ctrl'],'Ctrl+F10')
        self.assertEqual(shortcuts['region'],'F9')
        self.assertEqual(shortcuts['review'],'F8')
        self.assertNotIn('quick',shortcuts)
        self.assertEqual(shortcuts['clipboard'],'Meta+Shift+V')
    def test_unsafe_clipboard_shortcut_is_migrated(self):
        (self.root/'settings.json').write_text(json.dumps({'shortcuts':{
            'capture':'F10','capture_ctrl_shift_alt':'Ctrl+Shift+Alt+F10',
            'clipboard':'Ctrl+Alt+F10'}}),encoding='utf-8')
        shortcuts=Config(self.root).get('shortcuts')
        self.assertEqual(shortcuts['clipboard'],'Meta+Shift+V')
        self.assertNotIn('capture_ctrl_shift_alt',shortcuts)
    def test_language_round_trip(self):
        config=Config(self.root);config.save(language='ru')
        self.assertEqual(Config(self.root).get('language'),'ru')
        config.save(language='uk')
        self.assertEqual(Config(self.root).get('language'),'uk')
        config.save(language='xx');self.assertEqual(config.get('language'),'en')
    def test_missing_language_defaults_to_english_without_losing_values(self):
        (self.root/'settings.json').write_text(json.dumps({'theme':'abyss','tile_size':300}),encoding='utf-8')
        config=Config(self.root)
        self.assertEqual(config.get('language'),'en')
        self.assertEqual(config.get('theme'),'abyss')
        self.assertEqual(config.get('tile_size'),300)
    def test_window_geometry_round_trip(self):
        config=Config(self.root);config.save(window_geometry='AQBC')
        self.assertEqual(Config(self.root).get('window_geometry'),'AQBC')
    def test_record_shortcut_and_fps_defaults(self):
        config=Config(self.root)
        self.assertEqual(config.get('shortcuts')['record'],'F7')
        self.assertEqual(config.get('record_fps'),60)
        config.save(record_fps=30);self.assertEqual(Config(self.root).get('record_fps'),30)
        config.save(record_fps=45);self.assertEqual(config.get('record_fps'),60)
        self.assertEqual(config.get('record_engine'),'builtin')
        config.save(record_engine='obs');self.assertEqual(Config(self.root).get('record_engine'),'obs')
        config.save(record_engine='spectacle');self.assertEqual(config.get('record_engine'),'builtin')

class GestureTests(unittest.TestCase):
    def test_single_press_is_delayed(self):
        g=Gesture(); self.assertEqual(g.feed('up',1,0),[]); g.feed('up',0,.1)
        self.assertEqual(g.tick(.2),[]); self.assertEqual(g.tick(.36),[('volume','up')]); self.assertEqual(g.tick(.9),[])
    def test_double_press_does_not_change_volume(self):
        g=Gesture(); g.feed('up',1,0); g.feed('up',0,.08)
        self.assertEqual(g.feed('up',1,.2),[('double','up')]); self.assertEqual(g.tick(1),[])
    def test_hold_is_not_double_press(self):
        g=Gesture(); g.feed('down',1,0)
        self.assertEqual(g.feed('down',2,.3),[('volume','down'),('volume','down')]); self.assertEqual(g.tick(.9),[])
    def test_direction_change_flushes_first_press(self):
        g=Gesture(); g.feed('up',1,0); g.feed('up',0,.1)
        self.assertEqual(g.feed('down',1,.2),[('volume','up')]); self.assertEqual(g.tick(.6),[('volume','down')])
    def test_late_second_press_is_two_singles(self):
        g=Gesture(); g.feed('up',1,0); g.feed('up',0,.1)
        self.assertEqual(g.feed('up',1,.4),[('volume','up')]); self.assertEqual(g.tick(.8),[('volume','up')])

if __name__=='__main__':unittest.main()
