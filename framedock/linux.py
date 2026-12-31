from __future__ import annotations
import os
import select
import subprocess
import time
from pathlib import Path
from PySide6.QtCore import QObject, QProcess, QTimer, Signal, QDateTime, SLOT
from PySide6.QtGui import QImageReader, QKeySequence
from PySide6.QtDBus import QDBusConnection, QDBusMessage
from .core import Gesture, APP_ID
from .i18n import tr

_SESSION_BUS = None


def _session_bus():
    """Keep one D-Bus connection: a new SessionBus() on every shot is wasted work."""
    global _SESSION_BUS
    import dbus
    if _SESSION_BUS is None:
        _SESSION_BUS = dbus.SessionBus()
    return _SESSION_BUS


def kwin_capture(scope='workspace', screen=None):
    """Capture through KWin ScreenShot2 and return a QImage.

    scope: workspace (all screens), screen (one output), window (active window).
    screen: optional output name from QScreen.name(), used with scope='screen'.
    Raises on any DBus or image-format problem so callers can fall back.
    """
    import dbus, os
    from PySide6.QtGui import QImage
    bus=_session_bus()
    obj=bus.get_object('org.kde.KWin','/org/kde/KWin/ScreenShot2')
    iface=dbus.Interface(obj,'org.kde.KWin.ScreenShot2')
    options={'include-cursor':dbus.Boolean(False),'native-resolution':dbus.Boolean(True)}
    read_fd,write_fd=os.pipe()
    try:
        try:
            if scope=='screen' and screen:
                results=iface.CaptureScreen(str(screen),options,dbus.types.UnixFd(write_fd),timeout=5)
            elif scope=='screen':
                results=iface.CaptureActiveScreen(options,dbus.types.UnixFd(write_fd),timeout=5)
            elif scope=='window':
                results=iface.CaptureActiveWindow(options,dbus.types.UnixFd(write_fd),timeout=5)
            else:
                results=iface.CaptureWorkspace(options,dbus.types.UnixFd(write_fd),timeout=5)
        finally:
            try: os.close(write_fd)
            except OSError: pass
        if str(results.get('type',''))!='raw': raise RuntimeError('not a raw image')
        width=int(results.get('width',0)); height=int(results.get('height',0))
        stride=int(results.get('stride',width*4)); code=int(results.get('format',0))
        formats={
            4:QImage.Format_RGB32, 5:QImage.Format_ARGB32,
            6:QImage.Format_ARGB32_Premultiplied, 13:QImage.Format_RGB888,
            16:QImage.Format_RGBX8888, 17:QImage.Format_RGBA8888,
            18:QImage.Format_RGBA8888_Premultiplied,
        }
        if not width or not height or code not in formats:
            raise RuntimeError('unsupported image format')
        chunks=[]; deadline=time.monotonic()+5
        while True:
            remaining=max(0,deadline-time.monotonic())
            ready,_,_=select.select([read_fd],[],[],remaining)
            if not ready: raise RuntimeError('image read timed out')
            chunk=os.read(read_fd,1<<20)
            if not chunk: break
            chunks.append(chunk)
        data=b''.join(chunks)
        if len(data)<stride*height: raise RuntimeError('short image data')
        return QImage(data,width,height,stride,formats[code]).copy()
    finally:
        try: os.close(read_fd)
        except OSError: pass


