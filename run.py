#!/usr/bin/python3
import argparse
import os
import shutil
import stat
import sys
from pathlib import Path

# Keep the database, token, backups and generated images private to this user.
os.umask(0o077)

parser=argparse.ArgumentParser(description='FrameDock — screenshots and G435 controls for Fedora KDE')
parser.add_argument('--background',action='store_true',help='start minimized to the tray')
parser.add_argument('--capture',choices=['capture','region','review','quick'],help='take a capture and exit')
parser.add_argument('--install',action='store_true',help='install or update the current user installation')
parser.add_argument('--desktop-folder',action='store_true',help='create a Desktop folder with links to photos and backups')
parser.add_argument('--snapshot',metavar='ZIP',help='create a full verified library snapshot (database + photos)')
parser.add_argument('--restore',nargs=2,metavar=('ARCHIVE','DESTINATION'),help='verify and restore a full snapshot into a new empty directory')
parser.add_argument('--migrate',metavar='DISCORD_FOLDER',help='import an old local Discord folder')
parser.add_argument('--render',metavar='PNG',help='render the UI without starting network or device services')
parser.add_argument('--page',choices=['gallery','notes','headset','themes','settings'],default='gallery')
parser.add_argument('--refresh',action='store_true',help='refresh the running instance')
parser.add_argument('--ocr',action='store_true',help='index text in screenshots and exit')
parser.add_argument('--ocr-reindex',action='store_true',help='clear and rebuild the screenshot text index, then exit')
parser.add_argument('--discord-import',action='store_true',help='import all images from the configured Discord category and exit')
parser.add_argument('--restart',action='store_true',help='restart the running instance')
parser.add_argument('--quit',action='store_true',help='quit the running instance')
parser.add_argument('--diagnostics',action='store_true',help='print local diagnostics without starting the UI')
parser.add_argument('--version',action='store_true',help='print the version and exit')
parser.add_argument('--wait-for-exit',type=int,help=argparse.SUPPRESS)
args=parser.parse_args()

if args.version:
    from framedock import __version__
    print(f'FrameDock {__version__}')
    sys.exit(0)

if args.restore:
    from framedock.core import restore_snapshot
    def restore_progress(done, total, label):
        print(f'\r{label} ({done}/{total})', end='', flush=True)
    try:
        result = restore_snapshot(args.restore[0], args.restore[1], progress=restore_progress)
    except Exception as error:
        print('\nRestore failed:', error, file=sys.stderr)
        sys.exit(1)
    print()
    print(f"Restored: {result['restored']}  destination: {result['destination']}")
    sys.exit(0)

if args.wait_for_exit:
    import time
    started=time.monotonic()
    while Path('/proc',str(args.wait_for_exit)).exists() and time.monotonic()-started<35:
        time.sleep(.1)

from framedock import __version__
from framedock.core import Config,Library,backup_database
config=Config()
db_path=config.root/'library.sqlite3'
if db_path.exists():
    try:
        backup_database(config.root, f"pre-{__version__}")
    except Exception as error:
        if os.environ.get('FRAMEDOCK_ALLOW_UNSAFE_MIGRATION') == '1':
            print(f'Warning: pre-upgrade backup failed, starting anyway: {error}', file=sys.stderr)
        else:
            print(f'Refusing to start: pre-upgrade backup failed: {error}', file=sys.stderr)
            print('Set FRAMEDOCK_ALLOW_UNSAFE_MIGRATION=1 only if you accept the risk.', file=sys.stderr)
            sys.exit(1)
library=Library(config.root)
try:
    backup_path=library.backup_if_due()
except Exception:
    backup_path=None
from framedock.i18n import set_language, tr, trf, file_count
set_language(config.get('language'))

if args.ocr or args.ocr_reindex:
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtGui import QGuiApplication
    ocr_app = QGuiApplication([])
    if not library.ocr_available():
        print(tr('Tesseract не установлен. Установи tesseract и языковые пакеты.'))
        library.close(); sys.exit(1)
    if args.ocr_reindex:
        print(trf('Индекс текста очищен: {count}.', count=library.ocr_clear()))
    languages = config.get('ocr_languages')
    while True:
        result = library.ocr_index_batch(limit=8, languages=languages)
        stats = result['stats']
        print(f'\r{tr("Текст проиндексирован")}: {stats["indexed"]}/{stats["total"]}', end='', flush=True)
        if result['processed'] <= 0 or result['remaining'] <= 0:
            break
    print()
    final = library.ocr_stats()
    if final['errors']:
        print(trf('Ошибок распознавания: {count}.', count=final['errors']))
    library.close(); sys.exit(0)

