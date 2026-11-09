"""Explicit, reversible per-user installation and non-destructive migration."""
from pathlib import Path
import ast
import os
import shutil
import subprocess

APP_ID='io.framedock.App'
SOURCE_SUFFIXES={'.py','.sh','.md','.json','.png','.svg','.wav'}

def _launcher():
    """Prefer the system RPM launcher, then the per-user installation."""
    system=Path('/usr/bin/framedock')
    return system if system.exists() else Path.home()/'.local/bin/framedock'

def desktop(background=False):
    exe=_launcher()
    icon='io.framedock.App' if str(exe).startswith('/usr/') else Path.home()/'.local/share/framedock/app/assets/framedock.svg'
    return f'''[Desktop Entry]
Type=Application
Name=FrameDock
Name[ru]=Снимки
GenericName=Screenshot library
GenericName[ru]=Библиотека снимков
Comment=Screenshots and G435 controls
Comment[ru]=Скриншоты и управление G435
Exec="{exe}"{' --background' if background else ''}
Icon={icon}
Terminal=false
Categories=Graphics;
Keywords=screenshot;capture;discord;headset;
StartupNotify=false
StartupWMClass=FrameDock
'''

def _write(path,text,mode=0o644):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name('.'+path.name+'.tmp')
    temp.write_text(text,encoding='utf-8')
    temp.chmod(mode)
    os.replace(temp,path)

def _sync_tree(source,target):
    """Remove files that belonged to older versions, without touching user files."""
    source_files={path.relative_to(source) for path in source.rglob('*')
                  if path.is_file() and '__pycache__' not in path.parts}
    for path in list(target.rglob('__pycache__')):
        shutil.rmtree(path,ignore_errors=True)
    for path in sorted((p for p in target.rglob('*') if p.is_file()),key=lambda p:len(p.parts),reverse=True):
        relative=path.relative_to(target)
        if path.suffix.lower() in SOURCE_SUFFIXES and relative not in source_files:
            try:path.unlink()
            except OSError:pass
    for path in sorted((p for p in target.rglob('*') if p.is_dir()),key=lambda p:len(p.parts),reverse=True):
        if path==target:continue
        try:path.rmdir()
        except OSError:pass

def set_autostart(enabled):
    path=Path.home()/'.config/autostart'/f'{APP_ID}.desktop'
    if enabled:_write(path,desktop(True))
    else:path.unlink(missing_ok=True)

def _desktop_directory():
    try:
        result=subprocess.run(['xdg-user-dir','DESKTOP'],capture_output=True,text=True,timeout=5,check=False)
        value=result.stdout.strip()
        if value and Path(value).is_dir():return Path(value)
    except (OSError,subprocess.SubprocessError):
        pass
    return Path.home()/'Desktop'

def desktop_folder(config):
    """Create a friendly Desktop/FrameDock folder with links to photos/backups."""
    folder=_desktop_directory()/'FrameDock'
    folder.mkdir(parents=True,exist_ok=True)
    captures=config.captures
    backups=config.root/'backups'
    backups.mkdir(parents=True,exist_ok=True)
    for name,target in [('Photos',captures),('Backups',backups)]:
        link=folder/name
        if link.is_symlink():
            if link.resolve()==target.resolve():continue
            link.unlink()
        elif link.exists():
            continue
        link.symlink_to(target,target_is_directory=True)
    launcher=folder/'FrameDock.desktop'
    _write(launcher,desktop(),0o755)
    readme=folder/'README.txt'
    if not readme.exists():
        _write(readme,'FrameDock\n\nPhotos  -> screenshots folder\nBackups -> automatic database backups\n\nDouble-click FrameDock.desktop to open the app.\n',0o644)
    return folder

def install(autostart=True):
    source=Path(__file__).resolve().parent.parent
    target=Path.home()/'.local/share/framedock/app'
    target.mkdir(parents=True,exist_ok=True)
    if source!=target:
        shutil.copytree(source,target,dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc','.pytest_cache'))
        _sync_tree(source,target)
    binary=Path.home()/'.local/bin/framedock';binary.parent.mkdir(parents=True,exist_ok=True)
    import shlex
    _write(binary,'#!/bin/sh\nexec /usr/bin/python3 '+shlex.quote(str(target/'run.py'))+' "$@"\n',0o755)
    entry=Path.home()/'.local/share/applications'/f'{APP_ID}.desktop'
    _write(entry,desktop())
    set_autostart(autostart)
    return target

def migrate(config,library,legacy):
    legacy=Path(legacy)
    total=0
    for name,status in [('screenshots','inbox'),('hub_storage','inbox'),('archive','archived')]:
        total+=library.import_folder(legacy/name,config.captures/'Import'/name,status)
    # Parse literals; never execute old Windows scripts or display their secrets.
    if not config.token():
        for path in [legacy/'app/G435_AllInOne.py',legacy/'main.py']:
            if not path.exists():continue
            try:tree=ast.parse(path.read_text(encoding='utf-8'))
            except (OSError,UnicodeError,SyntaxError):continue
            for node in tree.body:
                if isinstance(node,ast.Assign):
                    for variable in node.targets:
                        if not isinstance(variable,ast.Name):continue
                        try:value=ast.literal_eval(node.value)
                        except (ValueError,TypeError):continue
                        if variable.id=='TOKEN' and isinstance(value,str) and len(value)>30:config.save_token(value)
                        mapping={'TARGET_CATEGORY_ID':'category_id','HUB_CHANNEL_ID':'hub_id'}
                        if variable.id in mapping:config.save(**{mapping[variable.id]:str(value)})
            if config.token():break
    config.save()
    return total