class Capture(QObject):
    finished=Signal(str, bool)
    error=Signal(str)
    cancelled=Signal()
    file_ready=Signal(str)
    kwin_failed=Signal()
    def __init__(self,config,library):
        super().__init__(); self.config=config; self.library=library; self.process=None
        self._busy=False; self.mode='capture'; self.review=False; self.fast=False
        self.target=None; self.temp=None
        self.file_ready.connect(self._finish_file)
        self.kwin_failed.connect(self._fallback)
    @property
    def busy(self):
        return self._busy or self.process is not None
    def take(self,mode='capture'):
        if self.busy:
            self.error.emit('Предыдущий захват ещё не завершён.'); return
        import uuid
        folder=self.config.captures/QDateTime.currentDateTime().toString('yyyy-MM-dd')
        folder.mkdir(parents=True,exist_ok=True)
        self.target=folder/('Screenshot_'+QDateTime.currentDateTime().toString('HH-mm-ss-zzz')+'_'+uuid.uuid4().hex[:6]+'.png')
        self.temp=self.target.with_name('.'+self.target.name)
        self.review=mode=='review'; self.mode=mode; self._busy=True
        if mode=='region':
            self._start_spectacle(); return
        import threading
        threading.Thread(target=self._kwin_worker,args=(mode,),daemon=True).start()
    def _kwin_worker(self,mode):
        """Capture through KWin's ScreenShot2 API: no Spectacle process startup."""
        try:
            from PySide6.QtGui import QImageWriter
            image=self._kwin_image(mode)
            if image is None or image.isNull(): raise RuntimeError('empty image')
            writer=QImageWriter(str(self.temp),b'png')
            # PNG quality 100 skips zlib work. Use it while a recording is
            # running so the shot costs as little compositor time as possible.
            writer.setQuality(100 if self.fast else 85)
            if not writer.write(image): raise RuntimeError('save failed')
        except Exception:
            self.kwin_failed.emit(); return
        self.file_ready.emit(str(self.temp))
    def _kwin_image(self,mode):
        if mode=='window': return kwin_capture('window')
        scope={'fullscreen':'workspace','current':'screen','activewindow':'window'}.get(
            self.config.get('capture_scope','fullscreen'),'workspace')
        return kwin_capture(scope)
    def _fallback(self):
        if self.process is None:
            self._start_spectacle()
    def _start_spectacle(self):
        option={'region':'--region','window':'--activewindow'}.get(self.mode,'--'+self.config.get('capture_scope','fullscreen'))
        self.process=QProcess(self)
        self.process.setProgram('spectacle')
        self.process.setArguments(['--background','--nonotify',option,'--output',str(self.temp)])
        self.process.finished.connect(self._done)
        self.process.errorOccurred.connect(self._failed)
        self.process.start()
    def _finish_file(self,path):
        if not self._busy: return
        self._busy=False
        try:
            Path(path).replace(self.target)
            item_id=self.library.add(self.target)
        except Exception:
            self.target.unlink(missing_ok=True)
            self.error.emit('Не удалось сохранить снимок.'); return
        self.finished.emit(item_id,self.review)
    def _failed(self, _):
        if self.process:
            self.process.deleteLater(); self.process=None
            self._busy=False
            self.error.emit('Не удалось запустить Spectacle. Проверь, что он установлен.')
    def _done(self,code,*args):
        if not self.process: return
        self.process.deleteLater(); self.process=None; self._busy=False
        reader=QImageReader(str(self.temp))
        if code==0 and self.temp.exists() and reader.canRead():
            self.temp.replace(self.target)
            item_id=self.library.add(self.target)
            self.finished.emit(item_id,self.review)
        else:
            self.temp.unlink(missing_ok=True)
            if self.mode!='region':
                self.error.emit('Захват не выполнен.')
            else:
                # Esc in the region selector is a normal cancellation.
                self.cancelled.emit()

