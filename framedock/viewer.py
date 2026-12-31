"""In-window image viewer.

The viewer opens over the gallery instead of in a separate window: the
backdrop fades in and the picture grows out of the card that was opened.
Zoom works like a chat client's image preview: press and hold the left
button to magnify at the cursor, move while holding to look around, release
to zoom back out.  The wheel zooms smoothly and keeps the zoom; holding the
button then pans.  A click outside the picture (or Esc) closes the viewer,
shrinking the picture back into its card.  All motion runs at the display's
refresh rate (see ``motion.Tween``).  Neighbouring images are decoded in the
background, so arrow keys switch instantly.
"""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import (QEasingCurve, QObject, QPointF, QRectF, QRunnable, QSize, QSizeF,
                            QThreadPool, QTimer, QUrl, Qt, Signal)
from PySide6.QtGui import QColor, QDesktopServices, QImage, QImageIOHandler, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QToolButton, QWidget

from .design import glyph
from .i18n import tr
from .motion import Tween

MAX_ZOOM = 8.0
CACHE_SIZE = 6
OPEN_MS = 210
ZOOM_MS = 170


class _Loaded(QObject):
    done = Signal(str, QImage)
    scaled = Signal(object, QImage)


class _Scale(QRunnable):
    """Smoothly rescale an image off the UI thread."""
    def __init__(self, key, image, size, signals):
        super().__init__()
        self.key, self.image, self.size, self.signals = key, image, size, signals

    def run(self):
        self.signals.scaled.emit(self.key, self.image.scaled(self.size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))


class _Load(QRunnable):
    def __init__(self, path, signals):
        super().__init__()
        self.path = path
        self.signals = signals

    def run(self):
        reader = QImageReader(self.path)
        reader.setAutoTransform(True)
        self.signals.done.emit(self.path, reader.read())


def _lerp(a, b, t):
    return a + (b - a) * t


def _lerp_rect(a, b, t):
    return QRectF(_lerp(a.x(), b.x(), t), _lerp(a.y(), b.y(), t),
                  _lerp(a.width(), b.width(), t), _lerp(a.height(), b.height(), t))


