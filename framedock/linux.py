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

class Capture(QObject):
    finished=Signal(str, bool)
    error=Signal(str)
    def __init__(self,config,library):
        super().__init__(); self.config=config; self.library=library; self.process=None
    def take(self,mode='capture'):
        if self.process is not None:
            self.error.emit('Предыдущий захват ещё не завершён.'); return
        import uuid
        folder=self.config.captures/QDateTime.currentDateTime().toString('yyyy-MM-dd')
        folder.mkdir(parents=True,exist_ok=True)
        self.target=folder/('Кадр_'+QDateTime.currentDateTime().toString('HH-mm-ss-zzz')+'_'+uuid.uuid4().hex[:6]+'.png')
        self.temp=self.target.with_name('.'+self.target.name)
        self.review=mode=='review'
        self.mode=mode
        option='--region' if mode=='region' else '--'+self.config.get('capture_scope','fullscreen')
        self.process=QProcess(self)
        self.process.setProgram('spectacle')
        self.process.setArguments(['--background','--nonotify',option,'--output',str(self.temp)])
        self.process.finished.connect(self._done)
        self.process.errorOccurred.connect(self._failed)
        self.process.start()
    def _failed(self, _):
        if self.process:
            self.process.deleteLater(); self.process=None
            self.error.emit('Не удалось запустить Spectacle. Проверь, что он установлен.')
    def _done(self,code,*args):
        if not self.process: return
        self.process.deleteLater(); self.process=None
        reader=QImageReader(str(self.temp))
        if code==0 and self.temp.exists() and reader.canRead():
            self.temp.replace(self.target)
            item_id=self.library.add(self.target)
            self.finished.emit(item_id,self.review)
        else:
            self.temp.unlink(missing_ok=True)
            if self.mode!='region':
                self.error.emit('Захват не выполнен.')
            # Esc in the region selector is a normal cancellation.

class Shortcuts(QObject):
    activated=Signal(str)
    status=Signal(str)
    def __init__(self,config):
        super().__init__(); self.config=config; self.bus=None; self.components=[]
    def register(self):
        """Use Plasma's global accelerator on both X11 and Wayland."""
        try:
            import dbus
            # dbus-python supplies the typed arrays expected by KGlobalAccel.
            self.bus=dbus.SessionBus()
            self.iface=dbus.Interface(self.bus.get_object('org.kde.kglobalaccel','/kglobalaccel'), 'org.kde.KGlobalAccel')
            failures=[]
            for action,sequence in self.config.get('shortcuts').items():
                ids=dbus.Array([APP_ID,action,'Снимки',tr({'capture':'Сохранить весь экран','region':'Сохранить фрагмент','review':'Снимок с просмотром','quick':'Снимок и быстрая отправка'}[action])],signature='s')
                self.iface.doRegister(ids)
                key=QKeySequence(sequence)[0].toCombined()
                # SetPresent=2, Autoloading=0: preserve changes made in System Settings.
                assigned=self.iface.setShortcut(ids,dbus.Array([key],signature='i'),dbus.UInt32(2))
                if not assigned or not any(assigned): failures.append(sequence)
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
        if component==APP_ID: self.activated.emit(action)
    def close(self):
        if self.bus:
            for ids in self.components:
                try: self.iface.setInactive(ids)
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