class Shortcuts(QObject):
    activated=Signal(str)
    status=Signal(str)
    def __init__(self,config):
        super().__init__(); self.config=config; self.bus=None; self.components=[]
        self.foreign_shortcuts=[]
    def register(self):
        """Use Plasma's global accelerator on both X11 and Wayland."""
        try:
            import dbus
            # dbus-python supplies the typed arrays expected by KGlobalAccel.
            self.bus=dbus.SessionBus()
            self.iface=dbus.Interface(self.bus.get_object('org.kde.kglobalaccel','/kglobalaccel'), 'org.kde.KGlobalAccel')
            self.foreign_shortcuts=[]
            def free_conflict(component,action,component_name,action_name,sequence):
                ids=dbus.Array([component,action,component_name,action_name],signature='s')
                try: current=[int(key) for key in self.iface.shortcut(ids)]
                except Exception: return
                key=QKeySequence(sequence)[0].toCombined()
                if key not in current: return
                self.foreign_shortcuts.append((ids,current))
                self.iface.setForeignShortcut(ids,dbus.Array([item for item in current if item!=key],signature='i'))
            # FrameDock owns the F10 family. Clear the built-in screenshot and
            # Present Windows bindings only while FrameDock is running; close()
            # puts them back.
            free_conflict('screenshots','capture-full','Screenshots','Capture full screen','F10')
            free_conflict('screenshots','capture-region','Screenshots','Capture region','Shift+F10')
            free_conflict('kwin','ExposeAll','KWin','Toggle Present Windows (All desktops)','Ctrl+F10')
            try:
                self.iface.unRegister(dbus.Array([APP_ID,'capture_ctrl_shift_alt','Снимки','Сохранить весь экран (Ctrl+Shift+Alt+F10)'],signature='s'))
            except Exception: pass
            try:
                # The Discord quick-send action (F7) no longer exists; free the key.
                self.iface.unRegister(dbus.Array([APP_ID,'quick','Снимки','Снимок и быстрая отправка'],signature='s'))
            except Exception: pass
            labels={
                'capture':'Сохранить весь экран','capture_shift':'Сохранить весь экран (Shift+F10)',
                'capture_ctrl':'Сохранить весь экран (Ctrl+F10)','capture_ctrl_shift':'Сохранить весь экран (Ctrl+Shift+F10)',
                'capture_alt':'Сохранить весь экран (Alt+F10)','capture_shift_alt':'Сохранить весь экран (Shift+Alt+F10)','capture_meta':'Сохранить весь экран (Meta+F10)',
                'region':'Сохранить фрагмент','review':'Снимок с просмотром',
                'clipboard':'Вставить изображение из буфера',
                'record':'Запись экрана',
            }
            legacy={'region':{'Shift+F10'},'review':{'Ctrl+F10'},'clipboard':{'Ctrl+Alt+F10','Ctrl+C+F10'}}
            failures=[]
            for action,sequence in self.config.get('shortcuts').items():
                ids=dbus.Array([APP_ID,action,'Снимки',tr(labels.get(action,action))],signature='s')
                self.iface.doRegister(ids)
                text=str(sequence).split('|')[0].strip()
                key=QKeySequence(text)[0].toCombined() if text and QKeySequence(text).count() else 0
                try: current=[int(item) for item in self.iface.shortcut(ids)]
                except Exception: current=[]
                old={QKeySequence(item)[0].toCombined() for item in legacy.get(action,set()) if QKeySequence(item).count()}
                # Keep a shortcut changed by the user in System Settings; only
                # apply our default when the action is new or still has the old one.
                effective=key
                if current and current!=[key] and not (old and set(current)<=old): effective=current[0]
                # setForeignShortcut leaves the action inactive. Re-registering
                # with setShortcut clears that state and makes physical keys work.
                if effective:
                    try: self.iface.unRegister(ids)
                    except Exception: pass
                    self.iface.doRegister(ids)
                    self.iface.setShortcut(ids,dbus.Array([effective],signature='i'),dbus.UInt32(2))
                    try: current=[int(item) for item in self.iface.shortcut(ids)]
                    except Exception: current=[]
                    if current!=[effective]: failures.append(sequence)
                else: failures.append(sequence)
                self.components.append(ids)
            path=str(self.iface.getComponent(APP_ID))
            connected=QDBusConnection.sessionBus().connect('org.kde.kglobalaccel',path,'org.kde.kglobalaccel.Component',
                'globalShortcutPressed',self,SLOT('on_pressed(QString,QString,qlonglong)'))
            if not connected: raise RuntimeError('D-Bus signal connection failed')
            self.status.emit('Заняты сочетания: '+', '.join(failures) if failures else 'Горячие клавиши подключены к KDE')
        except Exception:
            self.status.emit('Горячие клавиши недоступны. Открой приложение в сеансе KDE.')
    from PySide6.QtCore import Slot
    @Slot(str,str,'qlonglong')
    def on_pressed(self,component,action,timestamp):
        if component==APP_ID:
            self.activated.emit('capture' if action.startswith('capture') else action)
    def close(self):
        if self.bus:
            for ids in self.components:
                try: self.iface.setInactive(ids)
                except Exception: pass
            if self.foreign_shortcuts:
                import dbus
                for ids,keys in self.foreign_shortcuts:
                    try: self.iface.setForeignShortcut(ids,dbus.Array(keys,signature='i'))
                    except Exception: pass

