from __future__ import annotations
import os
import shutil
import subprocess
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from PySide6.QtCore import Qt, QFileSystemWatcher, QSize, QSizeF, QRect, QRectF, QPoint, QPointF, QDate, QDateTime, QLocale, QTimer, QUrl, Signal, QObject, QRunnable, QThreadPool, QPropertyAnimation, QEasingCurve, QByteArray
from PySide6.QtGui import QPixmap, QIcon, QColor, QPainter, QPen, QFont, QImageReader, QDesktopServices, QPixmapCache, QImage, QPainterPath, QKeySequence, QShortcut, QAction, QCursor
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QHBoxLayout,QVBoxLayout,QLabel,QPushButton,QToolButton,QMenu,
    QLineEdit,QPlainTextEdit,QComboBox,QListWidget,QListWidgetItem,QAbstractItemView,QStackedWidget,QFrame,QFormLayout,
    QCheckBox,QSpinBox,QFileDialog,QMessageBox,QDialog,QDialogButtonBox,QLayout,QStyledItemDelegate,QStyle,QSystemTrayIcon,QScrollArea,QRubberBand,QGridLayout,QSlider,QColorDialog,QGraphicsOpacityEffect,QInputDialog,QSizePolicy,QProgressDialog)
from . import __version__
from .core import Config, Library, APP_ID, IMAGE_EXT, load_image, clean_tag_names, COLLECTION_COLORS, restore_snapshot
from .discord_api import Discord, NetworkWorker, DiscordImportWorker
from .editor import EditorDialog
from .notes_ui import NotesPage
from .i18n import LANGUAGES, get_language, set_language, tr, trf, file_count
from .linux import Capture, Shortcuts, Headset, kwin_capture
from .region import RegionSelector

from .design import THEMES, ALIASES, glyph, dot_icon, Backdrop, ThemeCard, Toggle

STATUS={'inbox':'Не разобрано','queued':'В очереди','sending':'Отправляется','sent':'Отправлено','archived':'Старый архив',
        'failed':'Ошибка отправки','uncertain':'Проверка доставки','trash':'В корзине'}
SOURCE_LABELS={'screenshot':'Снимок','clipboard':'Буфер обмена','import':'Импорт','drop':'Импорт','hub':'Хаб','discord':'Discord','edit':'Редактор','legacy':'Импорт'}
HEADER_ROLE=Qt.UserRole+1
# Thumbnails fill their card and are centre-cropped, unless that would cut off
# more than this share of the image (tall phone shots, ultra-wide panoramas):
# those are shown whole on the card background instead.
COVER_MAX_CROP=.25
def cover_size(source,box):
    """Scaled size of *source* that fills *box*, or fits inside it if filling would crop too much."""
    if source.isEmpty() or box.isEmpty():return QSize(source)
    filled=source.scaled(box,Qt.KeepAspectRatioByExpanding)
    crop=max(1-box.width()/filled.width(),1-box.height()/filled.height())
    return filled if crop<=COVER_MAX_CROP else source.scaled(box,Qt.KeepAspectRatio)
def icon(size=64):
    from PySide6.QtSvg import QSvgRenderer
    path=Path(__file__).parent.parent/'assets/framedock.svg'
    pix=QPixmap(size*2,size*2);pix.fill(Qt.transparent)
    painter=QPainter(pix);QSvgRenderer(str(path)).render(painter);painter.end();pix.setDevicePixelRatio(2)
    return QIcon(pix)

def load_pixmap(path):
    image=load_image(path)
    return QPixmap.fromImage(image) if not image.isNull() else QPixmap()

def rgba(color,alpha):
    value=QColor(color);return f'rgba({value.red()},{value.green()},{value.blue()},{alpha})'

def tint(color,alpha):
    value=QColor(color);value.setAlpha(alpha);return value

THUMBNAIL_MIN_WIDTH=256
THUMBNAIL_MAX_WIDTH=480

def button(text,callback=None,primary=False):
    b=QPushButton(text); b.setCursor(Qt.PointingHandCursor)
    if primary: b.setObjectName('primary')
    if callback: b.clicked.connect(callback)
    return b

def label(text,style=''):
    w=QLabel(text); w.setWordWrap(True)
    if style: w.setObjectName(style)
    w.setTextFormat(Qt.PlainText)
    return w

def format_size(value):
    value=float(max(0,value or 0));units=('B','KB','MB','GB','TB')
    for unit in units:
        if value<1024 or unit=='TB':
            return f'{value:.0f} {unit}' if unit=='B' else f'{value:.1f} {unit}'
        value/=1024

class TaskSignals(QObject):
    result=Signal(object)
    error=Signal(str)
class Task(QRunnable):
    def __init__(self,fn): super().__init__(); self.fn=fn; self.signals=TaskSignals()
    def run(self):
        try: self.signals.result.emit(self.fn())
        except Exception as e: self.signals.error.emit(str(e) if type(e).__name__=='DiscordError' else 'Операция не выполнена. Проверь настройки и доступ к файлам.')