if args.discord_import:
    from framedock.discord_api import Discord
    token = config.token()
    category = str(config.get('category_id') or '')
    if not token or not category.isdigit():
        print('Set the bot token and Discord category ID first.')
        library.close(); sys.exit(1)
    def show_progress(done, total, label):
        print(f'\r{label} ({done}/{total})', end='', flush=True)
    try:
        result = Discord(token).import_category(config, library, category, progress=show_progress)
    except Exception as error:
        print('\nImport failed:', error)
        library.close(); sys.exit(1)
    print()
    print(f"Imported: {result['imported']}  skipped: {result['skipped']}  channels: {result['channels']}  errors: {len(result['errors'])}  seconds: {result.get('seconds',0)}")
    for error in result['errors'][:10]:
        print(' -', error)
    library.close(); sys.exit(0)

if args.snapshot:
    def snapshot_progress(done, total, label):
        print(f'\r{label} ({done}/{total})', end='', flush=True)
    try:
        result = library.snapshot(args.snapshot, progress=snapshot_progress)
    except Exception as error:
        print('\nSnapshot failed:', error, file=sys.stderr)
        library.close(); sys.exit(1)
    print()
    print(f"Snapshot: {result['path']}  files: {result['present']}  missing: {len(result['missing'])}  bytes: {result['bytes']}")
    library.close(); sys.exit(0)

def print_diagnostics():
    from PySide6.QtCore import qVersion
    from framedock import __version__
    rows=[f'{tr("Диагностика FrameDock")} {__version__}','']
    rows.append(f'{tr("Версия")}: {__version__}')
    rows.append(f'{tr("Python")}: {sys.version.split()[0]}')
    rows.append(f'{tr("Qt")}: {qVersion()}')
    rows.append(f'{tr("Платформа")}: {os.uname().sysname} {os.uname().release}')
    rows.append(f'{tr("Сеанс")}: {os.environ.get("XDG_SESSION_TYPE","?")} / {os.environ.get("XDG_CURRENT_DESKTOP","?")}')
    rows.append(f'{tr("Каталог данных")}: {config.root}')
    settings_state=tr('настроена') if config.path.exists() else tr('не настроена')
    if config.recovered:
        settings_state+=f' ({tr("Повреждённые настройки сохранены")}: {config.corrupt_backup})'
    rows.append(f'{tr("Настройки")}: {settings_state}')
    rows.append(f'{tr("Язык")}: {config.get("language")}')
    try:
        counts=library.counts(); total=sum(counts.values())
        rows.append(f'{tr("База данных")}: {config.root / "library.sqlite3"}')
        rows.append(f'{tr("Изображений")}: {total}')
        rows.append(f'{tr("Целостность БД")}: {library.integrity()}')
    except Exception as error:
        rows.append(f'{tr("База данных")}: {error}')
    backups=library.backup_stats()
    rows.append(f'{tr("Резервные копии БД")}: '+file_count(backups['backup_files'])+f' · {backups["backup_bytes"]/1024/1024:.1f} MB')
    if library.ocr_available():
        languages=library.ocr_languages(config.get('ocr_languages'))
        rows.append(f'{tr("Распознавание текста")}: {tr("готово")}'+(f' ({languages})' if languages else ''))
        stats=library.ocr_stats()
        rows.append(f'{tr("Текст проиндексирован")}: {stats["indexed"]}/{stats["total"]}'+(f' · {trf("Ошибок распознавания: {count}.",count=stats["errors"])}' if stats['errors'] else ''))
    else:
        rows.append(f'{tr("Распознавание текста")}: {tr("tesseract не найден")}')
    capture=config.captures
    rows.append(f'{tr("Папка снимков")}: {capture}')
    rows.append(f'{tr("Запись в папку")}: {tr("да") if os.access(capture,os.W_OK) else tr("нет")}')
    token_path=config.root/'discord-token'
    token_state=tr('настроен') if config.token() else tr('отсутствует')
    if config.token():
        try:token_state+=f' ({oct(stat.S_IMODE(token_path.stat().st_mode))[2:]})'
        except OSError:pass
    rows.append(f'{tr("Токен Discord")}: {token_state}')
    cache=config.root/'cache'/'thumbnails'
    try:cache_size=sum(path.stat().st_size for path in cache.rglob('*') if path.is_file())/1024/1024
    except OSError:cache_size=0
    rows.append(f'{tr("Кэш миниатюр")}: {cache_size:.1f} MB')
    rows.append(f'{tr("Каналов в кэше")}: {len(config.get("channels",[]))}')
    rows.append(f'{tr("Категория")}: {tr("настроена") if config.get("category_id") else tr("не настроена")}')
    rows.append(f'{tr("Хаб")}: {tr("включено") if config.get("hub_enabled") else tr("выключено")}')
    rows.append(f'{tr("Быстрая отправка")}: {tr("включено") if config.get("quick_enabled") else tr("выключено")}')
    rows.append(f'{tr("Захват")}: {config.get("capture_scope")}')
    rows.append(f'{tr("Горячие клавиши")}: '+', '.join(f'{key}={value}' for key,value in config.get("shortcuts",{}).items()))
    import importlib.util
    evdev='OK' if importlib.util.find_spec('evdev') else 'missing'
    rows.append(f'{tr("Наушники")}: {tr("включено") if config.get("headset_enabled") else tr("выключено")} (evdev: {evdev})')
    tools=', '.join(f'{name}={shutil.which(name) or "missing"}' for name in ('spectacle','pkexec','wpctl','pactl'))
    rows.append(f'{tr("Инструменты")}: {tools}')
    rule=Path('/etc/udev/rules.d/70-framedock-g435.rules')
    rows.append(f'{tr("Правило G435")}: {tr("установлено") if rule.exists() else tr("не установлено")}')
    print('\n'.join(rows))