from PySide6.QtCore import QThread
class Headset(QThread):
    status=Signal(str)
    action=Signal(str)
    def __init__(self,config):
        super().__init__(); self.config=config; self.running=True
    def stop(self): self.running=False
    def run(self):
        try:
            from evdev import InputDevice,list_devices,ecodes
        except ImportError:
            self.status.emit('Для кнопок нужен пакет python3-evdev'); return
        while self.running:
            if not self.config.get('headset_enabled'):
                self.status.emit('Переназначение выключено'); self.msleep(1000); continue
            device=None
            try:
                for path in list_devices():
                    candidate=InputDevice(path)
                    keys=candidate.capabilities().get(ecodes.EV_KEY,[])
                    if candidate.info.vendor==0x046d and candidate.info.product==0x0acb and ecodes.KEY_VOLUMEUP in keys:
                        device=candidate; break
                    candidate.close()
                if device is None:
                    self.status.emit('G435 недоступна · проверь подключение и доступ к кнопкам')
                    self.msleep(2000); continue
                device.grab()
                self.status.emit('G435 подключена · двойные нажатия активны')
                gesture=Gesture(self.config.get('double_interval')/1000)
                while self.running and self.config.get('headset_enabled'):
                    gesture.interval=self.config.get('double_interval')/1000
                    ready,_,_=select.select([device.fd],[],[],max(.005,min(1,gesture.interval-(time.monotonic()-gesture.pending[1]))) if gesture.pending else 1)
                    actions=gesture.tick(time.monotonic())
                    if ready:
                        for event in device.read():
                            if event.type!=ecodes.EV_KEY: continue
                            if event.code in (ecodes.KEY_VOLUMEUP,ecodes.KEY_VOLUMEDOWN):
                                direction='up' if event.code==ecodes.KEY_VOLUMEUP else 'down'
                                actions+=gesture.feed(direction,event.value,time.monotonic())
                            elif event.value==1:
                                mapping={ecodes.KEY_PLAYPAUSE:'PlayPause',ecodes.KEY_NEXTSONG:'Next',ecodes.KEY_PREVIOUSSONG:'Previous'}
                                if event.code in mapping: self.media(mapping[event.code])
                                elif event.code==ecodes.KEY_MUTE: self.pulse('set-sink-mute','@DEFAULT_SINK@','toggle')
                                elif event.code==ecodes.KEY_MICMUTE: self.pulse('set-source-mute','@DEFAULT_SOURCE@','toggle')
                    for kind,direction in actions:
                        if kind=='volume': self.volume(direction)
                        else:
                            command=self.config.get('up_action' if direction=='up' else 'down_action')
                            if command=='Volume': self.volume(direction,2)
                            else: self.media(command)
            except PermissionError:
                self.status.emit('Нужен доступ к кнопкам G435 — инструкция в разделе «Наушники»')
                self.msleep(2000)
            except Exception:
                self.status.emit('G435 отключена или занята другой программой'); self.msleep(2000)
            finally:
                if device:
                    try: device.ungrab()
                    except Exception: pass
                    device.close()
    def pulse(self,*args):
        result=subprocess.run(['pactl',*args],capture_output=True,timeout=3)
        if result.returncode: self.action.emit('Не удалось изменить громкость')
    def volume(self,direction,count=1):
        sign='+' if direction=='up' else '-'
        subprocess.run(['wpctl','set-volume','--limit','1.0','@DEFAULT_AUDIO_SINK@',f'{self.config.get("volume_step",5)*count}%{sign}'],capture_output=True,timeout=3)
    def media(self,command):
        if command=='None': return
        try:
            import dbus
            bus=dbus.SessionBus()
            names=sorted(str(n) for n in bus.list_names() if str(n).startswith('org.mpris.MediaPlayer2.'))
            chosen=self.config.get('player','auto')
            if chosen!='auto': names=[n for n in names if n==chosen or n.startswith('org.mpris.MediaPlayer2.'+chosen)]
            else:
                playing=[]
                for n in names:
                    try:
                        props=dbus.Interface(bus.get_object(n,'/org/mpris/MediaPlayer2'),'org.freedesktop.DBus.Properties')
                        if str(props.Get('org.mpris.MediaPlayer2.Player','PlaybackStatus'))=='Playing': playing.append(n)
                    except Exception: pass
                names=playing or names
            if not names: self.action.emit('Нет доступного плеера'); return
            player=dbus.Interface(bus.get_object(names[0],'/org/mpris/MediaPlayer2'),'org.mpris.MediaPlayer2.Player')
            getattr(player,command)()
            self.action.emit({'Next':'Следующий трек','Previous':'Предыдущий трек','PlayPause':'Пауза / воспроизведение'}.get(command,command))
        except Exception: self.action.emit('Плеер не поддерживает эту команду')