class CropCanvas(QLabel):
    def __init__(self,path):
        super().__init__(); self.image=load_image(path); self.setMinimumSize(640,400); self.setCursor(Qt.CrossCursor)
        self.setAlignment(Qt.AlignCenter); self.rubber=QRubberBand(QRubberBand.Rectangle,self); self.origin=QPoint(); self.box=QRect()
    def set_accent(self,color):self.rubber.setStyleSheet(f'QRubberBand {{ border:1px solid {color}; background:rgba(255,255,255,16); }}')
    def resizeEvent(self,event):
        self.setPixmap(QPixmap.fromImage(self.image).scaled(self.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation)); self.rubber.hide(); self.box=QRect()
    def image_rect(self):
        p=self.pixmap(); return QRect((self.width()-p.width())//2,(self.height()-p.height())//2,p.width(),p.height())
    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton and self.image_rect().contains(event.position().toPoint()):
            self.origin=event.position().toPoint(); self.rubber.setGeometry(QRect(self.origin,QSize())); self.rubber.show()
    def mouseMoveEvent(self,event):
        if event.buttons() & Qt.LeftButton:
            self.box=QRect(self.origin,event.position().toPoint()).normalized().intersected(self.image_rect()); self.rubber.setGeometry(self.box)
    def cropped(self):
        if self.box.width()<4 or self.box.height()<4: return QImage()
        r=self.image_rect(); sx=self.image.width()/r.width(); sy=self.image.height()/r.height()
        return self.image.copy(QRect(round((self.box.x()-r.x())*sx),round((self.box.y()-r.y())*sy),round(self.box.width()*sx),round(self.box.height()*sy)))

class AdaptiveGrid(QListWidget):
    def __init__(self,window):super().__init__();self.owner=window
    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton and getattr(self.owner,'select_mode',False):
            item=self.itemAt(event.position().toPoint())
            if item and item.data(Qt.UserRole):
                item.setSelected(not item.isSelected())
            else:
                self.clearSelection()
            self.owner.selection_changed();event.accept();return
        if event.button()==Qt.LeftButton and event.modifiers()==Qt.NoModifier:
            item=self.itemAt(event.position().toPoint())
            if item and item.isSelected():
                item.setSelected(False);event.accept();return
        super().mousePressEvent(event)
    def wheelEvent(self,event):
        delta=event.pixelDelta().y()
        if delta:
            distance=round(-delta*.65)
        else:
            distance=round(-event.angleDelta().y()/120*125)
        bar=self.verticalScrollBar()
        start=self.scroll_animation.endValue() if getattr(self,'scroll_animation',None) and self.scroll_animation.state()==QPropertyAnimation.Running else bar.value()
        animation=QPropertyAnimation(bar,b'value',self);animation.setDuration(150);animation.setStartValue(bar.value())
        animation.setEndValue(max(bar.minimum(),min(bar.maximum(),start+distance)));animation.setEasingCurve(QEasingCurve.OutCubic)
        self.scroll_animation=animation;animation.start();event.accept()
    def contextMenuEvent(self,event):self.owner.grid_context_menu(event)
    def keyPressEvent(self,event):
        if event.key()==Qt.Key_Delete:
            if self.owner.active_view!='trash':self.owner.trash_selected()
            elif self.owner.selected:self.owner.empty_trash(self.owner.selected)
            return
        if event.key() in (Qt.Key_Return,Qt.Key_Enter):self.owner.open_image();return
        super().keyPressEvent(event)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        QTimer.singleShot(0,self.owner.layout_cards)

class EmptyState(QWidget):
    """Friendly placeholder that explains the active filter and offers a way out."""
    def __init__(self,window):
        super().__init__();self.owner=window
        v=QVBoxLayout(self);v.setContentsMargins(24,24,24,24);v.setSpacing(10);v.setAlignment(Qt.AlignCenter)
        self.icon_frame=QFrame();self.icon_frame.setObjectName('emptyIcon');self.icon_frame.setFixedSize(72,72)
        frame_layout=QVBoxLayout(self.icon_frame);frame_layout.setContentsMargins(0,0,0,0)
        self.icon_label=QLabel();self.icon_label.setAlignment(Qt.AlignCenter);frame_layout.addWidget(self.icon_label)
        v.addWidget(self.icon_frame,0,Qt.AlignHCenter);v.addSpacing(4)
        self.title=label('','emptyTitle');self.title.setAlignment(Qt.AlignCenter);v.addWidget(self.title)
        self.hint=label('','emptyHint');self.hint.setAlignment(Qt.AlignCenter);self.hint.setMinimumWidth(400);self.hint.setMaximumWidth(440);v.addWidget(self.hint)
        v.addSpacing(6);self.action=button('',self.run_action,True);self.action.hide();v.addWidget(self.action,0,Qt.AlignHCenter)
        self.icon_name='camera';self.action_kind='capture'
    def run_action(self):
        if self.action_kind=='search':self.owner.search.clear()
        elif self.action_kind=='tag':self.owner.set_tag_filter('')
        elif self.action_kind=='collection':self.owner.show_collection('')
        else:self.owner.take('capture')
    def update_state(self,key,query='',tag='',collection='',collection_name=''):
        query=(query or '').strip()
        if query:
            self.icon_name='search';self.title.setText(tr('Ничего не найдено'))
            self.hint.setText(trf('Ничего не совпало с «{query}».',query=query))
            self.action_kind='search';self.action.setText(tr('Сбросить поиск'));self.action.show()
        elif tag:
            self.icon_name='tag';self.title.setText(tr('Нет снимков с этим тегом'))
            self.hint.setText(trf('Тег «{tag}» пока ни к чему не привязан.',tag=tag))
            self.action_kind='tag';self.action.setText(tr('Сбросить тег'));self.action.show()
        elif collection:
            self.icon_name='folder';self.title.setText(tr('Коллекция пуста'))
            self.hint.setText(trf('В коллекции «{name}» пока нет снимков.',name=collection_name or tr('Без коллекции')))
            self.action_kind='collection';self.action.setText(tr('Показать все фото'));self.action.show()
        else:
            options={
                'inbox':('camera','Нет снимков','Сделай первый снимок — он появится здесь.','capture','Снять снимок'),
                'queue':('refresh','Очередь пуста','Снимки, ожидающие отправки, появятся здесь.',None,''),
                'archive':('folder','Архив пуст','Отправленные снимки переходят сюда и остаются на диске.','capture','Снять снимок'),
                'all':('grid','Библиотека пуста','Сделай первый снимок — он появится здесь.','capture','Снять снимок'),
                'recent':('clock','Нет недавних снимков','За выбранный период снимков нет.','capture','Снять снимок'),
                'unsorted':('folder','Нет несортированных','Снимки без коллекции появятся здесь.','capture','Снять снимок'),
                'favorites':('star','В избранном пусто','Отмечай снимки звездой в инспекторе.',None,''),
                'trash':('trash','Корзина пуста','Удалённые снимки можно восстановить отсюда.',None,''),
            }
            name,title,hint,kind,action=options.get(key,options['inbox'])
            self.icon_name=name;self.title.setText(tr(title));self.hint.setText(tr(hint))
            self.action_kind=kind or 'capture';self.action.setText(tr(action));self.action.setVisible(bool(kind))
        self.refresh_icon()
    def refresh_icon(self):
        self.icon_label.setPixmap(glyph(self.icon_name,self.owner.colors['accent'],30).pixmap(30,30))

class DropOverlay(QFrame):
    """Accent overlay shown while image files are dragged over the gallery."""
    def __init__(self,parent):
        super().__init__(parent);self.setObjectName('dropOverlay');self.setAttribute(Qt.WA_TransparentForMouseEvents);self.hide()
        v=QVBoxLayout(self);v.setContentsMargins(30,30,30,30);v.setSpacing(12);v.setAlignment(Qt.AlignCenter)
        self.icon=QLabel();self.icon.setAlignment(Qt.AlignCenter);v.addWidget(self.icon,0,Qt.AlignHCenter)
        self.title=label(tr('Перетащите изображения сюда'),'emptyTitle');self.title.setAlignment(Qt.AlignCenter);self.title.setWordWrap(True);v.addWidget(self.title)
        self.hint=label(tr('PNG, JPEG или WebP — файлы копируются в папку снимков.'),'emptyHint');self.hint.setAlignment(Qt.AlignCenter);self.hint.setWordWrap(True);v.addWidget(self.hint)
    def restyle(self,colors):
        base=QColor(colors['bg']);base.setAlpha(255)
        self.setStyleSheet(f'''QFrame#dropOverlay {{ background:rgba({base.red()},{base.green()},{base.blue()},{base.alpha()}); border:2px dashed {colors['accent']}; border-radius:19px; }}''')
        self.icon.setPixmap(glyph('grid',colors['accent'],46).pixmap(46,46))
        self.title.setStyleSheet(f'color:{colors["text"]};')
        self.hint.setStyleSheet(f'color:{colors["muted"]};')
    def show_over(self):
        self.setGeometry(self.parentWidget().rect());self.show();self.raise_()

class GalleryBody(QFrame):
    """Container that keeps the drop overlay above the grid or empty state."""
    def __init__(self):
        super().__init__();self.overlay=DropOverlay(self)
    def resizeEvent(self,event):
        super().resizeEvent(event);self.overlay.setGeometry(self.rect())

class ViewerCanvas(QWidget):
    """DPR-aware image canvas with fit, 1:1 zoom and drag panning."""
    step=Signal(int)
    changed=Signal()
    def __init__(self,parent=None):
        super().__init__(parent);self.setMinimumSize(1,1);self.setFocusPolicy(Qt.NoFocus)
        self.pixmap=QPixmap();self.fit=True;self.scale=1.0;self.offset=QPointF()
        self.rendered=QPixmap();self.render_key=None
        self.dragging=False;self.drag_origin=QPointF();self.drag_offset=QPointF()
        self.setCursor(Qt.OpenHandCursor)
    def set_image(self,pixmap):
        self.pixmap=pixmap;self.fit=True;self.scale=1.0;self.offset=QPointF()
        self.rendered=QPixmap();self.render_key=None;self.update();self.changed.emit()
    def fit_scale(self):
        if self.pixmap.isNull() or self.width()<=0 or self.height()<=0:return 1.0
        return min(self.width()/self.pixmap.width(),self.height()/self.pixmap.height())
    def effective_scale(self):
        return self.fit_scale() if self.fit else self.scale
    def image_size(self):
        if self.pixmap.isNull():return QSizeF(0,0)
        scale=self.effective_scale();return QSizeF(self.pixmap.width()*scale,self.pixmap.height()*scale)
    def clamp(self):
        size=self.image_size();limit_x=max(0,(size.width()-self.width())/2);limit_y=max(0,(size.height()-self.height())/2)
        self.offset.setX(max(-limit_x,min(limit_x,self.offset.x())))
        self.offset.setY(max(-limit_y,min(limit_y,self.offset.y())))
    def zoom_to(self,scale,anchor=None):
        if self.pixmap.isNull():return
        old=self.effective_scale();new=max(.05,min(8.0,scale))
        if anchor is None:anchor=QPointF(self.width()/2,self.height()/2)
        center=QPointF(self.width()/2,self.height()/2)
        point=(anchor-center-self.offset)/old
        self.fit=False;self.scale=new;self.offset=anchor-center-point*new
        self.clamp();self.update();self.changed.emit()
    def fit_image(self):
        self.fit=True;self.offset=QPointF();self.update();self.changed.emit()
    def toggle_zoom(self):
        if self.fit or self.scale<.999:self.zoom_to(1.0)
        else:self.fit_image()
    def render_pixmap(self,size):
        dpr=self.devicePixelRatioF() or 1.0
        physical=QSize(max(1,round(size.width()*dpr)),max(1,round(size.height()*dpr)))
        key=(self.pixmap.cacheKey(),physical.width(),physical.height())
        if key==self.render_key:return self.rendered
        if physical.width()<=self.pixmap.width() and physical.height()<=self.pixmap.height():
            scaled=self.pixmap.scaled(physical,Qt.IgnoreAspectRatio,Qt.SmoothTransformation)
            scaled.setDevicePixelRatio(dpr);self.rendered=scaled
        else:
            self.rendered=self.pixmap
        self.render_key=key;return self.rendered
    def paintEvent(self,event):
        p=QPainter(self);p.fillRect(self.rect(),QColor('#08090e'))
        if self.pixmap.isNull():
            p.setPen(QColor('#98a2b8'));p.drawText(self.rect(),Qt.AlignCenter,tr('Файл не найден'));return
        size=self.image_size()
        target=QRectF((self.width()-size.width())/2+self.offset.x(),(self.height()-size.height())/2+self.offset.y(),size.width(),size.height())
        pix=self.render_pixmap(size);p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(target,pix,QRectF(pix.rect()))
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.fit:self.offset=QPointF()
        else:self.clamp()
        self.update();self.changed.emit()
    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton and not self.pixmap.isNull():
            self.dragging=True;self.drag_origin=event.position();self.drag_offset=QPointF(self.offset)
            self.setCursor(Qt.ClosedHandCursor);event.accept()
    def mouseMoveEvent(self,event):
        if self.dragging:
            self.offset=self.drag_offset+(event.position()-self.drag_origin);self.clamp();self.update();event.accept()
    def mouseReleaseEvent(self,event):
        if event.button()==Qt.LeftButton:
            self.dragging=False;self.setCursor(Qt.OpenHandCursor);event.accept()
    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.LeftButton:self.toggle_zoom();event.accept()
    def wheelEvent(self,event):
        delta=event.angleDelta().y()
        if not delta:return
        if event.modifiers() & Qt.ControlModifier:
            self.zoom_to(self.effective_scale()*(1.25 if delta>0 else .8),event.position())
        else:self.step.emit(-1 if delta>0 else 1)
        event.accept()

class FullscreenImage(QDialog):
    def __init__(self,paths,index=0,parent=None):
        super().__init__(parent);self.paths=paths;self.index=index;self.owner=parent;self.setWindowTitle(tr('Просмотр снимка'))
        self.setStyleSheet('QDialog{background:#08090e} QLabel{color:#f5f3ff}')
        layout=QVBoxLayout(self);layout.setContentsMargins(18,14,18,14);layout.setSpacing(9)
        self.canvas=ViewerCanvas();layout.addWidget(self.canvas,1)
        footer=QHBoxLayout();footer.addStretch()
        self.caption=QLabel();self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setStyleSheet('background:rgba(22,25,36,215);padding:9px 18px;border-radius:10px;font-size:13px')
        footer.addWidget(self.caption);footer.addStretch();layout.addLayout(footer)
        controls=QHBoxLayout();controls.setSpacing(6)
        self.zoom_label=QLabel();self.zoom_label.setStyleSheet('color:#98a2b8;font-size:12px;min-width:52px')
        controls.addWidget(self.tool(tr('Вписать'),tr('Вписать изображение (0)'),self.canvas.fit_image))
        controls.addWidget(self.tool('1:1',tr('Оригинальный размер (1)'),lambda:self.canvas.zoom_to(1.0)))
        controls.addWidget(self.tool('−',tr('Уменьшить'),lambda:self.zoom(.8)))
        controls.addWidget(self.tool('+',tr('Увеличить'),lambda:self.zoom(1.25)))
        controls.addWidget(self.zoom_label);controls.addStretch()
        controls.addWidget(self.tool(tr('Копировать'),tr('Копировать изображение'),self.copy))
        controls.addWidget(self.tool(tr('Редактировать'),tr('Редактировать копию'),self.edit_current))
        controls.addWidget(self.tool(tr('Открыть'),tr('Открыть внешним просмотрщиком'),self.open_external))
        layout.addLayout(controls)
        self.hint=QLabel();self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setStyleSheet('color:#98a2b8;font-size:12px');layout.addWidget(self.hint)
        self.hint_text=tr('← → навигация · Ctrl+колесо масштаб · 0 вписать · 1 оригинал · Esc закрыть')
        self.hint.setText(self.hint_text)
        self.canvas.step.connect(self.step);self.canvas.changed.connect(self.update_status)
        self.show_image()
    def tool(self,text,tip,callback):
        b=QPushButton(text);b.setFixedHeight(28);b.setCursor(Qt.PointingHandCursor);b.setFocusPolicy(Qt.NoFocus);b.setToolTip(tip);b.clicked.connect(callback)
        b.setStyleSheet('QPushButton{background:rgba(30,34,48,190);border:1px solid rgba(80,90,120,160);border-radius:8px;padding:3px 10px;color:#dce2f2}QPushButton:hover{background:rgba(50,56,80,220)}')
        return b
    def zoom(self,factor):self.canvas.zoom_to(self.canvas.effective_scale()*factor)
    def update_status(self):
        percent=round(self.canvas.effective_scale()*100)
        self.zoom_label.setText(f'{percent}%')
    def show_image(self):
        path=self.paths[self.index];pix=load_pixmap(path)
        self.canvas.set_image(pix)
        self.caption.setText(f'{self.index+1} / {len(self.paths)}    ·    {Path(path).name}')
        self.update_status()
    def step(self,delta):
        if not self.paths:return
        self.index=(self.index+delta)%len(self.paths);self.show_image()
    def copy(self):
        if self.canvas.pixmap.isNull():return
        QApplication.clipboard().setImage(self.canvas.pixmap.toImage())
        self.hint.setText(tr('Изображение в буфере обмена'))
        QTimer.singleShot(1400,lambda:self.hint.setText(self.hint_text))
    def edit_current(self):
        if not self.paths:return
        path=self.paths[self.index]
        self.accept()
        if self.owner:self.owner.edit_path(path)
    def open_external(self):
        if self.paths:QDesktopServices.openUrl(QUrl.fromLocalFile(self.paths[self.index]))
    def wheelEvent(self,event):
        delta=event.angleDelta().y()
        if delta:self.step(-1 if delta>0 else 1)
        event.accept()
    def keyPressEvent(self,event):
        key=event.key()
        if key==Qt.Key_Escape:self.close()
        elif key in (Qt.Key_Right,Qt.Key_Down):self.step(1)
        elif key in (Qt.Key_Left,Qt.Key_Up):self.step(-1)
        elif key in (Qt.Key_Plus,Qt.Key_Equal):self.zoom(1.25)
        elif key==Qt.Key_Minus:self.zoom(.8)
        elif key==Qt.Key_0:self.canvas.fit_image()
        elif key==Qt.Key_1:self.canvas.zoom_to(1.0)
        elif key==Qt.Key_Space:self.canvas.toggle_zoom()
        else:super().keyPressEvent(event)

class NavItem(QPushButton):
    """Sidebar entry whose counter is right-aligned instead of glued to the label."""
    def __init__(self,window):super().__init__();self.owner=window;self.count=0
    def set_entry(self,text,count=0):
        self.count=int(count or 0);self.setText(text)
        self.setAccessibleName(f'{text} {self.count}' if self.count else text);self.update()
    def paintEvent(self,event):
        super().paintEvent(event)
        if not self.count:return
        c=self.owner.colors;p=QPainter(self)
        font=QFont(self.font());font.setPixelSize(12);font.setWeight(QFont.DemiBold if self.isChecked() else QFont.Normal);p.setFont(font)
        p.setPen(QColor(c['accent'] if self.isChecked() else c['muted']))
        p.drawText(self.rect().adjusted(0,0,-11,0),Qt.AlignRight|Qt.AlignVCenter,str(self.count))

class Cards(QStyledItemDelegate):
    def __init__(self,window):super().__init__(window);self.window=window
    def sizeHint(self,option,index):
        if index.data(HEADER_ROLE) is not None:return QSize(max(220,self.window.grid.viewport().width()),40)
        return self.window.card_size()
    def paint_header(self,p,option,text):
        c=self.window.colors;r=QRectF(option.rect)
        p.save();p.setFont(self.window.header_font);p.setPen(c['muted'])
        metrics=p.fontMetrics();width=metrics.horizontalAdvance(text)
        p.drawText(QRectF(r.x()+6,r.y()+6,min(width+6,r.width()-24),r.height()-12),Qt.AlignVCenter,text)
        start=r.x()+16+width
        if start<r.right()-12:
            p.setPen(c['line_95']);p.drawLine(QPointF(start,r.center().y()),QPointF(r.right()-6,r.center().y()))
        p.restore()
    def paint(self,p,option,index):
        header=index.data(HEADER_ROLE)
        if header is not None:return self.paint_header(p,option,header)
        row=index.data(Qt.UserRole);c=self.window.colors
        p.save();p.setRenderHint(QPainter.Antialiasing)
        r=QRectF(option.rect).adjusted(6,6,-6,-6);selected=bool(option.state & QStyle.State_Selected);hover=bool(option.state & QStyle.State_MouseOver)
        if selected:
            p.setBrush(c['accent_wash'])
        elif hover:
            p.setBrush(c['card_hover'])
        else:
            p.setBrush(c['card_brush'])
        p.setPen(c['pen_selected'] if selected else c['pen_hover'] if hover else c['pen_normal'])
        p.drawRoundedRect(r,15,15)
        collection_color=self.window.collection_colors.get(row.get('collection_id',''))
        if collection_color:
            p.setPen(Qt.NoPen);p.setBrush(QColor(collection_color));p.drawRoundedRect(QRectF(r.x()+3,r.y()+20,3,max(12,r.height()-40)),1.5,1.5)
        ir=QRectF(r.x()+7,r.y()+7,r.width()-14,r.height()-48)
        p.setPen(Qt.NoPen);p.setBrush(c['thumb_bg']);p.drawRoundedRect(ir,10,10)
        pix=self.window.thumbnail(row['path'])
        if not pix.isNull():
            # Corners are baked into the cached card pixmap, so paint needs no
            # QPainterPath clip per visible card.
            scaled=self.window.card_pixmap(pix,ir.size().toSize())
            dpr=scaled.devicePixelRatio() or 1
            p.drawPixmap(QPointF(ir.center().x()-scaled.width()/dpr/2,ir.center().y()-scaled.height()/dpr/2),scaled)
        else:
            p.setPen(c['line_150']);p.drawRoundedRect(ir.adjusted(18,18,-18,-18),6,6)
        # Footer: title (or time) first, then muted details: time if titled, first tag.
        stamp=time.strftime('%d.%m · %H:%M',time.localtime(row['created']))
        title=row['title'] or stamp
        extra=[stamp] if row['title'] else []
        tags=row.get('tags') or []
        if tags:extra.append('#'+tags[0]+(f' +{len(tags)-1}' if len(tags)>1 else ''))
        label_rect=QRectF(r.x()+13,r.bottom()-32,r.width()-(62 if row.get('favorite') else 42),20)
        p.setFont(self.window.card_font);metrics=p.fontMetrics()
        title_text=metrics.elidedText(title,Qt.ElideRight,int(label_rect.width()))
        p.setPen(c['text_brush']);p.drawText(label_rect,Qt.AlignVCenter,title_text)
        rest=label_rect.width()-metrics.horizontalAdvance(title_text)-10
        if extra and rest>30:
            p.setFont(self.window.card_meta_font);p.setPen(c['muted_brush'])
            meta=p.fontMetrics().elidedText(' · '.join(extra),Qt.ElideRight,int(rest))
            p.drawText(QRectF(label_rect.right()-rest,label_rect.y(),rest,label_rect.height()),Qt.AlignVCenter,meta)
        if row.get('favorite'):
            star=self.window.card_star
            p.drawPixmap(QPointF(r.right()-(56 if row['status'] in ('failed','uncertain','queued','sending') else 31),r.bottom()-31),star)
        status=row['status']
        if status in ('failed','uncertain'):
            badge=QRectF(r.right()-31,r.bottom()-33,20,20)
            p.setPen(Qt.NoPen);p.setBrush(c['badge_warn']);p.drawEllipse(badge)
            p.setFont(self.window.card_badge_font);p.setPen(c['badge_ink']);p.drawText(badge,Qt.AlignCenter,'!' if status=='failed' else '?')
        elif status in ('queued','sending'):
            p.setPen(Qt.NoPen);p.setBrush(c['accent']);p.drawEllipse(QRectF(r.right()-21,r.bottom()-25,6,6))
        if selected or hover or self.window.select_mode:
            circle=QRectF(ir.right()-30,ir.top()+9,22,22)
            if selected:p.setPen(c['pen_selected']);p.setBrush(c['accent'])
            elif self.window.select_mode:p.setPen(c['pen_hover']);p.setBrush(c['input'])
            else:p.setPen(c['pen_ring']);p.setBrush(c['accent_90'])
            p.drawEllipse(circle)
            if selected:
                p.setPen(c['pen_ink']);p.drawLine(circle.topLeft().toPoint()+QPoint(6,11),circle.topLeft().toPoint()+QPoint(10,15));p.drawLine(circle.topLeft().toPoint()+QPoint(10,15),circle.topLeft().toPoint()+QPoint(17,7))
        p.restore()

class Window(QMainWindow):
    def __init__(self,config,library,services=True):
        super().__init__();set_language(config.get('language'));self.setAcceptDrops(True)
        self.config=config;self.library=library;self.services=services
        self.colors=THEMES['studio'].copy();self.current_filter='inbox';self.active_view='inbox';self.recent_days=self.config.get('recent_days',30);self.selected=[];self.tasks=set();self.closing=False
        self.last_signature=None;self.last_revision=None;self._updating_selection=False;self._draft_ids=[];self.notes_drafts={};self._restart_requested=False;self.channels_loading=False
        self.active_tag='';self.active_tag_name='';self._tags_dirty=False;self.storage_active=False;self.ocr_indexing=False
        self.active_collection='';self.collection_buttons={};self.collection_colors={};self.collection_names={}
        self.select_mode=False
        self._network_status='';self.icon_buttons=[];self.nav_buttons={};self.view_buttons={};self.nav_icon_items=[];self.theme_cards={}
        self.discord_import_worker=None;self.discord_import_progress=None
        self.tray=None;self.tray_available=False
        self.thumbnail_pool=QThreadPool(self);self.thumbnail_pool.setMaxThreadCount(max(2,min(4,(os.cpu_count() or 2)//2)));self.thumbnail_pending=set();self.thumbnail_tasks=set();self._closing_thumbnails=False;self.thumbnail_failures=set();self.thumbnail_meta={}
        # Thumbnails only need to cover the largest card at the configured tile
        # size. Keeping them small lets the cache hold a whole library; the
        # physical size follows the screen scale so HiDPI stays sharp.
        screen=QApplication.primaryScreen()
        self.device_pixel_ratio=max(1.0,screen.devicePixelRatio() if screen else 1.0)
        width=max(THUMBNAIL_MIN_WIDTH,min(THUMBNAIL_MAX_WIDTH,int(self.config.get('tile_size',255))))
        physical_width=round(width*self.device_pixel_ratio)
        physical_height=round(width*.625*self.device_pixel_ratio)
        self.thumbnail_size=QSize(physical_width,physical_height)
        self.thumbnail_version=f'{physical_width}x{physical_height}-3'
        self.scaled_thumbnails=OrderedDict()
        self.card_font=QFont(self.font());self.card_font.setPixelSize(12);self.card_font.setWeight(QFont.Medium)
        self.card_meta_font=QFont(self.font());self.card_meta_font.setPixelSize(11)
        self.card_badge_font=QFont(self.font());self.card_badge_font.setPixelSize(12);self.card_badge_font.setBold(True)
        self.header_font=QFont(self.font());self.header_font.setPixelSize(14);self.header_font.setWeight(QFont.DemiBold)
        self.card_cell=0
        self.setWindowTitle(tr('Снимки'));self.setWindowIcon(icon());self.resize(1360,880);self.setMinimumSize(1060,700)
        if services and self.config.get('window_geometry'):
            try:self.restoreGeometry(QByteArray.fromBase64(self.config.get('window_geometry').encode()))
            except Exception:pass
        QPixmapCache.setCacheLimit(32*1024)
        self.prepare_thumbnail_cache()
        self.capture=Capture(config,library);self.capture.finished.connect(self.captured);self.capture.error.connect(self.notice);self.region_selector=None
        self.root=Backdrop(self);self.setCentralWidget(self.root);layout=QHBoxLayout(self.root);layout.setContentsMargins(16,16,24,16);layout.setSpacing(26)
        rail=QFrame();rail.setObjectName('rail');rail.setFixedWidth(70);nav=QVBoxLayout(rail);nav.setContentsMargins(10,18,10,14);nav.setSpacing(12)
        nav.addWidget(self.icon_button('camera',tr('Сохранить экран'),lambda:self.take('capture'),48,'hero'));nav.addSpacing(26)
        for key,name,g in [('gallery','Снимки','grid'),('notes','Заметки','note')]:
            b=self.icon_button(g,tr(name),lambda checked=False,k=key:self.show_page(k),48,'railButton');b.setCheckable(True);nav.addWidget(b);self.nav_buttons[key]=b
        nav.addStretch()
        b=self.icon_button('settings',tr('Настройки'),lambda:self.show_page('settings'),48,'railButton');b.setCheckable(True);self.nav_buttons['settings']=b;nav.addWidget(b)
        layout.addWidget(rail)
        self.stack=QStackedWidget();layout.addWidget(self.stack,1);self.pages={}
        self.make_gallery();self.make_notes();self.make_headset();self.make_themes();self.make_settings()
        self.rebuild_collection_buttons()
        self.network_badge.setVisible(services)
        if services:self.set_network_badge('Подключение…','busy')
        self.toast=QLabel(self.root);self.toast.setObjectName('toast');self.toast.setWordWrap(True);self.toast.setAlignment(Qt.AlignCenter);self.toast.hide()
        self.toast_effect=QGraphicsOpacityEffect(self.toast);self.toast_effect.setOpacity(0);self.toast.setGraphicsEffect(self.toast_effect)
        self.toast_timer=QTimer(self);self.toast_timer.setSingleShot(True);self.toast_timer.timeout.connect(self.hide_toast)
        self.metadata_timer=QTimer(self);self.metadata_timer.setSingleShot(True);self.metadata_timer.timeout.connect(self.flush_metadata)
        self.title_edit.textEdited.connect(self.metadata_edited);self.description.textChanged.connect(self.metadata_edited)
        self.apply_theme();self.refresh_channels();self.show_gallery('inbox');self.install_shortcuts()
        self.timer=QTimer(self);self.timer.timeout.connect(self.refresh);self.timer.start(5000)
        if services:
            self.scan_active=False;self.scan_timer=QTimer(self);self.scan_timer.timeout.connect(self.scan_folder);self.scan_timer.start(30000)
            # Files dropped into the capture folder by other tools show up right
            # away; the timer above stays as a fallback for missed events.
            self.folder_watcher=QFileSystemWatcher(self);self.watch_debounce=QTimer(self);self.watch_debounce.setSingleShot(True);self.watch_debounce.setInterval(700)
            self.folder_watcher.directoryChanged.connect(lambda _:self.watch_debounce.start());self.watch_debounce.timeout.connect(self.scan_folder);self.watch_captures()
            QTimer.singleShot(1500,self.scan_folder);self.make_tray()
            QTimer.singleShot(2800,self.start_ocr_index)
            self.network=NetworkWorker(config,library);self.network.changed.connect(self.refresh);self.network.status.connect(self.network_status)
            self.network.delivered.connect(lambda name:self.notify('Отправлено',name));self.network.start()
            self.headset=Headset(config);self.headset.status.connect(self.headset_state);self.headset.action.connect(self.notice);self.headset.start()
            self.shortcuts=Shortcuts(config);self.shortcuts.activated.connect(self.take);self.shortcuts.status.connect(self.shortcut_state)
            QTimer.singleShot(200,self.shortcuts.register)
            if config.token():QTimer.singleShot(1200,lambda:self.reload_channels(interactive=False))
        QApplication.styleHints().colorSchemeChanged.connect(lambda _:self.apply_theme() if self.config.get('theme')=='system' else None)
    def icon_button(self,name,tooltip,callback,size=38,kind='iconButton'):
        b=QToolButton();b.setObjectName(kind);b.setFixedSize(size,size);b.setIconSize(QSize(22,22));b.setToolTip(tooltip);b.setAccessibleName(tooltip);b.setCursor(Qt.PointingHandCursor)
        b.setIcon(glyph(name));b.clicked.connect(callback);self.icon_buttons.append((b,name));return b
    def apply_theme(self):
        key=ALIASES.get(self.config.get('theme'),self.config.get('theme','midnight'))
        if key=='system':key='midnight' if QApplication.styleHints().colorScheme()==Qt.ColorScheme.Dark else 'porcelain'
        self.colors=c=THEMES.get(key,THEMES['studio']).copy()
        if self.config.get('accent_override'):
            c['accent']=self.config.get('accent_override')
            color=QColor(c['accent']);luma=.2126*color.redF()+.7152*color.greenF()+.0722*color.blueF()
            c['ink']='#ffffff' if luma<.5 else '#15151b'
        c['soft']=rgba(c['accent'],46);c['wash']=rgba(c['accent'],18)
        c['accent_hover']=QColor(c['accent']).lighter(108).name();c['accent_press']=QColor(c['accent']).darker(110).name()
        c['line_soft']=rgba(c['line'],150);c['line_faint']=rgba(c['line'],95)
        c['accent_wash']=tint(c['accent'],24);c['accent_170']=tint(c['accent'],170);c['accent_90']=tint('#000000',90)
        c['line_95']=tint(c['line'],95);c['line_150']=tint(c['line'],150)
        c['card_brush']=QColor(c['card']);c['card_hover']=QColor(c['card']).lighter(107);c['thumb_bg']=QColor(c['bg'])
        c['text_brush']=QColor(c['text']);c['muted_brush']=QColor(c['muted']);c['badge_warn']=QColor('#edae7e');c['badge_ink']=QColor('#20160e')
        c['pen_ink']=QPen(QColor(c['ink']),1.8);c['pen_selected']=QPen(QColor(c['accent']),1.5)
        c['pen_hover']=QPen(c['line_150'],1);c['pen_normal']=QPen(c['line_95'],1);c['pen_ring']=QPen(c['accent_170'],1.5)
        down=self.chevron_asset(c['muted'],'down');up=self.chevron_asset(c['muted'],'up')
        combo_arrow=f'QComboBox::down-arrow {{ image:url("{down}"); width:11px; height:11px; }}' if down else ''
        spin_arrows=''
        if up:spin_arrows+=f'QSpinBox::up-arrow {{ image:url("{up}"); width:9px; height:9px; }}'
        if down:spin_arrows+=f'QSpinBox::down-arrow {{ image:url("{down}"); width:9px; height:9px; }}'
        QApplication.instance().setStyleSheet(f'''
        QWidget {{ color:{c['text']}; font-family:"Inter","Noto Sans"; font-size:14px; }}
        QMainWindow,QDialog {{ background:{c['bg']}; }}
        QFrame#rail {{ background:{c['panel']}; border:1px solid {c['line']}; border-radius:23px; }}
        QFrame#galleryNav {{ background:{c['panel']}; border:1px solid {c['line']}; border-radius:16px; }}
        QPushButton#navItem {{ background:transparent; color:{c['muted']}; border:1px solid transparent; border-radius:8px; padding:7px 40px 7px 10px; text-align:left; font-weight:500; }}
        QPushButton#navItem:hover {{ color:{c['text']}; background:{c['input']}; }}
        QPushButton#navItem:checked {{ color:{c['accent']}; background:{c['soft']}; border-color:transparent; font-weight:600; }}
        QLabel#navSection {{ color:{c['muted']}; font-size:11px; font-weight:600; padding:13px 8px 4px 8px; }}
        QComboBox#recentRange {{ background:{c['input']}; border:1px solid {c['line_soft']}; border-radius:8px; padding:5px 8px; margin:2px 8px 4px 30px; font-size:12px; }}
        QScrollArea#inspector {{ background:{c['panel']}; border:1px solid {c['line']}; border-radius:19px; }}
        QFrame#section {{ background:{c['panel']}; border:1px solid {c['line']}; border-radius:19px; }}
        QFrame#emptyIcon {{ background:{c['soft']}; border:0; border-radius:36px; }}
        QFrame#divider {{ background:{c['line']}; border:0; }}
        QLabel#title {{ font-size:30px; font-weight:600; }}
        QLabel#cardtitle {{ font-size:17px; font-weight:600; }}
        QLabel#muted {{ color:{c['muted']}; font-size:12px; }}
        QLabel#sectionhint {{ color:{c['muted']}; font-size:12px; }}
        QLabel#emptyTitle {{ font-size:19px; font-weight:600; }}
        QLabel#emptyHint {{ color:{c['muted']}; font-size:13px; }}
        QLabel#toast {{ background:{c['text']}; color:{c['bg']}; border-radius:12px; padding:12px 20px; font-weight:500; }}
        QLabel#toast[error="true"] {{ background:#c96a6a; color:#ffffff; }}
        QLabel#badge {{ background:{c['input']}; color:{c['muted']}; border:1px solid {c['line']}; border-radius:9px; padding:5px 10px; font-size:11px; font-weight:600; }}
        QLabel#badge[state="ok"] {{ background:{c['soft']}; color:{c['accent']}; border-color:{c['accent']}; }}
        QLabel#badge[state="busy"] {{ background:{c['card']}; color:{c['text']}; border-color:{c['line']}; }}
        QLabel#badge[state="warn"] {{ background:#edae7e; color:#20160e; border-color:#edae7e; }}
        QPushButton,QToolButton {{ background:{c['input']}; border:1px solid {c['line_soft']}; border-radius:11px; padding:10px 17px; }}
        QPushButton:hover,QToolButton:hover {{ background:{c['card']}; border-color:{c['line']}; }}
        QPushButton:pressed,QToolButton:pressed {{ background:{c['line']}; }}
        QPushButton:focus,QToolButton:focus {{ border-color:{c['accent']}; }}
        QPushButton:disabled {{ color:{c['muted']}; background:{c['input']}; border-color:transparent; }}
        QPushButton:checked {{ background:{c['soft']}; border-color:{c['accent']}; }}
        QPushButton#primary,QToolButton#hero {{ background:{c['accent']}; color:{c['ink']}; border-color:{c['accent']}; font-weight:600; }}
        QPushButton#primary:hover,QToolButton#hero:hover {{ background:{c['accent_hover']}; border-color:{c['accent_hover']}; }}
        QPushButton#primary:pressed,QToolButton#hero:pressed {{ background:{c['accent_press']}; border-color:{c['accent_press']}; }}
        QPushButton#primary:disabled {{ background:{c['input']}; color:{c['muted']}; border-color:transparent; }}
        QToolButton#iconButton {{ padding:0; background:transparent; border:1px solid {c['line']}; border-radius:11px; }}
        QToolButton#iconButton:hover {{ background:{c['input']}; border-color:{c['line']}; }}
        QToolButton#iconButton:pressed {{ background:{c['line']}; }}
        QToolButton#iconButton:checked {{ background:{c['soft']}; border-color:{c['accent']}; }}
        QToolButton#railButton {{ padding:0; background:transparent; border:0; border-radius:15px; }}
        QToolButton#railButton:hover {{ background:{c['input']}; }}
        QToolButton#railButton:checked {{ background:{c['soft']}; }}
        QToolButton#hero {{ padding:0; border-radius:16px; }}
        QPushButton#collectionTab {{ background:{c['input']}; color:{c['text']}; border:1px solid {c['line']}; border-radius:10px; padding:8px 14px; text-align:left; font-weight:600; }}
        QPushButton#collectionTab:hover {{ background:{c['card']}; border-color:{c['accent']}; }}
        QToolButton#shotButton {{ background:{c['accent']}; color:{c['ink']}; border:1px solid {c['accent']}; border-radius:11px; padding:9px 34px 9px 14px; font-weight:600; }}
        QToolButton#shotButton:hover {{ background:{c['accent_hover']}; border-color:{c['accent_hover']}; }}
        QToolButton#shotButton::menu-button {{ border-left:1px solid rgba(0,0,0,70); width:26px; }}
        QPushButton#filter {{ background:transparent; color:{c['muted']}; border:1px solid transparent; padding:9px 14px; border-radius:10px; }}
        QPushButton#filter:hover {{ color:{c['text']}; background:{c['input']}; }}
        QPushButton#filter:checked {{ color:{c['accent']}; background:{c['soft']}; border-color:transparent; font-weight:600; }}
        QPushButton#disclosure {{ background:transparent; border:0; padding:4px 0; font-weight:600; text-align:left; }}
        QPushButton#disclosure:hover {{ color:{c['accent']}; background:transparent; }}
        QPushButton#link {{ background:transparent; border:0; color:{c['accent']}; padding:6px 8px; }}
        QPushButton#link:hover {{ background:{c['soft']}; }}
        QPushButton#link:checked {{ background:{c['soft']}; }}
        QLineEdit,QPlainTextEdit,QComboBox,QSpinBox {{ background:{c['input']}; border:1px solid {c['line_soft']}; border-radius:10px; padding:11px 12px; selection-background-color:{c['accent']}; selection-color:{c['ink']}; }}
        QLineEdit:hover,QPlainTextEdit:hover,QComboBox:hover,QSpinBox:hover {{ border-color:{c['line']}; }}
        QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus,QSpinBox:focus {{ border-color:{c['accent']}; }}
        QLineEdit:disabled,QComboBox:disabled,QSpinBox:disabled {{ color:{c['muted']}; }}
        QTextEdit {{ background:{c['input']}; color:{c['text']}; border:1px solid {c['line_soft']}; border-radius:12px; padding:12px; selection-background-color:{c['accent']}; selection-color:{c['ink']}; }}
        QTextEdit:focus {{ border-color:{c['line']}; }}
        QToolButton#noteTool {{ padding:0; border-radius:8px; font-size:13px; font-weight:600; }}
        QToolButton#noteTool:hover {{ background:{c['card']}; }}
        QToolButton#noteTool:checked {{ background:{c['soft']}; border-color:{c['accent']}; color:{c['accent']}; }}
        QToolButton#noteMode {{ padding:4px 12px; border-radius:9px; font-size:12px; }}
        QToolButton#noteMode:checked {{ background:{c['soft']}; border-color:{c['line']}; }}
        QToolButton#noteSwatch {{ padding:0; border-radius:12px; }}
        QFrame#noteSheet {{ background:{c['panel']}; border:1px solid {c['line']}; border-radius:20px; }}
        QLineEdit#noteTitle {{ background:transparent; border:0; padding:0; font-size:30px; font-weight:600; }}
        QLineEdit#noteTitle:focus {{ border:0; }}
        QLineEdit#noteTags {{ background:transparent; border:0; padding:0; color:{c['muted']}; font-size:13px; }}
        QLineEdit#noteTags:focus {{ border:0; }}
        QTextEdit#noteBody {{ background:transparent; border:0; padding:0; }}
        QTextEdit#noteBody:focus {{ border:0; }}
        QPushButton#noteChip {{ background:{c['input']}; color:{c['muted']}; border:1px solid transparent; border-radius:14px; padding:6px 14px; font-size:12px; }}
        QPushButton#noteChip:hover {{ color:{c['text']}; background:{c['card']}; }}
        QPushButton#noteChip:checked {{ color:{c['accent']}; background:{c['soft']}; border-color:{c['accent']}; font-weight:600; }}
        QListWidget#noteGrid {{ background:transparent; border:0; outline:0; }}
        QListWidget#noteGrid::item {{ background:transparent; border:0; }}
        QComboBox {{ padding-right:32px; }}
        QComboBox::drop-down {{ border:0; width:30px; }}
        {combo_arrow}
        QComboBox QAbstractItemView,QMenu {{ background:{c['panel']}; color:{c['text']}; border:1px solid {c['line']}; padding:6px; selection-background-color:{c['input']}; }}
        QComboBox QAbstractItemView::item {{ padding:8px 10px; min-height:20px; }}
        QMenu::item {{ padding:9px 22px; border-radius:7px; }} QMenu::item:selected {{ background:{c['input']}; }}
        QMenu::separator {{ height:1px; background:{c['line']}; margin:6px 10px; }}
        QSpinBox {{ padding-right:28px; }}
        QSpinBox::up-button {{ subcontrol-origin:border; subcontrol-position:top right; width:24px; height:18px; border:0; background:transparent; margin:2px 2px 0 0; }}
        QSpinBox::down-button {{ subcontrol-origin:border; subcontrol-position:bottom right; width:24px; height:18px; border:0; background:transparent; margin:0 2px 2px 0; }}
        QSpinBox::up-button:hover,QSpinBox::down-button:hover {{ background:{c['card']}; border-radius:6px; }}
        {spin_arrows}
        QListWidget {{ background:transparent; border:0; outline:0; }}
        QListWidget::item {{ padding:6px 8px; border-radius:7px; }}
        QListWidget::item:hover {{ background:{c['input']}; }}
        QListWidget::item:selected {{ background:{c['soft']}; color:{c['text']}; }}
        QScrollArea {{ background:transparent; border:0; }} QScrollArea>QWidget>QWidget {{ background:transparent; }}
        QScrollBar:vertical {{ width:6px; background:transparent; margin:3px 0; }}
        QScrollBar::handle:vertical {{ background:{c['line']}; border-radius:3px; min-height:32px; }}
        QScrollBar::handle:vertical:hover {{ background:{c['muted']}; }}
        QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{ height:0; }} QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {{ background:transparent; }}
        QScrollBar:horizontal {{ height:6px; background:transparent; margin:0 3px; }}
        QScrollBar::handle:horizontal {{ background:{c['line']}; border-radius:3px; min-width:32px; }}
        QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {{ width:0; }} QScrollBar::add-page:horizontal,QScrollBar::sub-page:horizontal {{ background:transparent; }}
        QToolTip {{ background:{c['panel']}; color:{c['text']}; border:1px solid {c['line']}; border-radius:6px; padding:7px; }}
        QSlider::groove:horizontal {{ height:3px; background:{c['line']}; border-radius:1px; }} QSlider::handle:horizontal {{ width:12px; margin:-5px 0; border-radius:6px; background:{c['accent']}; }}
        QDialogButtonBox QPushButton {{ min-width:94px; }}
        ''')
        self.card_star=glyph('star',c['accent'],16).pixmap(QSize(16,16))
        if getattr(self,'capture_button',None):self.capture_button.setIcon(glyph('camera',c['ink'],18))
        for b,name in self.icon_buttons:
            b.setIcon(glyph(name,c['ink'] if b.objectName()=='hero' else c['accent'] if b.isChecked() else c['muted']))
        if getattr(self,'search_clear',None):self.search_clear.setIcon(glyph('close',c['muted']))
        if getattr(self,'tags_icon',None):self.tags_icon.setIcon(glyph('tag',c['muted']))
        for theme,card in self.theme_cards.items():card.setChecked(theme==key);card.update()
        self.setWindowIcon(icon())
        if getattr(self,'tray',None):self.tray.setIcon(icon())
        if getattr(self,'empty',None):self.empty.refresh_icon()
        if getattr(self,'drop_overlay',None):self.drop_overlay.restyle(c)
        if getattr(self,'notes_page',None):self.notes_page.apply_theme(c)
        self.root.update();self.grid.viewport().update()
    def chevron_asset(self,color,direction):
        directory=self.config.root/'cache'/'ui'
        try:directory.mkdir(parents=True,exist_ok=True)
        except OSError:return ''
        path=directory/f'chevron-{direction}.svg'
        points='M4 6l4 4 4-4' if direction=='down' else 'M4 10l4-4 4 4'
        text=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="{points}"/></svg>'
        try:
            if not path.exists() or path.read_text(encoding='utf-8')!=text:path.write_text(text,encoding='utf-8')
            return str(path)
        except OSError:return ''
    def prepare_thumbnail_cache(self):
        """Drop thumbnails from an older size/format so they are regenerated."""
        try:
            if self.library.meta('thumbnail_cache_version')==self.thumbnail_version:return
            directory=self.config.root/'cache'/'thumbnails'
            if directory.is_dir():
                for path in directory.iterdir():
                    if path.is_file():path.unlink(missing_ok=True)
            self.library.set_meta('thumbnail_cache_version',self.thumbnail_version)
        except OSError:pass
    def card_size(self):
        width=max(220,self.grid.viewport().width()-8);minimum=self.config.get('tile_size',255)
        cell=width//max(1,width//minimum)
        return QSize(cell,int((cell-24)*.625)+58)
    def day_key(self,created):
        return time.strftime('%Y-%m-%d',time.localtime(created))
    def day_label(self,created):
        date=QDateTime.fromSecsSinceEpoch(int(created)).date()
        locale=QLocale(QLocale.Russian if get_language()=='ru' else QLocale.English)
        text=locale.toString(date,'d MMMM yyyy')
        today=QDate.currentDate()
        if date==today:return tr('Сегодня')+' · '+text
        if date==today.addDays(-1):return tr('Вчера')+' · '+text
        return text
    def update_sort_button(self):
        newest=self.config.get('sort_order','newest')=='newest'
        self.sort_button.setText(tr('Сначала новые') if newest else tr('Сначала старые'))
        self.sort_button.setToolTip(tr('Сортировка: новые сверху') if newest else tr('Сортировка: старые сверху'))
    def toggle_sort(self):
        value='oldest' if self.config.get('sort_order','newest')=='newest' else 'newest'
        self.config.save(sort_order=value);self.update_sort_button();self.last_rendered_filter=None;self.refresh(force=True)
    def update_group_button(self):
        active=bool(self.config.get('group_by_day',True));self.group_button.setChecked(active)
        self.group_button.setToolTip(tr('Группировать снимки по дням') if active else tr('Показывать снимки без группировки'))
    def toggle_group(self):
        value=not bool(self.config.get('group_by_day',True))
        self.config.save(group_by_day=value);self.update_group_button();self.last_rendered_filter=None;self.refresh(force=True)
    def update_tag_button(self):
        tag=self.active_tag_name or self.active_tag
        self.tag_button.setText(('#'+tag) if tag else tr('Теги'))
        self.tag_button.setToolTip(trf('Фильтр: #{tag}',tag=tag) if tag else tr('Фильтр по тегам'))
        self.tag_button.setChecked(bool(tag))
    def show_tag_menu(self):
        menu=QMenu(self);all_action=menu.addAction(tr('Все теги'));all_action.setCheckable(True);all_action.setChecked(not self.active_tag)
        tags=self.library.tags();actions={}
        if tags:menu.addSeparator()
        for tag in tags:
            action=menu.addAction(f"#{tag['name']}  {tag['count']}");action.setCheckable(True);action.setChecked(tag['key']==self.active_tag);actions[action]=tag['key']
        menu.addSeparator();manage=menu.addAction(tr('Управление тегами…'))
        chosen=menu.exec(self.tag_button.mapToGlobal(QPoint(0,self.tag_button.height()+4)))
        if chosen is all_action:self.set_tag_filter('')
        elif chosen is manage:self.manage_library_tags()
        elif chosen in actions:self.set_tag_filter(actions[chosen])
        self.update_tag_button()
    def set_tag_filter(self,key):
        key=str(key or '').casefold();name=self.active_tag_name
        tags=self.library.tags()
        match=next((tag for tag in tags if tag['key']==key),None)
        if key and match is None:key='';name=''
        elif match is not None:name=match['name']
        else:name=''
        if key==self.active_tag and name==self.active_tag_name:return
        self.active_tag=key;self.active_tag_name=name;self.update_tag_button();self.last_rendered_filter=None;self.refresh(force=True)
    def _nav_button(self,key,label,icon=None,count=0,color=None):
        b=NavItem(self);b.setObjectName('navItem');b.setCheckable(True);b.setCursor(Qt.PointingHandCursor)
        b.set_entry(label,count)
        if color:
            b.setIcon(dot_icon(color,9));b.setIconSize(QSize(11,11))
        elif icon:
            b.setIcon(glyph(icon,self.colors['muted'],16));b.setIconSize(QSize(16,16));self.nav_icon_items.append((b,icon))
        b.clicked.connect(lambda checked=False,k=key:self.set_view(k))
        self.view_buttons[key]=b
        return b
    def _make_gallery_nav(self):
        frame=QFrame();frame.setObjectName('galleryNav');frame.setFixedWidth(214)
        outer=QVBoxLayout(frame);outer.setContentsMargins(10,12,10,12);outer.setSpacing(0)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.NoFrame);scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner=QWidget();layout=QVBoxLayout(inner);layout.setContentsMargins(0,0,8,0);layout.setSpacing(2)
        layout.addWidget(label(tr('Библиотека'),'navSection'))
        layout.addWidget(self._nav_button('recent',tr('Недавние'),'clock'))
        self.recent_range=QComboBox();self.recent_range.setObjectName('recentRange')
        for title,days in [('За неделю',7),('За месяц',30),('За 6 месяцев',180),('За год',365)]:self.recent_range.addItem(tr(title),days)
        self.recent_range.setCurrentIndex(max(0,self.recent_range.findData(self.recent_days)))
        self.recent_range.currentIndexChanged.connect(self.recent_range_changed)
        layout.addWidget(self.recent_range)
        for key,title,icon in [('all','Все фото','grid'),('unsorted','Несортированные','folder'),('favorites','Избранное','star'),('trash','Корзина','trash')]:
            layout.addWidget(self._nav_button(key,tr(title),icon))
        layout.addWidget(label('Discord','navSection'))
        for key,title,icon in [('inbox','Новые','inbox'),('queue','В очереди','refresh'),('archive','Архив','storage')]:
            layout.addWidget(self._nav_button(key,tr(title),icon))
        head=QHBoxLayout();head.setContentsMargins(0,0,4,0);head.setSpacing(4);head.addWidget(label(tr('Коллекции'),'navSection'),1,Qt.AlignBottom)
        self.collection_add=self.icon_button('plus',tr('Новая коллекция'),lambda:self.add_collection_dialog(),26);head.addWidget(self.collection_add)
        self.collection_manage=self.icon_button('edit',tr('Управление коллекциями'),self.manage_collections,26);head.addWidget(self.collection_manage)
        layout.addLayout(head)
        self.collection_list_layout=QVBoxLayout();self.collection_list_layout.setContentsMargins(0,0,0,0);self.collection_list_layout.setSpacing(2);layout.addLayout(self.collection_list_layout)
        layout.addStretch()
        self.nav_scroll=scroll;scroll.setWidget(inner);outer.addWidget(scroll)
        return frame
    def recent_range_changed(self,*args):
        days=int(self.recent_range.currentData() or 30)
        if days not in (7,30,180,365): days=30
        self.recent_days=days;self.config.save(recent_days=days)
        if getattr(self,'active_view','')!='recent':self.set_view('recent')
        else:self.refresh(force=True)
    def rebuild_collection_buttons(self):
        if not hasattr(self,'collection_list_layout'):return
        while self.collection_list_layout.count():
            item=self.collection_list_layout.takeAt(0);widget=item.widget()
            if widget:widget.deleteLater()
        for key in [key for key in self.view_buttons if key.startswith('collection:')]:del self.view_buttons[key]
        self.collection_buttons={}
        collections=self.library.collections()
        self.collection_colors={collection['id']:collection['color'] for collection in collections}
        self.collection_names={collection['id']:collection['name'] for collection in collections}
        for collection in collections:
            key='collection:'+collection['id']
            b=self._nav_button(key,collection['name'],count=collection['count'],color=collection['color'])
            self.collection_buttons[key]=b;self.collection_list_layout.addWidget(b)
        self.update_view_buttons()
    def update_collection_numbers(self):
        if not hasattr(self,'collection_buttons'):return
        collections=self.library.collections()
        keys={f'collection:{c["id"]}' for c in collections}
        if {key for key in self.view_buttons if key.startswith('collection:')}!=keys:
            self.rebuild_collection_buttons();return
        self.collection_colors={collection['id']:collection['color'] for collection in collections}
        self.collection_names={collection['id']:collection['name'] for collection in collections}
        for collection in collections:
            b=self.collection_buttons.get('collection:'+collection['id'])
            if b:b.set_entry(collection['name'],collection['count'])
        self.update_view_buttons()
    def update_view_buttons(self):
        counts=self.library.counts();total=sum(value for key,value in counts.items() if key!='trash')
        values={
            'all':total,'unsorted':self.library.uncategorized_count(),'favorites':self.library.favorite_count(),
            'trash':counts.get('trash',0),'inbox':counts.get('inbox',0),
            'queue':sum(counts.get(s,0) for s in ['queued','sending','failed','uncertain']),
            'archive':counts.get('sent',0)+counts.get('archived',0),'recent':self.library.recent_count(self.recent_days),
        }
        labels={'recent':'Недавние','all':'Все фото','unsorted':'Несортированные','favorites':'Избранное','trash':'Корзина','inbox':'Новые','queue':'В очереди','archive':'Архив'}
        for key,title in labels.items():
            b=self.view_buttons.get(key)
            if b:
                b.set_entry(tr(title),values.get(key,0))
        for key,b in self.view_buttons.items():b.setChecked(key==self.active_view)
        if getattr(self,'nav_scroll',None):QTimer.singleShot(0,self.reveal_active_view)
        if hasattr(self,'view_heading'):
            if self.active_view=='recent':title=f"{tr('Недавние')} · {self.recent_range.currentText()}"
            elif self.active_view=='unsorted':title=tr('Несортированные')
            elif self.active_view.startswith('collection:'):
                title=self.collection_names.get(self.active_view.split(':',1)[1],tr('Все фото'))
            else:title=tr(labels.get(self.active_view,self.active_view))
            self.view_heading.setText(title)
    def reveal_active_view(self):
        """Scroll the sidebar so the highlighted view is never hidden below the fold."""
        b=self.view_buttons.get(self.active_view)
        try:
            if b is not None and b.isVisible():self.nav_scroll.ensureWidgetVisible(b,0,24)
        except RuntimeError:pass
    def update_collection_button_states(self):
        self.update_view_buttons()
    def active_collection_name(self):
        if self.active_collection=='__none__':return tr('Без коллекции')
        collection=next((c for c in self.library.collections() if c['id']==self.active_collection),None)
        return collection['name'] if collection else ''
    def toggle_select_mode(self,checked=None):
        if checked is None:checked=not self.select_mode
        self.select_mode=bool(checked);self.select_button.setChecked(self.select_mode)
        if not self.select_mode:self.grid.clearSelection()
        self.grid.viewport().update();self.selection_changed()
    def select_all_photos(self):
        if not self.select_mode:
            self.select_mode=True;self.select_button.setChecked(True)
        for index in range(self.grid.count()):
            item=self.grid.item(index)
            if item.data(Qt.UserRole):item.setSelected(True)
        self.grid.viewport().update();self.selection_changed()
    def favorite_selected(self):
        rows=[self.library.get(item_id) for item_id in self.selected]
        rows=[row for row in rows if row]
        if not rows:return
        value=0 if all(row.get('favorite') for row in rows) else 1
        for row in rows:self.library.update(row['id'],favorite=value)
        self.refresh(force=True)
    def move_selected_menu(self):
        if not self.selected:return
        menu=QMenu(self);none_action=menu.addAction(tr('Без коллекции'));menu.addSeparator();actions={}
        for collection in self.library.collections():
            action=menu.addAction(collection['name']);actions[action]=collection['id']
        menu.addSeparator();new_action=menu.addAction(tr('Новая коллекция…'))
        chosen=menu.exec(self.multi_move.mapToGlobal(QPoint(0,self.multi_move.height()+4)))
        if chosen is none_action:self.move_selected_to_collection('')
        elif chosen is new_action:
            collection_id=self.add_collection_dialog(select=False)
            if collection_id:
                self.move_selected_to_collection(collection_id);self.show_collection(collection_id)
        elif chosen in actions:self.move_selected_to_collection(actions[chosen])
    def show_collection(self,collection_id):
        collection_id=str(collection_id or '')
        if collection_id=='__none__':return self.set_view('unsorted')
        if not collection_id:return self.set_view('all')
        if not any(c['id']==collection_id for c in self.library.collections()):return self.set_view('all')
        self.set_view('collection:'+collection_id)
    def move_selected_to_collection(self,collection_id):
        if not self.selected:return
        try:self.library.set_collection(self.selected,collection_id)
        except ValueError as error:return self.notice(str(error),error=True)
        self.last_rendered_filter=None;self.refresh(force=True);self.rebuild_collection_buttons()
    def add_collection_dialog(self,select=True):
        dialog=QDialog(self);dialog.setWindowTitle(tr('Новая коллекция'));dialog.setWindowIcon(self.windowIcon());dialog.resize(440,230)
        outer=QVBoxLayout(dialog);outer.setContentsMargins(22,20,22,18);outer.setSpacing(14)
        name=QLineEdit();name.setPlaceholderText(tr('Название коллекции'));name.setMaxLength(48);outer.addWidget(name)
        color_label=label(tr('Цвет'),'muted');outer.addWidget(color_label)
        colors=QHBoxLayout();colors.setSpacing(8);chosen=[COLLECTION_COLORS[0]];swatches=[];created=[None]
        def choose(color,button):
            chosen[0]=color
            for other in swatches:other.setChecked(other is button)
        for color in COLLECTION_COLORS:
            swatch=QToolButton();swatch.setObjectName('iconButton');swatch.setFixedSize(32,32);swatch.setIcon(dot_icon(color,12));swatch.setIconSize(QSize(16,16));swatch.setCheckable(True);swatch.setToolTip(color)
            swatch.clicked.connect(lambda checked=False,c=color,b=swatch:choose(c,b));colors.addWidget(swatch);swatches.append(swatch)
        swatches[0].setChecked(True);outer.addLayout(colors);outer.addStretch()
        buttons=QHBoxLayout();buttons.addStretch();buttons.addWidget(button(tr('Отмена'),dialog.reject))
        def create():
            try:collection_id=self.library.add_collection(name.text(),chosen[0])
            except ValueError as error:return QMessageBox.warning(dialog,tr('Коллекции'),str(error))
            created[0]=collection_id;dialog.accept()
        create_button=button(tr('Создать'),create,True);buttons.addWidget(create_button);outer.addLayout(buttons)
        name.returnPressed.connect(create);dialog.exec()
        if created[0]:
            self.rebuild_collection_buttons()
            if select:self.show_collection(created[0])
        return created[0]
    def manage_collections(self):
        dialog=QDialog(self);dialog.setWindowTitle(tr('Коллекции'));dialog.setWindowIcon(self.windowIcon());dialog.resize(560,540)
        outer=QVBoxLayout(dialog);outer.setContentsMargins(22,20,22,18);outer.setSpacing(14)
        hint=label(tr('Создавай коллекции, меняй цвет и порядок работы с фото.'),'sectionhint');outer.addWidget(hint)
        name_row=QHBoxLayout();name_row.setSpacing(8)
        name=QLineEdit();name.setPlaceholderText(tr('Название новой коллекции'));name.setMaxLength(48);name_row.addWidget(name,1)
        outer.addLayout(name_row)
        chosen=[COLLECTION_COLORS[0]];swatches=[]
        def choose(color,button):
            chosen[0]=color
            for other in swatches:other.setChecked(other is button)
        color_row=QHBoxLayout();color_row.setSpacing(6)
        for color in COLLECTION_COLORS:
            swatch=QToolButton();swatch.setObjectName('iconButton');swatch.setFixedSize(28,28);swatch.setIcon(dot_icon(color,11));swatch.setIconSize(QSize(14,14));swatch.setCheckable(True);swatch.setToolTip(color)
            swatch.clicked.connect(lambda checked=False,c=color,b=swatch:choose(c,b));color_row.addWidget(swatch);swatches.append(swatch)
        color_row.addStretch();swatches[0].setChecked(True);outer.addLayout(color_row)
        listing=QListWidget();listing.setMinimumHeight(260);outer.addWidget(listing,1)
        def refresh():
            listing.clear()
            for collection in self.library.collections():
                item=QListWidgetItem(dot_icon(collection['color'],10),f"{collection['name']}    {collection['count']}")
                item.setData(Qt.UserRole,collection['id']);listing.addItem(item)
        def create():
            try:collection_id=self.library.add_collection(name.text(),chosen[0])
            except ValueError as error:return QMessageBox.warning(dialog,tr('Коллекции'),str(error))
            name.clear();refresh();self.rebuild_collection_buttons()
            for row in range(listing.count()):
                if listing.item(row).data(Qt.UserRole)==collection_id:listing.setCurrentRow(row);break
        def selected_id():
            item=listing.currentItem();return item.data(Qt.UserRole) if item else ''
        def rename():
            collection_id=selected_id()
            if not collection_id:return
            collection=next((c for c in self.library.collections() if c['id']==collection_id),None)
            if not collection:return
            text,ok=QInputDialog.getText(dialog,tr('Переименовать коллекцию'),tr('Новое название'),QLineEdit.Normal,collection['name'])
            if not ok:return
            try:self.library.rename_collection(collection_id,text)
            except ValueError as error:return QMessageBox.warning(dialog,tr('Коллекции'),str(error))
            refresh();self.rebuild_collection_buttons();self.refresh(force=True)
        def remove():
            collection_id=selected_id()
            if not collection_id:return
            collection=next((c for c in self.library.collections() if c['id']==collection_id),None)
            if not collection:return
            box=QMessageBox(dialog);box.setIcon(QMessageBox.Warning);box.setWindowTitle(tr('Удалить коллекцию'))
            box.setText(trf('Удалить коллекцию «{name}»?',name=collection['name']));box.setInformativeText(tr('Снимки останутся в «Без коллекции».'))
            delete=box.addButton(tr('Удалить'),QMessageBox.DestructiveRole);cancel=box.addButton(tr('Отмена'),QMessageBox.RejectRole);box.setDefaultButton(cancel);box.exec()
            if box.clickedButton() is not delete:return
            self.library.delete_collection(collection_id)
            if self.active_collection==collection_id:self.active_collection=''
            refresh();self.rebuild_collection_buttons();self.refresh(force=True)
        def open_selected():
            collection_id=selected_id()
            if collection_id:
                self.show_collection(collection_id);dialog.accept()
        listing.itemDoubleClicked.connect(lambda item:open_selected())
        add_button=button(tr('Добавить'),create,True);name_row.addWidget(add_button);name.returnPressed.connect(create)
        buttons=QHBoxLayout();buttons.addWidget(button(tr('Открыть'),open_selected));buttons.addStretch();buttons.addWidget(button(tr('Переименовать…'),rename));buttons.addWidget(button(tr('Удалить'),remove));buttons.addWidget(button(tr('Закрыть'),dialog.accept));outer.addLayout(buttons)
        refresh();dialog.exec();self.rebuild_collection_buttons();self.refresh(force=True)
    def collection_menu(self,collection_id,global_pos):
        if collection_id in ('','__none__'):return
        collection=next((c for c in self.library.collections() if c['id']==collection_id),None)
        if not collection:return
        menu=QMenu(self);rename=menu.addAction(tr('Переименовать…'));remove=menu.addAction(tr('Удалить коллекцию'))
        chosen=menu.exec(global_pos)
        if chosen is rename:
            text,ok=QInputDialog.getText(self,tr('Переименовать коллекцию'),tr('Новое название'),QLineEdit.Normal,collection['name'])
            if not ok:return
            try:result=self.library.rename_collection(collection_id,text)
            except ValueError as error:return self.notice(str(error),error=True)
            if result is None:return self.notice('Коллекция не найдена.',error=True)
            self.rebuild_collection_buttons();self.refresh(force=True)
        elif chosen is remove:
            box=QMessageBox(self);box.setIcon(QMessageBox.Warning);box.setWindowTitle(tr('Удалить коллекцию'))
            box.setText(trf('Удалить коллекцию «{name}»?',name=collection['name']))
            box.setInformativeText(tr('Снимки останутся в «Без коллекции».'))
            delete=box.addButton(tr('Удалить'),QMessageBox.DestructiveRole);cancel=box.addButton(tr('Отмена'),QMessageBox.RejectRole);box.setDefaultButton(cancel);box.exec()
            if box.clickedButton() is not delete:return
            self.library.delete_collection(collection_id)
            if self.active_collection==collection_id:self.active_collection=''
            self.rebuild_collection_buttons();self.last_rendered_filter=None;self.refresh(force=True)
    def tags_edited(self,text):
        if not self._updating_selection and len(self.selected)==1:
            self._tags_dirty=True
    def commit_tags(self):
        if not getattr(self,'tags_edit',None) or self._updating_selection or not self._tags_dirty or len(self.selected)!=1:
            return False
        self._tags_dirty=False
        try:
            names=clean_tag_names(self.tags_edit.text())
            self.library.set_tags(self.selected[0],names)
        except ValueError as error:
            self._tags_dirty=True
            self.notice(str(error),error=True)
            return False
        return True
    def save_tags(self):
        if self.commit_tags():
            self.last_rendered_filter=None;self.refresh(force=True);self.update_tag_button()
    def flush_tags(self):
        self.commit_tags()
    def manage_tags(self):
        rows=[row for row in (self.library.get(item_id) for item_id in self.selected) if row]
        if not rows:return self.notice('Сначала выбери снимки.')
        dialog=QDialog(self);dialog.setWindowTitle(tr('Теги выбранных снимков'));dialog.setWindowIcon(self.windowIcon());dialog.resize(520,460)
        outer=QVBoxLayout(dialog);outer.setContentsMargins(22,20,22,18);outer.setSpacing(12)
        hint=trf('Отмеченные теги будут применены ко всем выбранным снимкам: {count}. Снятые — удалены с них.',count=len(rows)) if len(rows)>1 else tr('Измени набор тегов этого снимка.')
        outer.addWidget(label(hint,'muted'))
        tag_list=QListWidget();tag_list.setMinimumHeight(220)
        present={}
        for row in rows:
            for name in row.get('tags',[]):
                key=name.casefold();present[key]=present.get(key,0)+1
        for tag in self.library.tags():
            count=present.get(tag['key'],0)
            item=QListWidgetItem(f"#{tag['name']}  ·  {count}/{len(rows)}")
            item.setData(Qt.UserRole,tag['name']);item.setFlags(item.flags()|Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if count else Qt.Unchecked)
            item.setToolTip(trf('На снимках: {count}',count=count));tag_list.addItem(item)
        outer.addWidget(tag_list,1)
        new_tags=QLineEdit();new_tags.setPlaceholderText(tr('Новые теги через запятую'));new_tags.setClearButtonEnabled(True);outer.addWidget(new_tags)
        buttons=QHBoxLayout();buttons.addStretch()
        cancel=button(tr('Отмена'),dialog.reject);buttons.addWidget(cancel)
        apply_button=button(tr('Применить'),None,True);buttons.addWidget(apply_button);outer.addLayout(buttons)
        def apply_changes():
            names=[]
            for i in range(tag_list.count()):
                item=tag_list.item(i)
                if item.checkState()!=Qt.Unchecked:names.append(item.data(Qt.UserRole))
            try:
                names=clean_tag_names(names+[new_tags.text()])
            except ValueError as error:
                return self.notice(str(error),error=True)
            changed=self.library.set_tags_many([row['id'] for row in rows],names)
            dialog.accept();self.last_rendered_filter=None;self.refresh(force=True);self.update_tag_button()
            self.notice(trf('Теги обновлены: {count}.',count=changed))
        apply_button.clicked.connect(apply_changes);new_tags.returnPressed.connect(apply_changes)
        dialog.exec()
    def manage_library_tags(self):
        dialog=QDialog(self);dialog.setWindowTitle(tr('Управление тегами'));dialog.setWindowIcon(self.windowIcon());dialog.resize(520,460)
        outer=QVBoxLayout(dialog);outer.setContentsMargins(22,20,22,18);outer.setSpacing(12)
        outer.addWidget(label(tr('Переименуй тег, объедини его с существующим или удали со всех снимков.'),'muted'))
        tag_list=QListWidget();tag_list.setMinimumHeight(250);outer.addWidget(tag_list,1)
        buttons=QHBoxLayout();buttons.setSpacing(8)
        rename=button(tr('Переименовать…'),None);buttons.addWidget(rename)
        remove=button(tr('Удалить тег'),None);buttons.addWidget(remove);buttons.addStretch()
        close=button(tr('Закрыть'),dialog.reject,True);buttons.addWidget(close);outer.addLayout(buttons)
        def reload():
            tag_list.clear()
            for tag in self.library.tags():
                item=QListWidgetItem(f"#{tag['name']}  ·  {tag['count']}")
                item.setData(Qt.UserRole,tag['key']);item.setData(Qt.UserRole+1,tag['name']);tag_list.addItem(item)
            rename.setEnabled(tag_list.count()>0);remove.setEnabled(tag_list.count()>0)
            if tag_list.count():tag_list.setCurrentRow(0)
        def current():
            item=tag_list.currentItem()
            if item is None:return None,None
            return item.data(Qt.UserRole),item.data(Qt.UserRole+1)
        def clear_active(key):
            if self.active_tag==key:
                self.active_tag='';self.active_tag_name='';self.update_tag_button()
        def do_rename():
            key,name=current()
            if key is None:return
            text,ok=QInputDialog.getText(dialog,tr('Переименовать тег'),tr('Новое имя тега'),QLineEdit.Normal,name)
            if not ok:return
            try:result=self.library.rename_tag(key,text)
            except ValueError as error:return self.notice(str(error),error=True)
            if result is None:return self.notice('Тег не найден.',error=True)
            if self.active_tag==key:
                self.active_tag=result.casefold();self.active_tag_name=result;self.update_tag_button()
            reload();self.last_rendered_filter=None;self.refresh(force=True);self.update_tag_button()
        def do_remove():
            key,name=current()
            if key is None:return
            box=QMessageBox(dialog);box.setIcon(QMessageBox.Warning);box.setWindowTitle(tr('Удалить тег'))
            box.setText(trf('Удалить тег «{tag}» со всех снимков?',tag=name));box.setInformativeText(tr('Сами снимки останутся на месте.'))
            delete=box.addButton(tr('Удалить'),QMessageBox.DestructiveRole);cancel=box.addButton(tr('Отмена'),QMessageBox.RejectRole);box.setDefaultButton(cancel);box.exec()
            if box.clickedButton() is not delete:return
            self.library.delete_tag(key);clear_active(key);reload();self.last_rendered_filter=None;self.refresh(force=True);self.update_tag_button()
        rename.clicked.connect(do_rename);remove.clicked.connect(do_remove);tag_list.itemDoubleClicked.connect(lambda _:do_rename());reload();dialog.exec()
    def layout_cards(self):
        cell=self.card_size().width()
        if cell!=self.card_cell:
            self.card_cell=cell;self.grid.doItemsLayout()
            selected=self.grid.selectedItems()
            if selected:self.grid.scrollToItem(selected[-1],QAbstractItemView.EnsureVisible)
    def card_pixmap(self,pix,size):
        dpr=pix.devicePixelRatio() or 1
        physical=QSize(round(size.width()*dpr),round(size.height()*dpr))
        key=(pix.cacheKey(),physical.width(),physical.height())
        cached=self.scaled_thumbnails.get(key)
        if cached is not None:
            self.scaled_thumbnails.move_to_end(key);return cached
        scaled=pix.scaled(cover_size(pix.size(),physical),Qt.IgnoreAspectRatio,Qt.SmoothTransformation)
        visible=scaled.size().boundedTo(physical)
        rounded=QPixmap(visible);rounded.setDevicePixelRatio(dpr);rounded.fill(Qt.transparent)
        painter=QPainter(rounded);painter.setRenderHint(QPainter.Antialiasing)
        path=QPainterPath();path.addRoundedRect(QRectF(0,0,visible.width()/dpr,visible.height()/dpr),10,10)
        offset=QPoint((scaled.width()-visible.width())//2,(scaled.height()-visible.height())//2)
        painter.setClipPath(path);painter.drawPixmap(QPoint(0,0),scaled,QRect(offset,visible));painter.end()
        scaled=rounded
        self.scaled_thumbnails[key]=scaled
        while len(self.scaled_thumbnails)>48:self.scaled_thumbnails.popitem(last=False)
        return scaled
    def fit_pixmap(self,pix,size):
        dpr=pix.devicePixelRatio() or 1
        physical=QSize(round(size.width()*dpr),round(size.height()*dpr))
        scaled=pix.scaled(physical,Qt.KeepAspectRatio,Qt.SmoothTransformation)
        scaled.setDevicePixelRatio(dpr)
        return scaled
    def thumbnail(self,path):
        import hashlib
        now=time.monotonic()
        meta=self.thumbnail_meta.get(path)
        # Trust the last stat for a couple of seconds: card paints can ask for
        # the same file dozens of times while scrolling.
        if meta and now-meta[3]<2:
            key,target=meta[1],meta[2]
        else:
            try:st=os.stat(path)
            except OSError:return QPixmap()
            stamp=(st.st_mtime_ns,st.st_size)
            if meta and meta[0]==stamp:
                key,target=meta[1],meta[2]
            else:
                key=path+str(stamp[0])+str(stamp[1])
                directory=self.config.root/'cache'/'thumbnails'
                digest=hashlib.sha256((key+self.thumbnail_version).encode()).hexdigest()
                target=directory/(digest+'.png')
            self.thumbnail_meta[path]=(stamp,key,target,now)
        cached=QPixmapCache.find(key)
        if cached:return cached
        if target.exists():
            pix=QPixmap(str(target))
            if not pix.isNull():
                pix.setDevicePixelRatio(self.device_pixel_ratio);QPixmapCache.insert(key,pix);return pix
        if key in self.thumbnail_pending or key in self.thumbnail_failures or self._closing_thumbnails:return QPixmap()
        self.thumbnail_pending.add(key)
        def load():
            reader=QImageReader(path);reader.setAutoTransform(True);size=reader.size()
            if size.isValid():reader.setScaledSize(cover_size(size,self.thumbnail_size))
            image=reader.read()
            if not image.isNull():
                try:
                    target.parent.mkdir(parents=True,exist_ok=True,mode=0o700);temp=target.with_suffix('.tmp')
                    if image.save(str(temp),'PNG'):temp.replace(target)
                except OSError:pass
            return image
        task=Task(load);self.thumbnail_tasks.add(task)
        def ready(image):
            self.thumbnail_pending.discard(key);self.thumbnail_tasks.discard(task)
            if image.isNull():self.thumbnail_failures.add(key)
            if self._closing_thumbnails or not self.isVisible():return
            if not image.isNull():
                pix=QPixmap.fromImage(image);pix.setDevicePixelRatio(self.device_pixel_ratio);QPixmapCache.insert(key,pix)
            self.grid.viewport().update()
            if self.selected and self.library.get(self.selected[0])['path']==path:
                loaded=QPixmap.fromImage(image);loaded.setDevicePixelRatio(self.device_pixel_ratio)
                self.preview.setPixmap(self.fit_pixmap(loaded,self.preview.size()))
        def failed(_):self.thumbnail_pending.discard(key);self.thumbnail_tasks.discard(task);self.thumbnail_failures.add(key)
        task.signals.result.connect(ready);task.signals.error.connect(failed);self.thumbnail_pool.start(task)
        return QPixmap()
    def add_page(self,key,page):self.pages[key]=self.stack.addWidget(page)
    def make_gallery(self):
        page=QWidget();v=QVBoxLayout(page);v.setContentsMargins(0,10,0,0);v.setSpacing(20)
        header=QHBoxLayout();header.addWidget(label(tr('Снимки'),'title'))
        self.network_badge=label(tr('Подключение…'),'badge');self.network_badge.setObjectName('badge');header.addWidget(self.network_badge,0,Qt.AlignVCenter)
        header.addStretch()
        self.select_button=self.icon_button('check',tr('Выбрать несколько'),self.toggle_select_mode);self.select_button.setCheckable(True);header.addWidget(self.select_button)
        self.reload_button=self.icon_button('refresh',tr('Обновить библиотеку'),self.refresh_library);header.addWidget(self.reload_button)
        self.storage_button=self.icon_button('storage',tr('Хранилище и дубликаты'),self.show_storage);header.addWidget(self.storage_button)
        header.addWidget(self.icon_button('folder',tr('Открыть папку'),lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.config.captures)))))
        self.capture_menu=QMenu(self)
        self.capture_menu.addAction(tr('Весь экран (F10)'),lambda:self.take('capture'))
        self.capture_menu.addAction(tr('Область (F9)'),lambda:self.take('region'))
        self.capture_menu.addAction(tr('Активное окно'),lambda:self.take('window'))
        self.capture_menu.addAction(tr('Из буфера (Meta+Shift+V)'),lambda:self.take('clipboard'))
        self.capture_menu.addSeparator()
        self.capture_menu.addAction(tr('Настройки снимков…'),lambda:self.show_page('settings'))
        capture_button=QToolButton();capture_button.setObjectName('shotButton');capture_button.setText(tr('Снимок'));capture_button.setToolTip(tr('Снимок экрана (F10, работает с Shift и Ctrl)'));capture_button.setCursor(Qt.PointingHandCursor);capture_button.setPopupMode(QToolButton.MenuButtonPopup);capture_button.setMenu(self.capture_menu);capture_button.setMinimumWidth(164);capture_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon);capture_button.setIconSize(QSize(18,18));self.capture_button=capture_button;capture_button.clicked.connect(lambda checked=False:self.take('capture'));header.addWidget(capture_button);v.addLayout(header)
        bar=QHBoxLayout();bar.setSpacing(4)
        self.view_heading=label('','cardtitle');bar.addWidget(self.view_heading);bar.addSpacing(10);bar.addStretch();self.sort_button=button(tr('Сначала новые'),self.toggle_sort);self.sort_button.setObjectName('link');bar.addWidget(self.sort_button)
        self.group_button=button(tr('По датам'),self.toggle_group);self.group_button.setObjectName('link');self.group_button.setCheckable(True);bar.addWidget(self.group_button)
        self.tag_button=button(tr('Теги'),self.show_tag_menu);self.tag_button.setObjectName('link');self.tag_button.setCheckable(True);bar.addWidget(self.tag_button)
        self.empty_trash_button=self.icon_button('trash',tr('Очистить корзину'),self.empty_trash,32);self.empty_trash_button.hide();bar.addWidget(self.empty_trash_button);bar.addSpacing(4)
        self.update_group_button();self.update_sort_button();self.update_tag_button()
        self.search=QLineEdit();self.search.setPlaceholderText(tr('Название, текст, теги…'));self.search.setFixedWidth(210);self.search.setClearButtonEnabled(False);self.search.addAction(glyph('search'),QLineEdit.LeadingPosition);self.search.setAccessibleName(tr('Поиск'))
        self.search_clear=QAction(glyph('close'),'',self);self.search_clear.setToolTip(tr('Сбросить поиск'));self.search_clear.triggered.connect(self.search.clear)
        self.search.addAction(self.search_clear,QLineEdit.TrailingPosition);self.search_clear.setVisible(False)
        self.search.textChanged.connect(self.search_changed);bar.addWidget(self.search)
        content=QHBoxLayout();content.setSpacing(20);content.addWidget(self._make_gallery_nav())
        right=QWidget();right_layout=QVBoxLayout(right);right_layout.setContentsMargins(0,0,0,0);right_layout.setSpacing(14);right_layout.addLayout(bar)
        self.gallery_body=GalleryBody();body=QHBoxLayout(self.gallery_body);body.setContentsMargins(0,0,0,0);body.setSpacing(20);self.drop_overlay=self.gallery_body.overlay
        self.grid=AdaptiveGrid(self);self.grid.setViewMode(QListWidget.IconMode);self.grid.setResizeMode(QListWidget.Adjust);self.grid.setMovement(QListWidget.Static)
        self.grid.setSelectionMode(QAbstractItemView.ExtendedSelection);self.grid.setUniformItemSizes(False);self.grid.setMouseTracking(True);self.grid.setSpacing(0);self.grid.setItemDelegate(Cards(self))
        self.grid.viewport().setCursor(Qt.PointingHandCursor)
        self.grid.itemSelectionChanged.connect(self.selection_changed);self.grid.itemDoubleClicked.connect(self.open_image);body.addWidget(self.grid,1)
        self.empty=EmptyState(self);body.addWidget(self.empty,1)
        self.inspector_stack=QStackedWidget()
        empty=QWidget();empty_layout=QVBoxLayout(empty);empty_layout.setContentsMargins(18,24,18,24);empty_layout.setSpacing(12);empty_layout.setAlignment(Qt.AlignCenter)
        empty_icon=QLabel();empty_icon.setAlignment(Qt.AlignCenter);empty_icon.setPixmap(glyph('grid',self.colors['accent'],42).pixmap(42,42));empty_layout.addWidget(empty_icon,0,Qt.AlignHCenter)
        empty_title=label(tr('Выбери снимок'),'cardtitle');empty_title.setAlignment(Qt.AlignCenter);empty_layout.addWidget(empty_title)
        empty_hint=label(tr('Детали, заметки и действия появятся здесь.'),'sectionhint');empty_hint.setAlignment(Qt.AlignCenter);empty_hint.setWordWrap(True);empty_layout.addWidget(empty_hint)
        empty_layout.addSpacing(8);empty_layout.addWidget(button(tr('Снять снимок'),lambda:self.take('capture'),True),0,Qt.AlignHCenter)
        empty_layout.addWidget(button(tr('Выбрать несколько'),lambda:self.toggle_select_mode(True)),0,Qt.AlignHCenter)
        self.inspector_stack.addWidget(empty)
        single=QWidget();side=QVBoxLayout(single);side.setContentsMargins(18,20,18,20);side.setSpacing(13)
        row=QHBoxLayout();self.selection_label=label(tr('Снимок'),'cardtitle');row.addWidget(self.selection_label,1)
        self.favorite_button=self.icon_button('star',tr('В избранное'),self.toggle_favorite,30);self.favorite_button.setCheckable(True);row.addWidget(self.favorite_button)
        row.addWidget(self.icon_button('close',tr('Снять выделение'),self.grid.clearSelection,30));side.addLayout(row)
        self.preview=QLabel();self.preview.setAlignment(Qt.AlignCenter);self.preview.setFixedSize(272,163);side.addWidget(self.preview)
        self.item_info=label('','muted');side.addWidget(self.item_info)
        self.ocr_label=label('','muted');self.ocr_label.setWordWrap(True);self.ocr_label.setMaximumHeight(52);self.ocr_label.hide();side.addWidget(self.ocr_label)
        self.title_edit=QLineEdit();self.title_edit.setPlaceholderText(tr('Название'));self.title_edit.setMaxLength(256);side.addWidget(self.title_edit)
        self.tags_edit=QLineEdit();self.tags_edit.setPlaceholderText(tr('Теги через запятую'));self.tags_edit.setMaxLength(512);self.tags_edit.setClearButtonEnabled(True);self.tags_icon=self.tags_edit.addAction(glyph('tag',self.colors['muted']),QLineEdit.LeadingPosition);side.addWidget(self.tags_edit)
        self.tags_edit.textEdited.connect(self.tags_edited);self.tags_edit.editingFinished.connect(self.save_tags);self.tags_edit.returnPressed.connect(self.save_tags)
        notes_head=QHBoxLayout();notes_head.setSpacing(8);notes_head.addWidget(label(tr('Заметки'),'muted'));notes_head.addStretch();self.notes_count=label('','sectionhint');notes_head.addWidget(self.notes_count);self.notes_clear=self.icon_button('close',tr('Очистить заметку'),self.clear_notes,24);notes_head.addWidget(self.notes_clear);side.addLayout(notes_head)
        self.description=QPlainTextEdit();self.description.setPlaceholderText(tr('Добавь заметку к снимку…'));self.description.setFixedHeight(96);side.addWidget(self.description)
        self.notes_status=label('','sectionhint');side.addWidget(self.notes_status)
        self.discord_link=button(tr('Открыть в Discord'),self.open_source_link);self.discord_link.setObjectName('link');self.discord_link.hide();side.addWidget(self.discord_link)
        self.discord_box=QWidget();discord_layout=QVBoxLayout(self.discord_box);discord_layout.setContentsMargins(0,0,0,0);discord_layout.setSpacing(13)
        channelrow=QHBoxLayout();channelrow.setSpacing(8);self.channel=QComboBox();self.channel.setMinimumWidth(210);channelrow.addWidget(self.channel,1)
        self.channel_reload=self.icon_button('refresh',tr('Обновить каналы Discord'),lambda:self.reload_channels(),36);channelrow.addWidget(self.channel_reload);discord_layout.addLayout(channelrow)
        self.send=button(tr('Отправить'),self.enqueue,True);discord_layout.addWidget(self.send)
        self.error_label=label('','muted');self.error_label.hide();discord_layout.addWidget(self.error_label)
        self.retry=button(tr('Повторить'),self.retry_selected);discord_layout.addWidget(self.retry);self.cancel=button(tr('Отменить отправку'),self.cancel_selected);discord_layout.addWidget(self.cancel)
        side.addWidget(self.discord_box)
        actions=QHBoxLayout();actions.setSpacing(10)
        self.edit_button=self.icon_button('edit',tr('Редактировать'),self.edit_image);actions.addWidget(self.edit_button)
        self.crop_button=self.icon_button('crop',tr('Обрезать'),self.crop);actions.addWidget(self.crop_button)
        actions.addWidget(self.icon_button('copy',tr('Копировать изображение'),self.copy_image))
        self.copy_text_button=self.icon_button('text',tr('Копировать текст'),self.copy_ocr_text);actions.addWidget(self.copy_text_button);actions.addStretch()
        self.trash_button=self.icon_button('trash',tr('В корзину'),self.trash_selected);actions.addWidget(self.trash_button);side.addLayout(actions);side.addStretch();side.setSizeConstraint(QLayout.SetMinimumSize)
        self.inspector_stack.addWidget(single)
        multi=QWidget();multi_layout=QVBoxLayout(multi);multi_layout.setContentsMargins(18,24,18,24);multi_layout.setSpacing(12)
        self.multi_title=label('','cardtitle');multi_layout.addWidget(self.multi_title)
        multi_hint=label(tr('Действия применяются ко всем выбранным снимкам.'),'sectionhint');multi_layout.addWidget(multi_hint)
        multi_layout.addSpacing(6)
        self.multi_favorite=button(tr('В избранное'),self.favorite_selected);multi_layout.addWidget(self.multi_favorite)
        multi_layout.addWidget(button(tr('Теги…'),self.manage_tags))
        self.multi_move=button(tr('В коллекцию…'),self.move_selected_menu);multi_layout.addWidget(self.multi_move)
        self.multi_trash=button(tr('В корзину'),self.trash_selected);multi_layout.addWidget(self.multi_trash)
        multi_layout.addSpacing(12)
        multi_layout.addWidget(button(tr('Выбрать все'),self.select_all_photos))
        multi_layout.addWidget(button(tr('Снять выделение'),self.grid.clearSelection))
        multi_layout.addStretch();self.inspector_stack.addWidget(multi)
        self.inspector_stack.setCurrentIndex(0)
        wrapper=QWidget();wrapper_layout=QVBoxLayout(wrapper);wrapper_layout.setContentsMargins(0,0,0,0);wrapper_layout.addWidget(self.inspector_stack);wrapper_layout.addStretch()
        self.inspector=QScrollArea();self.inspector.setObjectName('inspector');self.inspector.setWidgetResizable(True);self.inspector.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);self.inspector.setFixedWidth(320);self.inspector.setWidget(wrapper);self.inspector.hide();body.addWidget(self.inspector)
        right_layout.addWidget(self.gallery_body,1);content.addWidget(right,1);v.addLayout(content,1);self.add_page('gallery',page)
    def make_notes(self):
        self.notes_page=NotesPage(self.config,self)
        self.add_page('notes',self.notes_page)
    def form_page(self,key,title,subtitle='',back=False):
        page=QWidget();outer=QVBoxLayout(page);outer.setContentsMargins(0,10,0,0);outer.setSpacing(22)
        head=QHBoxLayout();head.setSpacing(10)
        if back:head.addWidget(self.icon_button('back',tr('Назад в настройки'),lambda:self.show_page('settings'),32))
        head.addWidget(label(title,'title'));head.addStretch();outer.addLayout(head)
        scroll=QScrollArea();scroll.setWidgetResizable(True);inner=QWidget();layout=QVBoxLayout(inner);layout.setContentsMargins(0,0,8,12);layout.setSpacing(18)
        scroll.setWidget(inner);outer.addWidget(scroll,1);self.add_page(key,page);return layout
    def section(self,title,parent_layout,hint=''):
        frame=QFrame();frame.setObjectName('section');v=QVBoxLayout(frame);v.setContentsMargins(24,22,24,24);v.setSpacing(17)
        head=QVBoxLayout();head.setSpacing(3);head.addWidget(label(title,'cardtitle'))
        if hint:head.addWidget(label(hint,'sectionhint'))
        v.addLayout(head);parent_layout.addWidget(frame);return v
    def make_headset(self):
        v=self.form_page('headset',tr('Наушники'),back=True);top=self.section('Logitech G435',v)
        row=QHBoxLayout();row.setSpacing(12);self.headset_status=label(tr('Проверяем…'),'muted');row.addWidget(self.headset_status,1)
        access=self.icon_button('settings',tr('Настроить системный доступ к G435'),self.setup_device);row.addWidget(access)
        self.headset_on=Toggle(tr('Управление кнопками'));self.headset_on.setChecked(self.config.get('headset_enabled'));row.addWidget(self.headset_on);top.addLayout(row)
        controls=self.section(tr('Действия'),v);form=QFormLayout();form.setVerticalSpacing(18);form.setHorizontalSpacing(50);form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.up=QComboBox();self.down=QComboBox()
        for combo,key in [(self.up,'up_action'),(self.down,'down_action')]:
            for name,value in [('Следующий трек','Next'),('Предыдущий трек','Previous'),('Пауза / продолжить','PlayPause'),('Громкость','Volume'),('Ничего','None')]:combo.addItem(tr(name),value)
            combo.setCurrentIndex(max(0,combo.findData(self.config.get(key))))
        form.addRow(tr('Двойное нажатие +'),self.up);form.addRow(tr('Двойное нажатие −'),self.down)
        self.interval=QSpinBox();self.interval.setRange(150,600);self.interval.setSuffix(tr(' мс'));self.interval.setValue(self.config.get('double_interval'));form.addRow(tr('Интервал'),self.interval)
        self.step=QSpinBox();self.step.setRange(1,15);self.step.setSuffix(' %');self.step.setValue(self.config.get('volume_step'));form.addRow(tr('Шаг громкости'),self.step)
        self.player=QComboBox();self.player.setEditable(True);self.player.addItem(tr('Автоматически'),'auto')
        try:
            import dbus
            for n in dbus.SessionBus().list_names():
                if str(n).startswith('org.mpris.MediaPlayer2.'):self.player.addItem(str(n).split('MediaPlayer2.')[1],str(n))
        except Exception:pass
        chosen=self.config.get('player');index=self.player.findData(chosen)
        if index>=0:self.player.setCurrentIndex(index)
        elif chosen!='auto':self.player.setEditText(chosen)
        form.addRow(tr('Плеер'),self.player);controls.addLayout(form)
        row=QHBoxLayout();row.addStretch();row.addWidget(button(tr('Применить'),self.save_headset,True));controls.addLayout(row);v.addStretch()
    def make_themes(self):
        v=self.form_page('themes',tr('Темы'),back=True);grid=QGridLayout();grid.setSpacing(18)
        for i,key in enumerate(THEMES):
            card=ThemeCard(key,self);card.clicked.connect(lambda checked=False,k=key:self.set_theme(k));grid.addWidget(card,i//3,i%3);self.theme_cards[key]=card
        v.addLayout(grid)
        row=QHBoxLayout();row.addStretch();row.addWidget(button(tr('Свой акцент'),self.choose_accent));row.addWidget(button(tr('Сбросить акцент'),lambda:(self.config.save(accent_override=''),self.apply_theme())));v.addLayout(row);v.addStretch()
    def set_theme(self,key):self.flush_metadata();self.config.save(theme=key,accent_override='');self.apply_theme()
    def choose_accent(self):
        color=QColorDialog.getColor(QColor(self.colors['accent']),self,tr('Акцент'))
        if color.isValid():self.config.save(accent_override=color.name());self.apply_theme()
    def make_settings(self):
        v=self.form_page('settings',tr('Настройки'));capture=self.section(tr('Снимки'),v,tr('Где хранятся снимки и как они создаются.'));form=QFormLayout();form.setVerticalSpacing(17);form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        row=QHBoxLayout();self.folder=QLineEdit(self.config.get('capture_dir'));row.addWidget(self.folder);row.addWidget(self.icon_button('folder',tr('Выбрать папку'),self.choose_folder,38));form.addRow(tr('Папка'),row)
        self.scope=QComboBox()
        for text,key in [('Весь рабочий стол','fullscreen'),('Текущий монитор','current'),('Активное окно','activewindow')]:self.scope.addItem(tr(text),key)
        self.scope.setCurrentIndex(max(0,self.scope.findData(self.config.get('capture_scope'))));form.addRow(tr('Захват'),self.scope);capture.addLayout(form)
        capture.addWidget(label(tr('F10 снимает даже при зажатом Shift, Ctrl или Alt. Meta+Shift+V вставляет изображение из буфера.'),'sectionhint'))
        self.sound=Toggle(tr('Звук сохранения'));self.sound.setChecked(self.config.get('sound'));capture.addWidget(self.sound)
        self.capture_notifications=Toggle(tr('Уведомления о снимках'));self.capture_notifications.setChecked(self.config.get('capture_notification'));capture.addWidget(self.capture_notifications)
        self.autostart=Toggle(tr('Запускать при входе'));self.autostart.setChecked((Path.home()/'.config/autostart/io.framedock.App.desktop').exists());capture.addWidget(self.autostart)
        row=QHBoxLayout();row.addStretch();row.addWidget(button(tr('Сохранить'),self.save_settings,True));capture.addLayout(row)
        extras=self.section(tr('Оформление и устройства'),v,tr('Темы и кнопки G435.'))
        row=QHBoxLayout();row.addWidget(button(tr('Темы и акцент'),lambda:self.show_page('themes')));row.addWidget(button(tr('Наушники G435'),lambda:self.show_page('headset')));row.addStretch();extras.addLayout(row)
        discord=self.section('Discord',v,tr('Токен бота, категория и доставка.'))
        row=QHBoxLayout();row.addWidget(button(tr('Обновить каналы'),lambda:self.reload_channels()));self.import_channels_button=button(tr('Импортировать каналы'),self.import_discord_channels);row.addWidget(self.import_channels_button);edit=button(tr('Настроить'));edit.setCheckable(True);row.addWidget(edit);row.addStretch();discord.addLayout(row)
        details=QWidget();dv=QVBoxLayout(details);dv.setContentsMargins(0,4,0,0);dv.setSpacing(15);df=QFormLayout();df.setVerticalSpacing(14);df.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.token_edit=QLineEdit(self.config.token());self.token_edit.setEchoMode(QLineEdit.Password);df.addRow(tr('Токен'),self.token_edit)
        self.category_edit=QLineEdit(self.config.get('category_id'));df.addRow(tr('Категория'),self.category_edit)
        self.hub_edit=QLineEdit(self.config.get('hub_id'));df.addRow(tr('Хаб'),self.hub_edit);dv.addLayout(df)
        self.hub_on=Toggle(tr('Забирать изображения из хаба'));self.hub_on.setChecked(self.config.get('hub_enabled'));dv.addWidget(self.hub_on)
        self.quick=QComboBox();dv.addWidget(self.quick);self.quick_on=Toggle(tr('Быстрая отправка'));self.quick_on.setChecked(self.config.get('quick_enabled'));self.quick_on.setToolTip('F7');dv.addWidget(self.quick_on)
        dv.addWidget(button(tr('Сохранить Discord'),self.connect_discord,True))
        def show_details(visible):
            details.setVisible(visible);edit.setText(tr('Скрыть') if visible else tr('Настроить'))
        edit.toggled.connect(show_details);show_details(not bool(self.config.token()))
        discord.addWidget(details)
        other=self.section(tr('Приложение'),v,tr('Горячие клавиши, импорт и обновления.'));row=QHBoxLayout();row.addWidget(button(tr('Горячие клавиши'),lambda:QProcessStart('systemsettings',['kcm_keys'])));row.addWidget(button(tr('Импорт'),self.import_legacy));row.addWidget(button(tr('Папка на рабочем столе'),self.create_desktop_folder));row.addWidget(button(tr('Перезапустить'),self.restart));row.addStretch();other.addLayout(row)
        divider=QFrame();divider.setObjectName('divider');divider.setFixedHeight(1);other.addWidget(divider)
        self.advanced_button=button('▸ '+tr('Дополнительно'),self.toggle_advanced);self.advanced_button.setObjectName('disclosure');other.addWidget(self.advanced_button,0,Qt.AlignLeft)
        self.advanced_panel=QWidget();adv=QFormLayout(self.advanced_panel);adv.setContentsMargins(0,2,0,0);adv.setVerticalSpacing(12);adv.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        language_row=QHBoxLayout();self.language=QComboBox()
        for code,name in LANGUAGES.items():self.language.addItem(name,code)
        self.language.setCurrentIndex(max(0,self.language.findData(self.config.get('language'))))
        self.language.currentIndexChanged.connect(self.change_language);language_row.addWidget(self.language,1)
        language_row.addWidget(button(tr('Перезапустить'),self.restart));adv.addRow(tr('Язык'),language_row)
        self.language_hint=label('','sectionhint');self.language_hint.hide();adv.addRow('',self.language_hint)
        ocr_row=QHBoxLayout();self.ocr_toggle=Toggle(tr('Распознавать текст на снимках'));self.ocr_toggle.setChecked(self.config.get('ocr_enabled'));self.ocr_toggle.toggled.connect(self.set_ocr_enabled)
        ocr_row.addWidget(self.ocr_toggle,1);self.ocr_reindex=button(tr('Переиндексировать'),self.reindex_ocr);ocr_row.addWidget(self.ocr_reindex);adv.addRow('',ocr_row)
        self.ocr_status=label('','sectionhint');self.ocr_status.setWordWrap(True);adv.addRow('',self.ocr_status)
        self.update_ocr_status()
        adv.addRow('',label(f'{tr("Версия")} {__version__} · FrameDock','muted'))
        other.addWidget(self.advanced_panel);self.advanced_panel.hide()
        v.addStretch()
    def toggle_advanced(self):
        visible=not self.advanced_panel.isVisible();self.advanced_panel.setVisible(visible)
        self.advanced_button.setText(('▾ ' if visible else '▸ ')+tr('Дополнительно'))
    def change_language(self):
        code=self.language.currentData()
        if code==self.config.get('language'):return
        self.config.save(language=code);self.language_hint.setText(tr('Перезапусти, чтобы применить язык.'));self.language_hint.show()
        self.notice('Язык сохранён. Перезапусти приложение, чтобы применить.')
    def set_ocr_enabled(self,enabled):
        self.config.save(ocr_enabled=bool(enabled))
        if enabled:self.start_ocr_index()
        else:self.update_ocr_status()
    def update_ocr_status(self):
        if not hasattr(self,'ocr_status'):return
        if not self.config.get('ocr_enabled'):
            self.ocr_status.setText(tr('Распознавание текста выключено.'));self.ocr_reindex.setEnabled(False);return
        if not self.library.ocr_available():
            self.ocr_status.setText(tr('Tesseract не установлен. Установи tesseract и языковые пакеты.'));self.ocr_reindex.setEnabled(False);return
        stats=self.library.ocr_stats();self.ocr_reindex.setEnabled(True)
        if self.ocr_indexing:
            text=trf('Индексируем текст: {done} из {total}…',done=stats['indexed'],total=stats['total'])
        else:
            text=trf('Текст проиндексирован: {done} из {total}.',done=stats['indexed'],total=stats['total'])
        if stats['errors']:text+=' '+trf('Ошибок распознавания: {count}.',count=stats['errors'])
        self.ocr_status.setText(text)
    def start_ocr_index(self,force=False):
        if not getattr(self,'services',True) or self.ocr_indexing:return
        if not self.config.get('ocr_enabled') or not self.library.ocr_available():
            self.update_ocr_status();return
        if force:
            cleared=self.library.ocr_clear();self.notice(trf('Индекс текста очищен: {count}.',count=cleared))
        self.ocr_indexing=True;self.update_ocr_status()
        languages=self.config.get('ocr_languages')
        self.run_task(lambda:self.library.ocr_index_batch(limit=4,languages=languages),self.ocr_batch_finished,self.ocr_batch_failed)
    def ocr_batch_finished(self,result):
        self.ocr_indexing=False;self.update_ocr_status()
        if result.get('indexed') and self.search.text().strip():self.refresh(force=True)
        if result.get('remaining',0)>0 and result.get('processed',0)>0:QTimer.singleShot(350,self.start_ocr_index)
    def ocr_batch_failed(self,message):
        self.ocr_indexing=False;self.update_ocr_status();self.notice(message,error=True)
    def reindex_ocr(self):
        if self.ocr_indexing:return self.notice('Индексация уже выполняется.')
        box=QMessageBox(self);box.setIcon(QMessageBox.Question);box.setWindowTitle(tr('Переиндексировать текст'))
        box.setText(tr('Переиндексировать текст на всех снимках? Это может занять время.'))
        confirm=box.addButton(tr('Переиндексировать'),QMessageBox.AcceptRole);cancel=box.addButton(tr('Отмена'),QMessageBox.RejectRole);box.setDefaultButton(cancel);box.exec()
        if box.clickedButton() is not confirm:return
        self.start_ocr_index(force=True)
    def set_network_badge(self,text,state):
        self.network_badge.setText(tr(text));self.network_badge.setToolTip(tr(text));self.network_badge.setProperty('state',state)
        style=self.network_badge.style();style.unpolish(self.network_badge);style.polish(self.network_badge);self.network_badge.update()
    def network_status(self,text):
        self._network_status=text
        if text=='Discord не подключён':state='muted'
        elif text.startswith('Отправляю'):state='busy'
        elif text.startswith('Discord подключён') or text.startswith('Отправлено в Discord'):state='ok'
        else:state='warn'
        self.set_network_badge(text,state)
    def headset_state(self,text):
        self.headset_status.setToolTip(tr(text));self.headset_status.setText(tr('Подключена') if text.startswith('G435 подключена') else tr('Выключено') if 'выключено' in text else tr('Недоступна'))
    def shortcut_state(self,text):
        if not text.startswith('Горячие клавиши подключены'):self.notice(text)
    def watch_captures(self):
        watcher=getattr(self,'folder_watcher',None)
        if watcher is None:return
        folder=str(self.config.captures)
        if watcher.directories()==[folder]:return
        if watcher.directories():watcher.removePaths(watcher.directories())
        if os.path.isdir(folder):watcher.addPath(folder)
    def scan_folder(self):
        self.watch_captures()
        if self.scan_active:
            # A scan is already running; look again once it is done.
            if getattr(self,'watch_debounce',None):self.watch_debounce.start()
            return
        self.scan_active=True;task=Task(lambda:self.library.scan_folder(self.config.captures));self.tasks.add(task)
        def finish(*args):self.scan_active=False;self.tasks.discard(task);self.refresh();self.start_ocr_index()
        task.signals.result.connect(finish);task.signals.error.connect(finish);QThreadPool.globalInstance().start(task)
    def drop_paths(self,mime):
        if not mime or not mime.hasUrls():return []
        paths=[]
        for url in mime.urls():
            if not url.isLocalFile():continue
            path=url.toLocalFile()
            if path and Path(path).suffix.lower() in IMAGE_EXT:paths.append(path)
        return paths
    def gallery_active(self):
        return self.stack.currentIndex()==self.pages.get('gallery')
    def dragEnterEvent(self,event):
        if self.gallery_active() and self.drop_paths(event.mimeData()):
            self.drop_overlay.show_over();event.acceptProposedAction();return
        event.ignore()
    def dragMoveEvent(self,event):
        if self.drop_overlay.isVisible():event.acceptProposedAction()
        else:event.ignore()
    def dragLeaveEvent(self,event):
        self.drop_overlay.hide();super().dragLeaveEvent(event)
    def dropEvent(self,event):
        self.drop_overlay.hide()
        paths=self.drop_paths(event.mimeData())
        if not paths or not self.gallery_active():return event.ignore()
        event.acceptProposedAction();self.import_paths(paths)
    def import_paths(self,paths):
        if getattr(self,'import_active',False):return self.notice('Импорт уже выполняется.')
        paths=[str(path) for path in paths]
        if not paths:return
        self.import_active=True;self.notice(trf('Импортируем: {count}…',count=len(paths)))
        def work():return self.library.import_files(self.config.captures,paths)
        self.run_task(work,self.import_finished,self.import_failed)
    def import_finished(self,result):
        self.import_active=False
        imported=result.get('imported',0);skipped=result.get('skipped',0);failed=result.get('failed',0)
        if imported:self.refresh(force=True)
        parts=[]
        if imported:parts.append(trf('Импортировано: {count}.',count=imported))
        if skipped:parts.append(trf('Пропущено: {count}.',count=skipped))
        if failed:parts.append(trf('Ошибок: {count}.',count=failed))
        self.notice(' '.join(parts) if parts else 'Не удалось добавить изображения.',error=bool(failed and not imported))
        if imported:self.start_ocr_index()
    def import_failed(self,message):
        self.import_active=False;self.notice(message,error=True)
    def empty_trash(self,ids=None):
        selected=None if ids is None else {str(item_id) for item_id in ids}
        rows=[row for row in self.library.rows('trash') if selected is None or row['id'] in selected]
        if not rows:return self.notice('Корзина пуста')
        total=0
        for row in rows:
            try:total+=Path(row['path']).stat().st_size
            except OSError:pass
        box=QMessageBox(self);box.setIcon(QMessageBox.Warning);box.setWindowTitle(tr('Очистить корзину'))
        box.setText(trf('Удалить навсегда: {count}?',count=len(rows)))
        box.setInformativeText(trf('Файлы будут удалены с диска. Освободится {size}. Это действие нельзя отменить.',size=format_size(total)))
        delete=box.addButton(tr('Удалить навсегда'),QMessageBox.DestructiveRole);cancel=box.addButton(tr('Отмена'),QMessageBox.RejectRole);box.setDefaultButton(cancel);box.exec()
        if box.clickedButton() is not delete:return
        result=self.library.empty_trash([row['id'] for row in rows]);self.refresh(force=True)
        if result['failed']:
            return self.notice(trf('Удалено: {deleted}. Не удалось удалить файлов: {failed}.',deleted=result['deleted'],failed=len(result['failed'])),error=True)
        self.notice(trf('Удалено навсегда: {count}.',count=result['deleted']))
    def show_storage(self):
        if self.storage_active:return
        self.storage_active=True;self.notice('Считаем хранилище и дубликаты…')
        def work():
            return {'stats':self.library.storage_stats(self.config.root/'cache'/'thumbnails'),'duplicates':self.library.duplicate_groups()}
        def done(snapshot):
            self.storage_active=False;self.storage_dialog(snapshot)
        def failed(message):
            self.storage_active=False;self.notice(message,error=True)
        self.run_task(work,done,failed)
    def storage_dialog(self,snapshot):
        stats=snapshot['stats'];duplicates=snapshot['duplicates']
        dialog=QDialog(self);dialog.setWindowTitle(tr('Хранилище и дубликаты'));dialog.setWindowIcon(self.windowIcon());dialog.resize(760,650 if duplicates else 500)
        outer=QVBoxLayout(dialog);outer.setContentsMargins(22,20,22,18);outer.setSpacing(14)
        outer.addWidget(label(tr('Размер локальной библиотеки и точные совпадения по SHA-256.'),'muted'))
        section=QFrame();section.setObjectName('section');v=QVBoxLayout(section);v.setContentsMargins(20,18,20,18);v.setSpacing(10)
        rows=[('Снимки',stats['capture_bytes'],stats['capture_files']),('Корзина',stats['trash_bytes'],stats['trash_files']),
              ('Кэш миниатюр',stats['cache_bytes'],stats['cache_files']),('База данных',stats.get('db_bytes',0),None),
              ('Резервные копии БД',stats.get('backup_bytes',0),stats.get('backup_files',0))]
        for title,size,files in rows:
            row=QHBoxLayout();row.addWidget(label(tr(title),'cardtitle'));row.addStretch()
            value=f'{format_size(size)} · '+file_count(files) if files is not None else format_size(size)
            row.addWidget(label(value,'muted'));v.addLayout(row)
        free=QHBoxLayout();free.addWidget(label(tr('Свободно на диске'),'muted'));free.addStretch();free.addWidget(label(format_size(stats['free_bytes']),'muted'));v.addLayout(free)
        if stats['missing']:v.addWidget(label(trf('Файлов не найдено: {count}.',count=stats['missing']),'muted'))
        outer.addWidget(section)
        head=QHBoxLayout();head.addWidget(label(tr('Дубликаты'),'cardtitle'));head.addStretch()
        if duplicates:
            summary=label(trf('Групп: {count} · можно освободить {size}.',count=len(duplicates),size=format_size(sum(group['wasted'] for group in duplicates))),'muted');summary.setWordWrap(False)
            head.addWidget(summary,0,Qt.AlignRight|Qt.AlignVCenter)
        outer.addLayout(head)
        dup_list=QListWidget();dup_list.setMinimumHeight(200);dup_list.setMaximumHeight(300)
        if duplicates:
            for group in duplicates:
                names=' · '.join(Path(row['path']).name for row in group['rows'])
                item=QListWidgetItem(f"{names}  ·  {group['count']} × {format_size(group['size'])}")
                item.setData(Qt.UserRole,group);item.setToolTip(names+f"\nSHA-256: {group['hash']}");item.setSizeHint(QSize(0,34));dup_list.addItem(item)
            dup_list.setCurrentRow(0);outer.addWidget(dup_list,1)
        else:outer.addWidget(label(tr('Точных дубликатов не найдено.'),'muted'));outer.addStretch(1)
        buttons=QHBoxLayout();buttons.setSpacing(8)
        if stats['trash_files']:
            clean=button(tr('Очистить корзину'),lambda:(dialog.accept(),self.empty_trash()));buttons.addWidget(clean)
        if stats['cache_files']:
            cache=button(tr('Очистить кэш'),lambda:self.clear_thumbnail_cache(dialog));buttons.addWidget(cache)
        buttons.addWidget(button(tr('Полный бэкап…'),self.create_full_backup))
        buttons.addWidget(button(tr('Восстановить…'),self.restore_full_backup))
        buttons.addStretch()
        keep=button(tr('Оставить самый новый'),lambda:self.remove_duplicate_extras(dialog,dup_list.currentItem()));keep.setEnabled(bool(duplicates));buttons.addWidget(keep)
        reveal=button(tr('Показать в галерее'),lambda:self.reveal_duplicate_group(dialog,dup_list.currentItem()));reveal.setEnabled(bool(duplicates));buttons.addWidget(reveal)
        close=button(tr('Закрыть'),dialog.reject,True);buttons.addWidget(close);outer.addLayout(buttons)
        dup_list.itemDoubleClicked.connect(lambda item:self.reveal_duplicate_group(dialog,item))
        dup_list.currentItemChanged.connect(lambda current,previous:(reveal.setEnabled(current is not None),keep.setEnabled(current is not None)))
        dialog.exec()
    def create_full_backup(self):
        default=Path.home()/'Desktop'/'FrameDock'/'Backups'/('full-'+time.strftime('%Y-%m-%d-%H%M%S')+'.zip')
        path,_=QFileDialog.getSaveFileName(self,tr('Полный бэкап'),str(default),'ZIP (*.zip)')
        if not path:return
        if not path.lower().endswith('.zip'):path+='.zip'
        if Path(path).exists():
            box=QMessageBox(self);box.setIcon(QMessageBox.Warning);box.setWindowTitle(tr('Полный бэкап'))
            box.setText(tr('Файл уже существует. Заменить?'));replace=box.addButton(tr('Заменить'),QMessageBox.AcceptRole);cancel=box.addButton(tr('Отмена'),QMessageBox.RejectRole);box.setDefaultButton(cancel);box.exec()
            if box.clickedButton() is not replace:return
            try:Path(path).unlink()
            except OSError as error:return self.notice(str(error),error=True)
        self.notice(tr('Создаём полный бэкап…'))
        self.run_task(lambda:self.library.snapshot(path),self.full_backup_done,lambda error:self.notice(str(error),error=True))
    def full_backup_done(self,result):
        text=trf('Полный бэкап: {count} файлов · {size}.',count=result['present'],size=format_size(result['bytes']))
        if result.get('missing'):text+=' '+trf('Недоступно файлов: {count}.',count=len(result['missing']))
        self.notice(text)
    def restore_full_backup(self):
        archive,_=QFileDialog.getOpenFileName(self,tr('Восстановить библиотеку'),str(Path.home()/'Desktop'/'FrameDock'/'Backups'),'ZIP (*.zip)')
        if not archive:return
        destination=QFileDialog.getExistingDirectory(self,tr('Куда восстановить'),str(Path.home()/'Desktop'))
        if not destination:return
        box=QMessageBox(self);box.setIcon(QMessageBox.Warning);box.setWindowTitle(tr('Восстановить библиотеку'))
        box.setText(trf('Восстановить библиотеку в «{path}»?',path=destination));box.setInformativeText(tr('Текущая библиотека не будет изменена. Целевая папка должна быть пустой.'))
        confirm=box.addButton(tr('Восстановить'),QMessageBox.AcceptRole);cancel=box.addButton(tr('Отмена'),QMessageBox.RejectRole);box.setDefaultButton(cancel);box.exec()
        if box.clickedButton() is not confirm:return
        self.notice(tr('Проверяем и восстанавливаем…'))
        self.run_task(lambda:restore_snapshot(archive,destination),self.restore_done,lambda error:self.notice(str(error),error=True))
    def restore_done(self,result):
        self.notice(trf('Библиотека восстановлена: {path}',path=result['destination']))
    def clear_thumbnail_cache(self,dialog=None):
        box=QMessageBox(self);box.setIcon(QMessageBox.Question);box.setWindowTitle(tr('Очистить кэш'))
        box.setText(tr('Удалить кэш миниатюр?'));box.setInformativeText(tr('Миниатюры будут созданы заново при следующем просмотре.'))
        confirm=box.addButton(tr('Очистить'),QMessageBox.AcceptRole);cancel=box.addButton(tr('Отмена'),QMessageBox.RejectRole);box.setDefaultButton(cancel);box.exec()
        if box.clickedButton() is not confirm:return
        self.thumbnail_pool.waitForDone(3000);QPixmapCache.clear();self.thumbnail_meta.clear();self.thumbnail_failures.clear()
        result=self.library.clear_cache(self.config.root/'cache'/'thumbnails')
        if dialog:dialog.accept()
        if result['failed']:return self.notice(trf('Не удалось удалить файлов: {failed}.',failed=len(result['failed'])),error=True)
        self.notice(trf('Кэш очищен. Освобождено {size}.',size=format_size(result['freed'])))
    def remove_duplicate_extras(self,dialog,item):
        if item is None:return
        group=item.data(Qt.UserRole);rows=sorted(group['rows'],key=lambda row:row['created'])
        extras=rows[:-1];keep=rows[-1]
        if not extras:return
        blocked=[row for row in extras if row['status'] in ('queued','sending','uncertain')]
        if blocked:return self.notice('Нельзя удалить снимок, который стоит в очереди или проверяется.',error=True)
        total=0
        for row in extras:
            try:total+=Path(row['path']).stat().st_size
            except OSError:pass
        box=QMessageBox(self);box.setIcon(QMessageBox.Warning);box.setWindowTitle(tr('Дубликаты в корзину'))
        box.setText(trf('Переместить {count} дубликатов в корзину и оставить «{name}»?',count=len(extras),name=Path(keep['path']).name))
        box.setInformativeText(trf('Теги, избранное и заметки будут объединены. Файлы останутся в корзине, пока ты её не очистишь. {size}.',size=format_size(total)))
        delete=box.addButton(tr('В корзину'),QMessageBox.AcceptRole);cancel=box.addButton(tr('Отмена'),QMessageBox.RejectRole);box.setDefaultButton(cancel);box.exec()
        if box.clickedButton() is not delete:return
        self.library.merge_metadata(keep['id'],[row['id'] for row in extras])
        self.library.trash([row['id'] for row in extras])
        if dialog:dialog.accept()
        self.last_rendered_filter=None;self.refresh(force=True)
        self.notice(trf('Дубликаты в корзине: {count}. Метаданные объединены.',count=len(extras)))
    def reveal_duplicate_group(self,dialog,item):
        if item is None:return
        group=item.data(Qt.UserRole);ids=[row['id'] for row in group['rows']]
        dialog.accept();self.active_tag='';self.active_tag_name='';self.update_tag_button();self.show_gallery('all');self.select_ids(ids)
    def select_ids(self,ids):
        wanted=set(ids);self.grid.blockSignals(True);self.grid.clearSelection();first=None
        for i in range(self.grid.count()):
            item=self.grid.item(i);row=item.data(Qt.UserRole)
            if row and row['id'] in wanted:
                item.setSelected(True)
                if first is None:first=item
        self.grid.blockSignals(False)
        if first is not None:self.grid.scrollToItem(first)
        self.selection_changed()
    def run_task(self,fn,done,onerror=None):
        task=Task(fn);self.tasks.add(task)
        task.signals.result.connect(lambda result,t=task:(self.tasks.discard(t),done(result)))
        task.signals.error.connect(lambda error,t=task:(self.tasks.discard(t),(onerror or (lambda message:self.notice(message,error=True)))(error)))
        QThreadPool.globalInstance().start(task)
    def refresh_library(self):self.flush_metadata();self.refresh(force=True)
    def refresh_all(self):
        self.refresh_library()
        if self.config.token():self.reload_channels(interactive=False)
    def reload_channels(self,interactive=True):
        if self.channels_loading:return
        if not self.config.token():
            if interactive:self.show_page('settings')
            return self.notice('Добавь токен бота в настройках.')
        self.channels_loading=True;self.channel_reload.setEnabled(False)
        def finish(channels):
            self.config.save(channels=channels);self.refresh_channels();self.channels_loading=False;self.channel_reload.setEnabled(True)
            if interactive:self.notice('Каналы обновлены')
        def failed(error):
            self.channels_loading=False;self.channel_reload.setEnabled(True);self.notice(error,error=True)
        self.run_task(lambda:Discord(self.config.token()).channels(self.config.get('category_id')),finish,failed)
    def import_discord_channels(self):
        if self.discord_import_worker:return self.notice('Импорт уже выполняется.')
        token=self.config.token();category=str(self.config.get('category_id') or '')
        if not token:self.show_page('settings');return self.notice('Добавь токен бота в настройках.')
        if not category.isdigit():return self.notice('Выбери категорию Discord в настройках.')
        channels=self.config.get('channels',[])
        if not channels:return self.notice('Сначала обнови каналы.')
        box=QMessageBox(self);box.setIcon(QMessageBox.Question);box.setWindowTitle(tr('Импорт из Discord'))
        box.setText(trf('Импортировать {count} каналов и все изображения из выбранной категории?',count=len(channels)))
        box.setInformativeText(tr('Уже импортированные снимки не скачаются повторно. Это может занять время.'))
        confirm=box.addButton(tr('Импортировать'),QMessageBox.AcceptRole);cancel=box.addButton(tr('Отмена'),QMessageBox.RejectRole);box.setDefaultButton(confirm);box.exec()
        if box.clickedButton() is not confirm:return
        self.discord_import_progress=QProgressDialog(tr('Импортируем каналы…'),tr('Отмена'),0,len(channels),self)
        self.discord_import_progress.setWindowTitle(tr('Импорт из Discord'));self.discord_import_progress.setWindowModality(Qt.WindowModal)
        self.discord_import_progress.setMinimumDuration(0);self.discord_import_progress.setAutoClose(False);self.discord_import_progress.setAutoReset(False);self.discord_import_progress.show()
        worker=DiscordImportWorker(token,category,self.config,self.library)
        worker.progress.connect(self.discord_import_progress_update)
        worker.done.connect(self.discord_import_finished)
        worker.failed.connect(self.discord_import_failed)
        worker.finished.connect(worker.deleteLater)
        self.discord_import_progress.canceled.connect(worker.stop)
        self.discord_import_worker=worker;self.import_channels_button.setEnabled(False);worker.start()
    def discord_import_progress_update(self,done,total,label):
        if not self.discord_import_progress:return
        self.discord_import_progress.setMaximum(max(1,total));self.discord_import_progress.setValue(done);self.discord_import_progress.setLabelText(label)
    def discord_import_finished(self,result):
        if self.discord_import_progress:
            self.discord_import_progress.close();self.discord_import_progress.deleteLater();self.discord_import_progress=None
        self.discord_import_worker=None;self.import_channels_button.setEnabled(True)
        self.rebuild_collection_buttons();self.last_rendered_filter=None;self.refresh(force=True)
        parts=[trf('Импортировано: {count}.',count=result.get('imported',0)),trf('Пропущено: {count}.',count=result.get('skipped',0))]
        if result.get('errors'):parts.append(trf('Ошибок: {count}.',count=len(result['errors'])))
        if result.get('cancelled'):parts.append(tr('Импорт остановлен.'))
        self.notice(' '.join(parts))
        if result.get('imported'):self.start_ocr_index()
    def discord_import_failed(self,message):
        if self.discord_import_progress:
            self.discord_import_progress.close();self.discord_import_progress.deleteLater();self.discord_import_progress=None
        self.discord_import_worker=None;self.import_channels_button.setEnabled(True);self.notice(message,error=True)
    def search_changed(self,text):
        self.search_clear.setVisible(bool(text));self.refresh(force=True)
    def refresh_channels(self):
        items=self.config.get('channels',[])
        for combo in [self.channel,self.quick]:
            previous=combo.currentData();combo.blockSignals(True);combo.clear();combo.addItem(tr('Канал…'),'')
            for item in items:combo.addItem('#'+item['name'],item['id'])
            selected=previous or self.config.get('quick_channel');combo.setCurrentIndex(max(0,combo.findData(selected)));combo.blockSignals(False)
    def show_page(self,key):
        if key=='connections':key='settings'
        self.flush_metadata();self.stack.setCurrentIndex(self.pages[key]);self.setWindowTitle(tr({'gallery':'Снимки','notes':'Заметки','headset':'Наушники','themes':'Темы','settings':'Настройки'}[key]))
        for k,b in self.nav_buttons.items():b.setChecked(k==key)
        self.apply_theme()
    def show_gallery(self,key):
        self.set_view(key)
    def set_view(self,view):
        key=str(view or 'all')
        if key.startswith('collection:'):
            collection_id=key.split(':',1)[1]
            if not any(c['id']==collection_id for c in self.library.collections()):key='all'
        self.flush_metadata();self.flush_tags()
        self.active_view=key
        if key=='recent':
            self.current_filter='recent';self.active_collection=''
        elif key=='unsorted':
            self.current_filter='all';self.active_collection='__none__'
        elif key.startswith('collection:'):
            self.current_filter='all';self.active_collection=key.split(':',1)[1]
        else:
            self.current_filter=key;self.active_collection=''
        if self.active_tag:
            self.active_tag='';self.active_tag_name='';self.update_tag_button()
        self.stack.setCurrentIndex(self.pages['gallery']);self.setWindowTitle(tr('Снимки'))
        for k,b in self.nav_buttons.items():b.setChecked(k=='gallery')
        self.update_collection_button_states()
        self.last_rendered_filter=None
        self.refresh(force=True)
    def refresh(self,force=False):
        revision=self.library.revision()
        if not force and self.last_revision==revision:return
        self.flush_metadata()
        if self.active_tag and not any(tag['key']==self.active_tag for tag in self.library.tags()):
            self.active_tag='';self.active_tag_name=''
        if self.active_view.startswith('collection:'):
            collection_id=self.active_view.split(':',1)[1]
            if not any(c['id']==collection_id for c in self.library.collections()):
                self.active_view='all';self.current_filter='all';self.active_collection=''
        self.last_revision=self.library.revision();order=self.config.get('sort_order','newest')
        since=time.time()-self.recent_days*86400 if self.current_filter=='recent' else None
        rows=self.library.rows(self.current_filter,self.search.text(),order,self.active_tag,self.active_collection,since=since)
        scroll_value=0 if getattr(self,'last_rendered_filter',self.active_view)!=self.active_view else self.grid.verticalScrollBar().value()
        selected_ids={x.data(Qt.UserRole)['id'] for x in self.grid.selectedItems() if x.data(Qt.UserRole)}
        self.grid.blockSignals(True);self.grid.clear();last_day=None;grouped=bool(self.config.get('group_by_day',True))
        for row in rows:
            if grouped:
                day=self.day_key(row['created'])
                if day!=last_day:
                    header=QListWidgetItem();header.setData(HEADER_ROLE,self.day_label(row['created']));header.setFlags(Qt.NoItemFlags);self.grid.addItem(header);last_day=day
            item=QListWidgetItem();item.setData(Qt.UserRole,row)
            tags=' · '.join('#'+name for name in row.get('tags',[]))
            collection_name=self.collection_names.get(row.get('collection_id',''),'')
            tip=row['name']+'\n'+tr(STATUS[row['status']])+('\n'+collection_name if collection_name else '')+('\n'+tags if tags else '')+('\n'+row['ocr_snippet'] if row.get('ocr_snippet') else '')
            item.setToolTip(tip);self.grid.addItem(item)
            if row['id'] in selected_ids:item.setSelected(True)
        self.grid.blockSignals(False);self.last_rendered_filter=self.active_view
        collection_id=self.active_collection if self.active_collection not in ('','__none__') else ''
        empty_key='collection' if collection_id else self.active_view
        self.empty.update_state(empty_key,self.search.text(),self.active_tag_name or self.active_tag,collection_id,self.active_collection_name())
        self.empty.setVisible(not rows);self.grid.setVisible(bool(rows));self.selection_changed()
        QTimer.singleShot(0,lambda value=scroll_value:self.grid.verticalScrollBar().setValue(value))
        counts=self.library.counts()
        self.update_tag_button()
        self.update_collection_numbers()
        self.empty_trash_button.setVisible(self.active_view=='trash' and counts.get('trash',0)>0)
    def selection_changed(self):
        self.flush_tags();self.flush_metadata();self._updating_selection=True
        rows=[x.data(Qt.UserRole) for x in self.grid.selectedItems()];self.selected=[x['id'] for x in rows]
        if not rows:
            self.inspector_stack.setCurrentIndex(0)
        elif len(rows)==1:
            self.inspector_stack.setCurrentIndex(1);row=rows[0]
            self.selection_label.setText(tr('Снимок'));self.preview.setPixmap(self.fit_pixmap(self.thumbnail(row['path']),self.preview.size()))
            source=tr(SOURCE_LABELS.get(row.get('source',''),row.get('source','')))
            collection=self.collection_names.get(row.get('collection_id',''),'')
            parts=[time.strftime('%d.%m.%Y · %H:%M',time.localtime(row['created'])),source]
            if collection:parts.append(collection)
            self.item_info.setText(' · '.join(parts))
            self.title_edit.setText(row['title']);self.tags_edit.setText(', '.join(row.get('tags',[])))
            notes=self.notes_drafts.get(row['id'],row['description'])
            self.description.setPlainText(notes);self.notes_count.setText(f'{len(notes)} / 4096');self.notes_clear.setEnabled(bool(notes));self.notes_status.setText(tr('Черновик не сохранён') if row['id'] in self.notes_drafts else '')
            favorite=bool(row.get('favorite'));self.favorite_button.setChecked(favorite);self.favorite_button.setToolTip(tr('Убрать из избранного') if favorite else tr('В избранное'))
            source_url=row.get('source_url') or '';self.discord_link.setVisible(bool(source_url));self.discord_link.setToolTip(source_url)
            sendable=row['status'] in ('inbox','failed','queued','sending','uncertain');self.discord_box.setVisible(sendable)
            self.send.setEnabled(row['status'] in ('inbox','failed'));self.retry.setVisible(row['status'] in ('failed','uncertain'));self.cancel.setVisible(row['status'] in ('queued','failed'))
            self.edit_button.setEnabled(True);self.crop_button.setEnabled(True);self.copy_text_button.setEnabled(bool(row.get('ocr_snippet')))
            self.trash_button.setEnabled(row['status'] not in ('sending','queued','uncertain'));self.trash_button.setToolTip(tr('Восстановить') if self.active_view=='trash' else tr('В корзину'))
            text=(row.get('ocr_snippet') or '').strip();self.ocr_label.setText(trf('Текст: {value}',value=text) if text else '');self.ocr_label.setVisible(bool(text))
            self.error_label.setText(tr(row['error']));self.error_label.setVisible(bool(self.error_label.text()))
            self.tags_edit.setPlaceholderText(tr('Теги через запятую'));self.tags_edit.setEnabled(True);self._tags_dirty=False
        else:
            self.inspector_stack.setCurrentIndex(2);self.multi_title.setText(trf('Выбрано: {count}',count=len(rows)))
            favorite=all(bool(row.get('favorite')) for row in rows);self.multi_favorite.setText(tr('Убрать из избранного') if favorite else tr('В избранное'));self.multi_trash.setText(tr('Восстановить') if self.active_view=='trash' else tr('В корзину'))
        self._updating_selection=False
        # The details panel only takes space while there is something to show,
        # so the grid gets the full width when nothing is selected.
        self.inspector.setVisible(bool(rows) or self.select_mode)
        self.inspector.verticalScrollBar().setValue(0)
        QTimer.singleShot(0,self.layout_cards)
    def metadata_edited(self):
        if self._updating_selection or not self.selected:return
        self._draft_ids=list(self.selected);self.metadata_timer.start(600)
        text=self.description.toPlainText()
        if len(self.selected)==1:self.notes_drafts[self.selected[0]]=text
        self.notes_count.setText(f'{len(text)} / 4096');self.notes_clear.setEnabled(bool(text));self.notes_status.setText(tr('Сохраняем…'))
    def clear_notes(self):
        if self._updating_selection or len(self.selected)!=1:return
        self.description.clear();self.metadata_edited();self.description.setFocus()
    def flush_metadata(self):
        self.commit_tags()
        if not self._draft_ids:return
        ids=self._draft_ids
        text=self.description.toPlainText()
        pending={item_id:self.notes_drafts.get(item_id,text) for item_id in ids}
        if any(len(value)>4096 for value in pending.values()):
            self.metadata_timer.stop();self.notes_status.setText(tr('Черновик не сохранён'));return self.notice('Описание длиннее 4096 символов.')
        self.metadata_timer.stop()
        try:
            for item_id,value in pending.items():self.library.update(item_id,title=self.title_edit.text(),description=value)
        except Exception as error:
            self.notes_status.setText(tr('Ошибка сохранения'));return self.notice(str(error),error=True)
        self._draft_ids=[]
        for item_id in ids:self.notes_drafts.pop(item_id,None)
        if len(self.selected)==1:
            value=pending.get(self.selected[0],text);self.notes_status.setText(tr('Сохранено'));self.notes_count.setText(f'{len(value)} / 4096');self.notes_clear.setEnabled(bool(value))
        for i in range(self.grid.count()):
            item=self.grid.item(i);row=item.data(Qt.UserRole)
            if row and row['id'] in ids:item.setData(Qt.UserRole,self.library.get(row['id']))
    def save_metadata(self):self._draft_ids=list(self.selected);self.flush_metadata();self.grid.viewport().update()
    def select_id(self,item_id):
        self.grid.clearSelection()
        for i in range(self.grid.count()):
            item=self.grid.item(i);row=item.data(Qt.UserRole)
            if row and row['id']==item_id:
                item.setSelected(True); self.grid.scrollToItem(item); break
    def notify(self,title,text):
        title=tr(title);text=tr(text)
        if self.tray and self.tray.isVisible(): self.tray.showMessage(title,text,QSystemTrayIcon.Information,3000)
        elif self.isVisible(): self.notice(f'{title}: {text}')
    def take(self,mode='capture'):
        if mode=='clipboard':
            self.import_clipboard(); return
        if mode=='region':
            self.start_region_capture(); return
        if getattr(self,'region_selector',None) is not None:
            return
        if mode=='quick' and not (self.config.get('quick_enabled') and self.config.get('quick_channel') and self.config.token()):
            self.notify('Быстрая отправка выключена','Включи её в настройках.'); return
        # Never include FrameDock itself in a capture, even when it is visible
        # but not the active window (for example after a global shortcut).
        self._capture_restore=bool(self.isVisible() and self.isActiveWindow())
        if self.isVisible():
            self.hide(); QTimer.singleShot(80,lambda:self.capture.take(mode))
        else:self.capture.take(mode)
    def start_region_capture(self):
        if self.region_selector is not None:
            self.region_selector.raise_();self.region_selector.activateWindow();return
        screen=QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        self._capture_restore=bool(self.isVisible() and self.isActiveWindow())
        if self.isVisible():
            self.hide(); QTimer.singleShot(80,lambda:self._open_region_selector(screen))
        else:self._open_region_selector(screen)
    def _open_region_selector(self,screen):
        try:
            image=kwin_capture('screen')
        except Exception:
            image=None
        if image is None or image.isNull():
            self.capture.take('region'); return
        selector=RegionSelector(screen,image,self.colors['accent'],tr('Выдели область · Esc — отмена'))
        selector.selected.connect(self._region_selected)
        selector.cancelled.connect(self._region_cancelled)
        self.region_selector=selector
        selector.showFullScreen()
        selector.raise_();selector.activateWindow()
    def _region_selected(self,image):
        self.region_selector=None
        folder=self.config.captures/QDateTime.currentDateTime().toString('yyyy-MM-dd')
        folder.mkdir(parents=True,exist_ok=True)
        target=folder/('Фрагмент_'+QDateTime.currentDateTime().toString('HH-mm-ss-zzz')+'_'+uuid.uuid4().hex[:6]+'.png')
        from PySide6.QtGui import QImageWriter
        writer=QImageWriter(str(target),b'png');writer.setQuality(85)
        if not writer.write(image):
            self.notify('Не удалось сохранить фрагмент','Проверь папку для снимков.');self._capture_restore=False;return
        item_id=self.library.add(target,'screenshot')
        self.refresh(force=True)
        if self.config.get('capture_notification'):self.notify('Фрагмент сохранён','Сохранено в неразобранных.')
        if self._capture_restore:self.bring_forward()
        self._capture_restore=False
    def _region_cancelled(self):
        self.region_selector=None
        if self._capture_restore:self.bring_forward()
        self._capture_restore=False
    def _clipboard_image(self):
        from PySide6.QtGui import QImage,QImageReader
        import base64,re,urllib.parse
        def load_file(text):
            text=str(text or '').strip()
            if not text: return None
            try:
                if text.startswith('file://'): text=urllib.parse.unquote(urllib.parse.urlparse(text).path)
                path=Path(text)
                if path.is_file() and path.suffix.lower() in IMAGE_EXT:
                    image=QImageReader(str(path)).read()
                    if image is not None and not image.isNull(): return image
            except Exception: pass
            return None
        def load_html(text):
            for source in re.findall(r'<img[^>]+src=["\']([^"\']+)["\']',str(text or ''),re.I):
                if source.startswith('data:image/') and ',' in source:
                    try:
                        image=QImage.fromData(base64.b64decode(source.split(',',1)[1]))
                        if not image.isNull(): return image
                    except Exception: pass
                else:
                    image=load_file(source)
                    if image is not None: return image
            return None
        def wl(types,args):
            if not shutil.which('wl-paste'): return None
            try:
                result=subprocess.run(['wl-paste',*args],capture_output=True,timeout=5,stdin=subprocess.DEVNULL)
                if result.returncode==0 and result.stdout:
                    image=QImage.fromData(result.stdout)
                    if not image.isNull(): return image
            except (OSError,subprocess.SubprocessError): pass
            return None
        if shutil.which('wl-paste'):
            try:
                listing=subprocess.run(['wl-paste','--list-types'],capture_output=True,text=True,timeout=3,stdin=subprocess.DEVNULL)
                available=[line.strip() for line in listing.stdout.splitlines() if line.strip()]
            except (OSError,subprocess.SubprocessError): available=[]
            for mime_type in ('image/png','image/jpeg','image/webp','image/bmp'):
                if mime_type in available:
                    image=wl(available,['--type',mime_type])
                    if image is not None: return image
            if 'text/uri-list' in available:
                try:
                    result=subprocess.run(['wl-paste','--no-newline','--type','text/uri-list'],capture_output=True,text=True,timeout=3,stdin=subprocess.DEVNULL)
                    for line in result.stdout.splitlines():
                        image=load_file(line)
                        if image is not None: return image
                except (OSError,subprocess.SubprocessError): pass
            if 'text/html' in available:
                try:
                    result=subprocess.run(['wl-paste','--no-newline','--type','text/html'],capture_output=True,text=True,timeout=3,stdin=subprocess.DEVNULL)
                    image=load_html(result.stdout)
                    if image is not None: return image
                except (OSError,subprocess.SubprocessError): pass
        if shutil.which('xclip'):
            for mime_type in ('image/png','image/jpeg'):
                try:
                    result=subprocess.run(['xclip','-selection','clipboard','-t',mime_type,'-o'],capture_output=True,timeout=3,stdin=subprocess.DEVNULL)
                    if result.returncode==0 and result.stdout:
                        image=QImage.fromData(result.stdout)
                        if not image.isNull(): return image
                except (OSError,subprocess.SubprocessError): pass
        mime=QApplication.clipboard().mimeData()
        if mime.hasImage():
            image=QApplication.clipboard().image()
            if not image.isNull(): return image
        if mime.hasUrls():
            for url in mime.urls():
                image=load_file(url.toLocalFile())
                if image is not None: return image
        if mime.hasHtml():
            image=load_html(mime.html())
            if image is not None: return image
        return None
    def import_clipboard(self):
        image=self._clipboard_image()
        if image is None or image.isNull():
            self.notify('В буфере нет изображения','Скопируй картинку и повтори.'); return
        folder=self.config.captures/QDateTime.currentDateTime().toString('yyyy-MM-dd')
        folder.mkdir(parents=True,exist_ok=True)
        target=folder/('Вставка_'+QDateTime.currentDateTime().toString('HH-mm-ss-zzz')+'_'+uuid.uuid4().hex[:6]+'.png')
        from PySide6.QtGui import QImageWriter
        writer=QImageWriter(str(target),b'png'); writer.setQuality(85)
        if not writer.write(image):
            self.notify('Не удалось вставить изображение','Проверь папку для снимков.'); return
        item_id=self.library.add(target,'clipboard')
        self.refresh(force=True)
        if self.config.get('capture_notification'):self.notify('Изображение вставлено','Сохранено в неразобранных.')
        return item_id
    def captured(self,item_id,review):
        self.refresh(force=True)
        if self.config.get('sound'):
            try:
                from PySide6.QtMultimedia import QSoundEffect
                if not hasattr(self,'click_sound'):
                    self.click_sound=QSoundEffect(self); self.click_sound.setSource(QUrl.fromLocalFile(str(Path(__file__).parent.parent/'assets/click.wav'))); self.click_sound.setVolume(.85)
                self.click_sound.play()
            except Exception: pass
        if self.config.get('capture_notification'): self.notify('Снимок сохранён','Найдёшь его в неразобранных.')
        if self.capture.mode=='quick':
            self.library.enqueue([item_id],self.config.get('quick_channel')); self.refresh(force=True)
            if hasattr(self,'network'):self.network.wake()
        if review:
            self.show_gallery('inbox'); self.select_id(item_id); self.bring_forward()
        elif getattr(self,'_capture_restore',False):
            self.bring_forward()
        self._capture_restore=False
    def bring_forward(self): self.showNormal(); self.raise_(); self.activateWindow()
    def cancel_selected(self): self.library.cancel(self.selected); self.refresh(force=True); self.notice('Снимки возвращены в неразобранные')
    def retry_selected(self):
        rows=[self.library.get(i) for i in self.selected]
        uncertain=[r for r in rows if r['status']=='uncertain']
        if uncertain:
            box=QMessageBox(self);box.setIcon(QMessageBox.Question);box.setWindowTitle(tr('Проверка доставки'))
            box.setText(tr('Сначала проверь канал Discord: сообщение могло уйти до обрыва соединения.\n\nПовторить отправку выбранных снимков? Если они уже есть в канале, возможен дубликат.'))
            confirm=box.addButton(tr('Повторить'),QMessageBox.YesRole);box.addButton(tr('Отмена'),QMessageBox.NoRole);box.setDefaultButton(confirm);box.exec()
            if box.clickedButton() is not confirm:return
        for r in rows:
            if r['status'] in ('failed','uncertain') and r['channel']:
                self.library.update(r['id'],status='queued',retry_at=0,error='')
        self.refresh(force=True)
    def trash_selected(self):
        if self.active_view=='trash': self.library.restore(self.selected)
        else:self.library.trash(self.selected)
        self.refresh(force=True)
    def open_image(self,item=None):
        if self.select_mode:return
        if item is not None:
            row=item.data(Qt.UserRole)
            if not row:return
            item_id=row['id']
        elif self.selected:item_id=self.selected[0]
        else:return
        cards=[self.grid.item(i).data(Qt.UserRole) for i in range(self.grid.count())]
        cards=[row for row in cards if row]
        paths=[row['path'] for row in cards]
        index=next((i for i,row in enumerate(cards) if row['id']==item_id),0)
        viewer=FullscreenImage(paths,index,self);viewer.showFullScreen();viewer.exec()
    def grid_context_menu(self,event):
        item=self.grid.itemAt(event.pos())
        if item is None or not item.data(Qt.UserRole):return
        if not item.isSelected():
            self.grid.clearSelection();item.setSelected(True)
        menu=QMenu(self)
        menu.addAction(tr('Открыть на весь экран'),lambda:self.open_image(item))
        menu.addAction(tr('Открыть внешним просмотрщиком'),lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(item.data(Qt.UserRole)['path'])))
        menu.addAction(tr('Редактировать'),self.edit_image)
        move=menu.addMenu(tr('В коллекцию'))
        none_action=move.addAction(tr('Без коллекции'));none_action.setCheckable(True);none_action.setChecked(not any(row.get('collection_id') for row in (self.library.get(i) for i in self.selected)));none_action.triggered.connect(lambda checked=False:self.move_selected_to_collection(''))
        move.addSeparator()
        for collection in self.library.collections():
            action=move.addAction(collection['name']);action.setCheckable(True);action.setChecked(all((self.library.get(i) or {}).get('collection_id')==collection['id'] for i in self.selected));action.triggered.connect(lambda checked=False,cid=collection['id']:self.move_selected_to_collection(cid))
        if self.active_view=='trash':menu.addAction(tr('Удалить навсегда'),lambda:self.empty_trash(self.selected))
        menu.addSeparator();menu.addAction(tr('Снять выделение'),self.grid.clearSelection)
        menu.exec(event.globalPos())
    def copy_image(self):
        if not self.selected:return
        image=load_image(self.library.get(self.selected[0])['path'])
        if image.isNull(): return self.notice('Файл не найден')
        QApplication.clipboard().setImage(image); self.notice('Изображение в буфере обмена')
    def copy_ocr_text(self):
        if len(self.selected)!=1:return
        text=self.library.ocr_text(self.selected[0])
        if not text:return self.notice('Текст на этом снимке не распознан.')
        QApplication.clipboard().setText(text);self.notice('Текст скопирован')
    def toggle_favorite(self):
        if len(self.selected)!=1:return
        row=self.library.get(self.selected[0])
        if not row:return
        value=0 if row.get('favorite') else 1
        self.library.update(row['id'],favorite=value)
        self.favorite_button.setChecked(bool(value));self.favorite_button.setToolTip(tr('Убрать из избранного') if value else tr('В избранное'))
        self.refresh(force=True)
    def open_source_link(self):
        if len(self.selected)!=1:return
        row=self.library.get(self.selected[0])
        if row and row.get('source_url'):QDesktopServices.openUrl(QUrl(row['source_url']))
    def edit_image(self):
        if len(self.selected)!=1:return self.notice('Выбери один снимок для редактора.')
        row=self.library.get(self.selected[0])
        if not row:return
        dialog=EditorDialog(row['path'],self.config,self.library,self)
        if dialog.exec()==QDialog.Accepted and dialog.saved_id:
            if row.get('collection_id'):self.library.set_collection([dialog.saved_id],row['collection_id'])
            if row.get('tags'):self.library.set_tags(dialog.saved_id,row['tags'])
            self.last_rendered_filter=None;self.refresh(force=True);self.select_id(dialog.saved_id);self.notice('Копия сохранена')
    def edit_path(self,path):
        row=next((row for row in self.library.rows('all') if row['path']==path),None)
        if not row:return
        self.selected=[row['id']];self.edit_image()
    def crop(self):
        if len(self.selected)!=1:return self.notice('Выбери один снимок для обрезки.')
        row=self.library.get(self.selected[0]); dialog=QDialog(self); dialog.setWindowTitle(tr('Обрезать · оригинал сохранится')); dialog.resize(960,660); dialog.setWindowIcon(self.windowIcon())
        v=QVBoxLayout(dialog); v.setContentsMargins(20,18,20,18); v.setSpacing(14); v.addWidget(label(tr('Выдели нужный фрагмент мышью. Будет создана отдельная копия.'),'muted'))
        canvas=CropCanvas(row['path']); canvas.set_accent(self.colors['accent']); v.addWidget(canvas,1)
        buttons=QDialogButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel); buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject)
        save=buttons.button(QDialogButtonBox.Save); save.setText(tr('Сохранить')); save.setObjectName('primary'); save.setDefault(True)
        save.style().unpolish(save); save.style().polish(save)
        buttons.button(QDialogButtonBox.Cancel).setText(tr('Отмена')); v.addWidget(buttons)
        if dialog.exec()==QDialog.Accepted:
            image=canvas.cropped()
            if image.isNull():return self.notice('Фрагмент не выделен. Оригинал сохранён.')
            target=self.config.captures/(tr('Фрагмент')+'_'+time.strftime('%Y-%m-%d_%H-%M-%S')+'_'+uuid.uuid4().hex[:6]+'.png')
            if not image.save(str(target)):return self.notice('Не удалось сохранить фрагмент.')
            item_id=self.library.add(target,'crop'); self.show_gallery('inbox'); self.select_id(item_id); self.notice('Фрагмент сохранён отдельным снимком')
    def choose_folder(self):
        directory=QFileDialog.getExistingDirectory(self,tr('Папка для новых снимков'),self.folder.text())
        if directory:self.folder.setText(directory)
    def save_headset(self):
        player=self.player.currentData() if self.player.currentIndex()>=0 and self.player.currentText()==self.player.itemText(self.player.currentIndex()) else self.player.currentText().strip()
        self.config.save(headset_enabled=self.headset_on.isChecked(),double_interval=self.interval.value(),volume_step=self.step.value(),up_action=self.up.currentData(),down_action=self.down.currentData(),player=player or 'auto')
        self.notice('Настройки G435 сохранены')
    def setup_device(self):
        script=Path(__file__).parent.parent/'setup-g435.sh'
        if not script.exists():return self.notice('Файл настройки G435 не найден.')
        if not shutil.which('pkexec'):return self.notice('Для настройки нужен pkexec (polkit).')
        self.notice('Запрашиваем системный доступ…')
        def perform():
            try:return subprocess.run(['pkexec','/bin/sh',str(script)],capture_output=True,text=True,timeout=180)
            except subprocess.TimeoutExpired:return None
            except OSError as error:return error
        def done(result):
            if result is None:return self.notice('Установка доступа не завершена. Правило доступно рядом с приложением.')
            if isinstance(result,OSError):return self.notice(str(result))
            if result.returncode==0:return self.notice('Правило установлено. Переподключи USB-приёмник G435.')
            if result.returncode in (126,127):return self.notice('Установка отменена или не разрешена.')
            self.notice('Установка доступа не завершена. Правило доступно рядом с приложением.')
        self.run_task(perform,done)
    def create_desktop_folder(self):
        from .install import desktop_folder
        try:path=desktop_folder(self.config)
        except OSError as error:return self.notice(str(error),error=True)
        self.notice(trf('Папка создана: {path}',path=path))
    def import_legacy(self):
        start=self.config.get('legacy_import_dir') or str(Path.home()/'Desktop'/'Important'/'Discord')
        if not Path(start).exists():start=str(Path.home())
        folder=QFileDialog.getExistingDirectory(self,tr('Выбери старую папку Discord'),start)
        if not folder:return
        self.config.save(legacy_import_dir=folder)
        self.notice('Копируем старые снимки и архив…')
        def perform():
            total=0
            for name,status in [('screenshots','inbox'),('hub_storage','inbox'),('archive','archived')]:
                total+=self.library.import_folder(Path(folder)/name,self.config.captures/'Import'/name,status)
            return total
        self.run_task(perform,lambda n:(self.refresh(force=True),self.notice(trf('Импортировано: {count}. Исходные файлы сохранены.',count=n))))
    def hideEvent(self,event):
        QPixmapCache.clear();self.scaled_thumbnails.clear();super().hideEvent(event)
    def keyPressEvent(self,event):
        if event.key()==Qt.Key_Escape:
            if self.stack.currentIndex()==self.pages.get('notes'):
                if self.notes_page.root_stack.currentWidget() is self.notes_page.editor:
                    self.notes_page.close_editor()
                elif self.notes_page.search.text():self.notes_page.search.clear()
                else:super().keyPressEvent(event)
                return
            if self.search.text():self.search.clear()
            elif self.selected:self.grid.clearSelection()
            else:super().keyPressEvent(event)
            return
        super().keyPressEvent(event)
    def closeEvent(self,event):
        if not self.services:
            self._closing_thumbnails=True;self.thumbnail_pool.clear();self.thumbnail_pool.waitForDone(10000);event.accept()
        elif self.closing:event.accept()
        elif self.tray_available:event.ignore(); self.hide()
        else:
            # Without a tray an ignored close would make the app unreachable.
            event.ignore(); self.quit()
    def save_geometry(self):
        if not self.services:return
        try:
            value=bytes(self.saveGeometry().toBase64()).decode()
            # A window that was never shown (started to tray) has no geometry yet.
            if value:self.config.save(window_geometry=value)
        except Exception:pass
    def install_shortcuts(self):
        def bind(sequence,callback):
            shortcut=QShortcut(QKeySequence(sequence),self);shortcut.setContext(Qt.WindowShortcut);shortcut.activated.connect(callback);return shortcut
        self.shortcut_objects=[bind('Ctrl+F',self.focus_search),bind('Ctrl+R',self.refresh_library),bind('Ctrl+N',self.new_note_shortcut)]
    def focus_search(self):
        if self.stack.currentIndex()==self.pages.get('notes'):
            if self.notes_page.root_stack.currentWidget() is self.notes_page.editor:
                self.notes_page.close_editor()
            self.notes_page.search.setFocus(Qt.ShortcutFocusReason);self.notes_page.search.selectAll();return
        self.show_page('gallery');self.search.setFocus(Qt.ShortcutFocusReason);self.search.selectAll()
    def new_note_shortcut(self):
        if self.stack.currentIndex()==self.pages.get('notes'):self.notes_page.new_note()
    def hide_toast(self):
        animation=QPropertyAnimation(self.toast_effect,b'opacity',self);animation.setDuration(150);animation.setStartValue(self.toast_effect.opacity())
        animation.setEndValue(0.0);animation.setEasingCurve(QEasingCurve.OutCubic)
        animation.finished.connect(lambda:self.toast.hide() if self.toast_effect.opacity()<0.05 else None)
        self.toast_hide_animation=animation;animation.start()
    def notice(self,text,error=False):
        if getattr(self,'toast_hide_animation',None):self.toast_hide_animation.stop()
        self.toast.setText(tr(text));self.toast.setProperty('error','true' if error else 'false')
        style=self.toast.style();style.unpolish(self.toast);style.polish(self.toast)
        self.toast.setFixedWidth(min(540,max(300,self.width()-160)));self.toast.adjustSize()
        x=(self.root.width()-self.toast.width())//2;y=self.root.height()-self.toast.height()-24
        self.toast.move(x,y+8);self.toast.show();self.toast.raise_()
        self.toast_effect.setOpacity(0.0)
        fade=QPropertyAnimation(self.toast_effect,b'opacity',self);fade.setDuration(170);fade.setStartValue(0.0);fade.setEndValue(1.0);fade.setEasingCurve(QEasingCurve.OutCubic)
        slide=QPropertyAnimation(self.toast,b'pos',self);slide.setDuration(190);slide.setStartValue(QPoint(x,y+8));slide.setEndValue(QPoint(x,y));slide.setEasingCurve(QEasingCurve.OutCubic)
        self.toast_animations=(fade,slide);fade.start();slide.start()
        self.toast_timer.start(3800)
    def enqueue(self):
        self.flush_metadata()
        if not self.config.token():self.show_page('settings');return self.notice('Добавь токен бота.')
        channel=self.channel.currentData()
        if not channel:return self.notice('Выбери канал.')
        if len(self.description.toPlainText())>4096:return self.notice('Описание длиннее 4096 символов.')
        ids=list(self.selected)
        if len(ids)>1 and not self.title_edit.text() and not self.description.toPlainText():
            for item_id in ids:
                row=self.library.get(item_id);self.library.enqueue([item_id],channel,row['title'],row['description'])
        else:self.library.enqueue(ids,channel,self.title_edit.text(),self.description.toPlainText())
        self.refresh(force=True)
        if hasattr(self,'network'):self.network.wake()
        self.notice('Добавлено в очередь')
    def save_settings(self):
        try:
            folder=Path(self.folder.text()).expanduser().resolve();folder.mkdir(parents=True,exist_ok=True)
            if not os.access(folder,os.W_OK):raise OSError()
            self.config.save(capture_dir=str(folder),capture_scope=self.scope.currentData(),sound=self.sound.isChecked(),capture_notification=self.capture_notifications.isChecked())
            from .install import set_autostart
            set_autostart(self.autostart.isChecked());self.notice('Сохранено')
        except OSError:self.notice('Нет доступа к папке.')
    def connect_discord(self):
        token=self.token_edit.text().strip();category=self.category_edit.text().strip();hub=self.hub_edit.text().strip()
        if not token or not category.isdigit() or (hub and not hub.isdigit()):return self.notice('Проверь токен и ID каналов.')
        self.config.save_token(token);self.config.save(category_id=category,hub_id=hub,hub_enabled=self.hub_on.isChecked(),quick_channel=self.quick.currentData() or '',quick_enabled=self.quick_on.isChecked())
        self.reload_channels()
        if hasattr(self,'network'):self.network.wake(reset_cooldown=True)
    def make_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray=None;self.tray_available=False;return
        self.tray=QSystemTrayIcon(icon(),self);self.tray.setToolTip(tr('Снимки'));menu=QMenu()
        menu.addAction(tr('Открыть'),self.bring_forward);menu.addSeparator();menu.addAction(tr('Снимок'),lambda:self.take('capture'));menu.addAction(tr('Фрагмент'),lambda:self.take('region'));menu.addAction(tr('Вставить из буфера'),lambda:self.take('clipboard'))
        menu.addSeparator();menu.addAction(tr('Обновить каналы'),lambda:self.reload_channels());menu.addAction(tr('Перезапустить'),self.restart);menu.addAction(tr('Выход'),self.quit);self.tray.setContextMenu(menu);self.tray.show()
        self.tray_available=QSystemTrayIcon.isSystemTrayAvailable()
        self.tray.activated.connect(lambda reason:self.bring_forward() if reason==QSystemTrayIcon.Trigger else None)
    def restart(self):self._restart_requested=True;self.quit()
    def quit(self):
        if getattr(self,'notes_page',None):self.notes_page.save_on_exit()
        self.flush_metadata();self.save_geometry();self.timer.stop();self._closing_thumbnails=True;self.thumbnail_pool.clear()
        if getattr(self,'discord_import_worker',None) and self.discord_import_worker.isRunning():
            self.discord_import_worker.stop()
        if hasattr(self,'network'):
            self.scan_timer.stop();self.network.stop();self.headset.stop();self.shortcuts.close();self.hide();self.shutdown_timer=QTimer(self)
            def finish():
                import_running=bool(getattr(self,'discord_import_worker',None) and self.discord_import_worker.isRunning())
                if not self.network.isRunning() and not self.headset.isRunning() and not self.tasks and not self.capture.busy and self.thumbnail_pool.activeThreadCount()==0 and not import_running:
                    self.shutdown_timer.stop();self.finish_quit()
            self.shutdown_timer.timeout.connect(finish);self.shutdown_timer.start(100)
        else:
            self.thumbnail_pool.waitForDone(10000);self.finish_quit()
    def finish_quit(self):
        if self._restart_requested:
            import sys
            from PySide6.QtCore import QProcess
            QProcess.startDetached(sys.executable,[str(Path(__file__).parent.parent/'run.py'),'--wait-for-exit',str(os.getpid())])
        self.closing=True
        if self.tray:self.tray.hide()
        self.library.close()
        QApplication.quit()

def QProcessStart(program,args):
    from PySide6.QtCore import QProcess
    QProcess.startDetached(program,args)