if args.diagnostics:
    print_diagnostics()
    library.close()
    sys.exit(0)

if args.install:
    from framedock.install import install
    print('Installed:',install())
if args.desktop_folder:
    from framedock.install import desktop_folder
    print('Desktop folder:',desktop_folder(config))
if args.migrate:
    from framedock.install import migrate
    print('Imported images:',migrate(config,library,args.migrate))
if args.install or args.migrate or args.desktop_folder:sys.exit(0)
if args.render:os.environ['QT_QPA_PLATFORM']='offscreen'
from PySide6.QtWidgets import QApplication,QSystemTrayIcon
from PySide6.QtCore import QTimer,QLockFile
from PySide6.QtNetwork import QLocalServer,QLocalSocket
from framedock.ui import Window
app=QApplication(sys.argv); app.setApplicationName('FrameDock'); app.setApplicationDisplayName('FrameDock'); app.setOrganizationName('FrameDock'); app.setDesktopFileName('io.framedock.App'); app.setQuitOnLastWindowClosed(False)
server=None
if not args.render:
    socket_name='framedock-'+str(os.getuid())
    sock=QLocalSocket(); sock.connectToServer(socket_name)
    if sock.waitForConnected(500):
        sock.write(('refresh' if args.refresh else 'restart' if args.restart else 'quit' if args.quit else args.capture or 'show').encode()); sock.waitForBytesWritten(1000); sys.exit(0)
    if args.quit:sys.exit(0)
    lock=QLockFile(str(config.root/'instance.lock'))
    if not lock.tryLock(0):
        print('FrameDock is already starting.',file=sys.stderr); sys.exit(1)
    QLocalServer.removeServer(socket_name); server=QLocalServer(); server.setSocketOptions(QLocalServer.UserAccessOption)
    if not server.listen(socket_name):raise RuntimeError('Could not open local IPC socket')
window=Window(config,library,services=not bool(args.render))
if server:
    sockets=[]
    def accept():
        client=server.nextPendingConnection(); sockets.append(client)
        def command():
            mode=bytes(client.readAll()).decode()
            if mode=='show':window.bring_forward()
            elif mode=='refresh':window.refresh_all()
            elif mode=='restart':window.restart()
            elif mode=='quit':window.quit()
            elif mode in ('capture','region','review','quick'):window.take(mode)
            client.disconnectFromServer()
        client.readyRead.connect(command)
        client.disconnected.connect(lambda:(sockets.remove(client),client.deleteLater()))
        if client.bytesAvailable():command()
    server.newConnection.connect(accept)
import signal
signal.signal(signal.SIGTERM,lambda *_:window.quit())
signal.signal(signal.SIGINT,lambda *_:window.quit())
# A Python callback needs occasional interpreter activity during Qt's native loop.
signal_timer=QTimer();signal_timer.timeout.connect(lambda:None);signal_timer.start(1000)
# Without a tray a background start would be invisible and impossible to close.
if not args.background or args.render or not QSystemTrayIcon.isSystemTrayAvailable():window.show()
if args.capture:QTimer.singleShot(500,lambda:window.take(args.capture))
if args.render:
    if args.page!='gallery':window.show_page(args.page)
    def render():window.grab().save(args.render); app.quit()
    QTimer.singleShot(500,render)
sys.exit(app.exec())