class ImageViewer(QWidget):
    """Overlay viewer living inside the main window."""
    closed = Signal()

    def __init__(self, owner, paths, index=0, ids=None, can_trash=False, source_rect=None):
        super().__init__(owner.root if owner is not None and hasattr(owner, 'root') else None)
        self.owner = owner
        self.paths = list(paths)
        self.ids = list(ids) if ids else []
        self.index = max(0, min(index, len(self.paths) - 1)) if self.paths else 0
        self.can_trash = bool(can_trash and self.ids)
        self.trashed = []
        self.changed_library = False
        self.closing = False
        self.source_rect = QRectF(source_rect) if source_rect is not None else None

        self.pixmap = QPixmap()
        self.full = False
        self.pixels = QSizeF()
        self.cache = OrderedDict()
        self.pending = set()
        self.loader = _Loaded(self)
        self.loader.done.connect(self._loaded)
        self.loader.scaled.connect(self._scaled)
        self.scaling = None

        # View state: fit, or an absolute zoom where 1.0 means one image pixel
        # per logical pixel.  While zoomed the picture follows the cursor.
        self.fit = True
        self.zoom = 1.0
        self.cursor = QPointF()
        self.rendered = QPixmap()
        self.render_key = None
        self.press = None
        self.holding = False
        self.hold_zoomed = False
        self.double_clicked = False

        self.progress = 0.0
        self.image_alpha = 1.0
        self.open_anim = Tween(self)
        self.open_anim.valueChanged.connect(self._set_progress)
        self.open_anim.finished.connect(self._open_finished)
        self.zoom_anim = Tween(self)
        self.zoom_anim.setDuration(ZOOM_MS)
        self.zoom_anim.setEasingCurve(QEasingCurve.OutCubic)
        self.zoom_anim.valueChanged.connect(self._set_zoom)
        self.zoom_target = 1.0
        self.zoom_anim.finished.connect(lambda: self._finish_zoom(self.zoom_target))
        self.fade_anim = Tween(self)
        self.fade_anim.setDuration(140)
        self.fade_anim.valueChanged.connect(self._set_alpha)

        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        # The window behind is captured once and painted by the viewer itself,
        # so Qt does not have to redraw the whole gallery on every frame.
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.backdrop = QPixmap()
        self._build_chrome()
        if self.parentWidget() is not None:
            self.parentWidget().installEventFilter(self)
            self.setGeometry(self.parentWidget().rect())
        self.show_image()

    # ----------------------------------------------------------- chrome
    def _tool(self, icon, tip, callback):
        button = QToolButton(self)
        button.setObjectName('viewerTool')
        button.setIcon(glyph(icon, '#e8eaf2', 20))
        button.setIconSize(QSize(20, 20))
        button.setFixedSize(38, 38)
        button.setToolTip(tip)
        button.setAccessibleName(tip)
        button.setCursor(Qt.PointingHandCursor)
        button.setFocusPolicy(Qt.NoFocus)
        button.clicked.connect(callback)
        return button

    def _build_chrome(self):
        style = ('QToolButton#viewerTool{background:rgba(20,22,30,170);border:1px solid rgba(255,255,255,28);border-radius:19px;padding:0}'
                 'QToolButton#viewerTool:hover{background:rgba(48,52,68,230);border-color:rgba(255,255,255,60)}'
                 'QToolButton#viewerNav{background:rgba(20,22,30,150);border:0;border-radius:22px;color:#e8eaf2;font-size:22px;padding:0}'
                 'QToolButton#viewerNav:hover{background:rgba(48,52,68,230)}'
                 'QLabel#viewerCaption{background:rgba(20,22,30,190);color:#e8eaf2;border-radius:14px;padding:7px 16px;font-size:13px}')
        self.setStyleSheet(style)
        self.toolbar = QWidget(self)
        bar = QHBoxLayout(self.toolbar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)
        self.favorite_tool = self._tool('star', tr('В избранное') + ' (F)', self.toggle_favorite)
        bar.addWidget(self.favorite_tool)
        bar.addWidget(self._tool('copy', tr('Копировать изображение') + ' (C)', self.copy))
        bar.addWidget(self._tool('edit', tr('Редактировать копию'), self.edit_current))
        bar.addWidget(self._tool('external', tr('Открыть внешним просмотрщиком'), self.open_external))
        self.trash_tool = self._tool('trash', tr('В корзину') + ' (Del)', self.trash_current)
        self.trash_tool.setVisible(self.can_trash)
        bar.addWidget(self.trash_tool)
        bar.addSpacing(6)
        bar.addWidget(self._tool('close', tr('Закрыть') + ' (Esc)', self.close_viewer))
        self.toolbar.adjustSize()
        self.prev_button = QToolButton(self)
        self.next_button = QToolButton(self)
        for button, text, delta in ((self.prev_button, '‹', -1), (self.next_button, '›', 1)):
            button.setObjectName('viewerNav')
            button.setText(text)
            button.setFixedSize(44, 44)
            button.setCursor(Qt.PointingHandCursor)
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(lambda checked=False, d=delta: self.step(d))
        self.caption = QLabel(self)
        self.caption.setObjectName('viewerCaption')
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hint_timer = QTimer(self)
        self.hint_timer.setSingleShot(True)
        self.hint_timer.timeout.connect(self.update_caption)
        self._chrome_visible(False)

    def _chrome_visible(self, visible):
        many = len(self.paths) > 1
        self.toolbar.setVisible(visible)
        self.caption.setVisible(visible)
        self.prev_button.setVisible(visible and many)
        self.next_button.setVisible(visible and many)

    def _place_chrome(self):
        self.toolbar.adjustSize()
        self.toolbar.move(self.width() - self.toolbar.width() - 20, 18)
        self.prev_button.move(18, (self.height() - 44) // 2)
        self.next_button.move(self.width() - 62, (self.height() - 44) // 2)
        self.caption.adjustSize()
        self.caption.move((self.width() - self.caption.width()) // 2, self.height() - self.caption.height() - 18)

    # ----------------------------------------------------------- open / close
    def capture_backdrop(self):
        parent = self.parentWidget()
        if parent is None:
            self.backdrop = QPixmap()
            return
        was_visible = self.isVisible()
        if was_visible:
            self.hide()
        self.backdrop = parent.grab()
        if was_visible:
            self.show()

    def open(self):
        self.setGeometry(self.parentWidget().rect() if self.parentWidget() else self.geometry())
        self.capture_backdrop()
        self.show()
        self.raise_()
        self.setFocus(Qt.OtherFocusReason)
        self.cursor = QPointF(self.width() / 2, self.height() / 2)
        self.open_anim.stop()
        self.open_anim.setDuration(OPEN_MS)
        self.open_anim.setEasingCurve(QEasingCurve.OutCubic)
        self.open_anim.setStartValue(0.0)
        self.open_anim.setEndValue(1.0)
        self.open_anim.start()

    def _set_progress(self, value):
        self.progress = float(value)
        self.update()

    def _open_finished(self):
        if self.closing:
            self.hide()
            if self.parentWidget() is not None:
                self.parentWidget().removeEventFilter(self)
            self.closed.emit()
            self.deleteLater()
            return
        self._place_chrome()
        self._chrome_visible(True)
        self.update_caption()

    def close_viewer(self):
        if self.closing:
            return
        self.closing = True
        self.zoom_anim.stop()
        self._chrome_visible(False)
        # Shrink back into the card of the image being shown, if it is visible.
        self.source_rect = None
        if self.owner is not None and self.ids and hasattr(self.owner, 'card_rect_for'):
            rect = self.owner.card_rect_for(self.ids[self.index] if self.ids else None, self)
            if rect is not None:
                self.source_rect = QRectF(rect)
        self.fit = True
        self.open_anim.stop()
        self.open_anim.setDuration(170)
        self.open_anim.setEasingCurve(QEasingCurve.InOutCubic)
        self.open_anim.setStartValue(self.progress)
        self.open_anim.setEndValue(0.0)
        self.open_anim.start()

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() == event.Type.Resize:
            self.setGeometry(watched.rect())
            QTimer.singleShot(0, self.capture_backdrop)
        return False

    # ----------------------------------------------------------- images
    def current_path(self):
        return self.paths[self.index] if self.paths else ''

    def show_image(self):
        self.fit = True
        self.zoom_anim.stop()
        self.rendered = QPixmap()
        self.render_key = None
        path = self.current_path()
        image = self.cache.get(path)
        if image is not None:
            self.cache.move_to_end(path)
            self.pixmap = QPixmap.fromImage(image)
            self.full = True
        else:
            # Show the cached thumbnail at once; the full image replaces it
            # as soon as it is decoded.
            thumb = self.owner.thumbnail(path) if self.owner is not None and hasattr(self.owner, 'thumbnail') and path else QPixmap()
            self.pixmap = QPixmap(thumb) if thumb is not None else QPixmap()
            self.full = False
            self.pixels = self._read_pixels(path) if path else QSizeF()
            self._request(path)
        self._preload()
        self.update_caption()
        self.update()

    def _request(self, path):
        if not path or path in self.pending or path in self.cache:
            return
        self.pending.add(path)
        QThreadPool.globalInstance().start(_Load(path, self.loader))

    def _preload(self):
        if len(self.paths) < 2:
            return
        for delta in (1, -1):
            self._request(self.paths[(self.index + delta) % len(self.paths)])

    def _loaded(self, path, image):
        self.pending.discard(path)
        if image.isNull():
            if path == self.current_path():
                self.full = True
                if not Path(path).exists():
                    self.pixmap = QPixmap()
                self.update()
            return
        self.cache[path] = image
        self.cache.move_to_end(path)
        while len(self.cache) > CACHE_SIZE:
            self.cache.popitem(last=False)
        if path == self.current_path() and not self.full:
            self.pixmap = QPixmap.fromImage(image)
            self.full = True
            self.rendered = QPixmap()
            self.render_key = None
            self.update_caption()
            self.update()

    def wait_loaded(self, timeout=3000):
        """Block until the current image is decoded (used by tests)."""
        QThreadPool.globalInstance().waitForDone(timeout)
        QApplication.processEvents()

    def step(self, delta):
        if not self.paths or self.closing:
            return
        self.index = (self.index + delta) % len(self.paths)
        self.show_image()
        self.fade_anim.stop()
        self.fade_anim.setStartValue(0.35)
        self.fade_anim.setEndValue(1.0)
        self.fade_anim.start()

    def _set_alpha(self, value):
        self.image_alpha = float(value)
        self.update()

    # ----------------------------------------------------------- geometry
    def image_pixels(self):
        """Size of the full image in pixels, also while only the thumbnail is shown."""
        if self.pixmap.isNull():
            return QSizeF(0, 0)
        if self.full or self.pixels.isEmpty():
            return QSizeF(self.pixmap.size())
        return self.pixels

    def _read_pixels(self, path):
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        size = reader.size()
        if not size.isValid():
            return QSizeF()
        if reader.transformation().value & QImageIOHandler.Transformation.TransformationRotate90.value:
            size = size.transposed()
        return QSizeF(size)

    def area(self):
        return QRectF(self.rect()).adjusted(24, 70, -24, -70)

    def fit_scale(self):
        size = self.image_pixels()
        area = self.area()
        if size.isEmpty() or area.isEmpty():
            return 1.0
        return min(1.0 / self.dpr(), area.width() / size.width(), area.height() / size.height())

    def dpr(self):
        return self.devicePixelRatioF() or 1.0

    def effective_scale(self):
        return self.fit_scale() if self.fit else self.zoom

    def image_rect(self, scale=None):
        size = self.image_pixels()
        scale = self.effective_scale() if scale is None else scale
        width, height = size.width() * scale, size.height() * scale
        if self.fit or scale <= self.fit_scale() + 1e-9:
            area = self.area()
            return QRectF(area.center().x() - width / 2, area.center().y() - height / 2, width, height)
        # Zoomed: the picture follows the cursor, so every part of it can be
        # reached by moving the mouse towards that edge.
        x = (self.width() - width) / 2
        y = (self.height() - height) / 2
        if width > self.width():
            rel = (self.cursor.x() / max(1, self.width()))
            x = -(width - self.width()) * min(1, max(0, rel))
        if height > self.height():
            rel = (self.cursor.y() / max(1, self.height()))
            y = -(height - self.height()) * min(1, max(0, rel))
        return QRectF(x, y, width, height)

    def zoom_to(self, scale, animate=True):
        if self.pixmap.isNull():
            return
        target = max(min(self.fit_scale(), 1.0 / self.dpr()) * .5, min(MAX_ZOOM, scale))
        start = self.effective_scale()
        if target <= self.fit_scale() + 1e-6:
            target = self.fit_scale()
        self.zoom_anim.stop()
        if not animate:
            self._finish_zoom(target)
            return
        self.fit = False
        self.zoom = start
        self.zoom_anim.setStartValue(start)
        self.zoom_anim.setEndValue(target)
        self.zoom_target = target
        self.prepare_scaled(target)
        self.zoom_anim.start()

    def prepare_scaled(self, scale):
        """Start rescaling the full image for *scale* in the background."""
        if not self.full or self.pixmap.isNull():
            return
        dpr = self.dpr()
        size = self.image_pixels()
        physical = QSize(max(1, round(size.width() * scale * dpr)), max(1, round(size.height() * scale * dpr)))
        if physical.width() * physical.height() > 24_000_000 or scale * dpr >= 2.0:
            return
        key = (self.pixmap.cacheKey(), physical.width(), physical.height())
        if key == self.render_key or key == self.scaling:
            return
        image = self.cache.get(self.current_path())
        if image is None:
            return
        self.scaling = key
        QThreadPool.globalInstance().start(_Scale(key, image, physical, self.loader))

    def _scaled(self, key, image):
        if key != self.scaling:
            return
        self.scaling = None
        if key[0] != self.pixmap.cacheKey() or image.isNull():
            return
        pix = QPixmap.fromImage(image)
        pix.setDevicePixelRatio(self.dpr())
        self.rendered = pix
        self.render_key = key
        self.update()

    def _set_zoom(self, value):
        self.fit = False
        self.zoom = float(value)
        self.update_caption()
        self.update()

    def _finish_zoom(self, target):
        if abs(target - self.fit_scale()) < 1e-6:
            self.fit = True
        else:
            self.fit = False
            self.zoom = target
        self.update_caption()
        self.update()

    def fit_image(self):
        self.zoom_to(self.fit_scale())

    def zoom_actual(self):
        self.zoom_to(1.0 / self.dpr())

    def zoom_by(self, factor):
        current = self.zoom_anim.endValue() if self.zoom_anim.state() == Tween.Running else self.effective_scale()
        self.zoom_to(float(current) * factor)

    def toggle_zoom(self):
        if self.fit:
            self.zoom_to(self.hold_scale())
        else:
            self.fit_image()

    # ----------------------------------------------------------- painting
    def render_pixmap(self, size):
        dpr = self.dpr()
        physical = QSize(max(1, round(size.width() * dpr)), max(1, round(size.height() * dpr)))
        key = (self.pixmap.cacheKey(), physical.width(), physical.height())
        if key == self.render_key:
            return self.rendered
        downscale = physical.width() < self.pixmap.width() and physical.height() < self.pixmap.height()
        # Moderate upscales are cached too (up to ~24 MP), so panning a held
        # zoom only copies pixels instead of rescaling the image every frame.
        if downscale or physical.width() * physical.height() <= 24_000_000:
            scaled = self.pixmap.scaled(physical, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            scaled.setDevicePixelRatio(dpr)
            self.rendered = scaled
        else:
            self.rendered = self.pixmap
        self.render_key = key
        return self.rendered

    def paintEvent(self, event):
        p = QPainter(self)
        t = self.progress
        if not self.backdrop.isNull():
            p.drawPixmap(0, 0, self.backdrop)
        else:
            p.fillRect(self.rect(), QColor(6, 7, 11))
        p.fillRect(self.rect(), QColor(6, 7, 11, round(228 * t)))
        if self.pixmap.isNull():
            if t > .5:
                p.setPen(QColor('#98a2b8'))
                p.drawText(self.rect(), Qt.AlignCenter, tr('Файл не найден'))
            return
        target = self.image_rect()
        if t < 1.0:
            start = self.source_rect
            if start is None or start.isEmpty():
                start = QRectF(target.center().x() - target.width() * .46, target.center().y() - target.height() * .46,
                               target.width() * .92, target.height() * .92)
            else:
                # Keep the image's proportions while it grows out of the card.
                fitted = QSizeF(target.size()).scaled(start.size(), Qt.KeepAspectRatio)
                start = QRectF(start.center().x() - fitted.width() / 2, start.center().y() - fitted.height() / 2,
                               fitted.width(), fitted.height())
            target = _lerp_rect(start, target, t)
        # Without a card to grow from, the picture fades in instead.
        fade = 1.0 if self.source_rect is not None else min(1.0, .25 + t * .75)
        p.setOpacity(fade * self.image_alpha)
        scale = target.width() / max(1.0, self.image_pixels().width())
        animating = t < 1.0 or self.zoom_anim.state() == Tween.Running
        if scale * self.dpr() >= 2.0 and not animating:
            # Large zoom: show crisp pixels instead of a blurred upscale.
            p.drawPixmap(target, self.pixmap, QRectF(self.pixmap.rect()))
        elif animating:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(target, self.pixmap, QRectF(self.pixmap.rect()))
        else:
            pix = self.render_pixmap(target.size())
            if pix is not self.pixmap:
                # Already at screen size: a plain copy of the visible part.
                p.drawPixmap(target.topLeft(), pix)
            else:
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawPixmap(target, pix, QRectF(pix.rect()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.render_key = None
        if self.toolbar.isVisible():
            self._place_chrome()

    # ----------------------------------------------------------- input
    def mouseMoveEvent(self, event):
        # The picture only moves while the button is held, like a magnifier.
        if self.holding:
            self.cursor = event.position()
            self.update()
        elif not self.closing:
            self.setCursor(Qt.PointingHandCursor if self.image_rect().contains(event.position()) else Qt.ArrowCursor)
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.press = event.position()
            if not self.closing and self.image_rect().contains(event.position()):
                self.holding = True
                self.cursor = event.position()
                zooming_out = self.zoom_anim.state() == Tween.Running and self.zoom_target <= self.fit_scale() + 1e-6
                self.hold_zoomed = self.fit or zooming_out
                if self.hold_zoomed:
                    self.zoom_to(self.hold_scale())
                self.setCursor(Qt.ClosedHandCursor)
        elif event.button() == Qt.BackButton:
            self.step(-1)
        elif event.button() == Qt.ForwardButton:
            self.step(1)
        elif event.button() == Qt.RightButton:
            self.close_viewer()
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self.press is None:
            return
        moved = (event.position() - self.press).manhattanLength()
        self.press = None
        if self.holding:
            self.holding = False
            self.setCursor(Qt.PointingHandCursor)
            if self.hold_zoomed and not self.double_clicked:
                self.fit_image()
            self.hold_zoomed = False
            self.double_clicked = False
        elif moved <= 6 and not self.closing:
            # A click beside the picture zooms out first, then closes.
            if not self.fit:
                self.fit_image()
            else:
                self.close_viewer()
        event.accept()

    def hold_scale(self):
        """Magnification while the button is held: enough to read small text."""
        return min(MAX_ZOOM, max(self.fit_scale() * 2.2, 1.0 / self.dpr()))

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and not self.closing and self.image_rect().contains(event.position()):
            self.holding = False
            self.hold_zoomed = False
            self.double_clicked = True
            self.cursor = event.position()
            self.zoom_actual()
        event.accept()

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if delta:
            self.cursor = event.position()
            self.zoom_by(1.2 if delta > 0 else 1 / 1.2)
        event.accept()

    def keyPressEvent(self, event):
        key = event.key()
        mods = event.modifiers()
        if key in (Qt.Key_Escape, Qt.Key_Space):
            self.close_viewer()
        elif key in (Qt.Key_Right, Qt.Key_Down, Qt.Key_PageDown):
            self.step(1)
        elif key in (Qt.Key_Left, Qt.Key_Up, Qt.Key_PageUp):
            self.step(-1)
        elif key == Qt.Key_Home:
            self.step(-self.index)
        elif key == Qt.Key_End:
            self.step(len(self.paths) - 1 - self.index)
        elif key in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom_by(1.25)
        elif key == Qt.Key_Minus:
            self.zoom_by(.8)
        elif key == Qt.Key_0:
            self.fit_image()
        elif key == Qt.Key_1:
            self.zoom_actual()
        elif key == Qt.Key_Delete:
            self.trash_current()
        elif key == Qt.Key_F and not mods:
            self.toggle_favorite()
        elif key == Qt.Key_C and mods in (Qt.NoModifier, Qt.ControlModifier):
            self.copy()
        elif key == Qt.Key_E and not mods:
            self.edit_current()
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    # ----------------------------------------------------------- actions
    def update_caption(self, hint=''):
        if not hasattr(self, 'caption'):
            return
        star = ''
        favorite = False
        if self.ids and self.owner is not None:
            try:
                row = self.owner.library.get(self.ids[self.index])
            except Exception:
                # The library can disappear under a viewer that is still
                # closing (for example when the window shuts down).
                row = None
            favorite = bool(row and row.get('favorite'))
            star = '★  ' if favorite else ''
        if hasattr(self, 'favorite_tool'):
            self.favorite_tool.setIcon(glyph('star', '#f4c46a' if favorite else '#e8eaf2', 20))
        parts = [f'{star}{self.index + 1} / {len(self.paths)}' if self.paths else '0 / 0']
        if self.paths:
            parts.append(Path(self.current_path()).name)
            parts.append(f'{round(self.effective_scale() * self.dpr() * 100)}%')
        text = hint or '   ·   '.join(parts)
        self.caption.setText(text)
        self.caption.adjustSize()
        if self.caption.isVisible():
            self._place_chrome()

    def flash(self, text):
        self.update_caption(tr(text))
        self.hint_timer.start(1400)

    def toggle_favorite(self):
        if not self.ids or self.owner is None:
            return
        row = self.owner.library.get(self.ids[self.index])
        if not row:
            return
        value = 0 if row.get('favorite') else 1
        self.owner.library.update(row['id'], favorite=value)
        self.changed_library = True
        self.flash('Добавлено в избранное' if value else 'Убрано из избранного')

    def trash_current(self):
        if not self.can_trash or not self.paths or self.closing:
            return
        item_id = self.ids.pop(self.index)
        self.paths.pop(self.index)
        self.owner.library.trash([item_id])
        self.trashed.append(item_id)
        self.changed_library = True
        if not self.paths:
            self.close_viewer()
            return
        self.index %= len(self.paths)
        self.show_image()
        self.flash('Перемещено в корзину')

    def copy(self):
        if self.pixmap.isNull():
            return
        path = self.current_path()
        image = self.cache.get(path)
        if image is None:
            reader = QImageReader(path)
            reader.setAutoTransform(True)
            image = reader.read()
        if image.isNull():
            return
        QApplication.clipboard().setImage(image)
        self.flash('Изображение в буфере обмена')

    def edit_current(self):
        if not self.paths:
            return
        path = self.current_path()
        self.close_viewer()
        if self.owner is not None:
            QTimer.singleShot(200, lambda: self.owner.edit_path(path))

    def open_external(self):
        if self.paths:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.current_path()))
