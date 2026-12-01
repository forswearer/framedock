"""Frozen-screen region selector used by the region capture shortcut."""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget


class RegionSelector(QWidget):
    selected = Signal(object)
    cancelled = Signal()

    def __init__(self, screen, image: QImage, accent='#e8b06a', hint=''):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.screen = screen
        self.image = image
        self.pixmap = QPixmap.fromImage(image)
        self.accent = QColor(accent)
        self.hint = hint
        self.start = None
        self.current = None
        self._done = False
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setGeometry(screen.geometry())

    # ---------- lifecycle ----------
    def showEvent(self, event):
        super().showEvent(event)
        self.setScreen(self.screen)
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.ActiveWindowFocusReason)
        self.grabKeyboard()

    def closeEvent(self, event):
        if not self._done:
            self._done = True
            self.cancelled.emit()
        super().closeEvent(event)

    def _finish(self, crop):
        if self._done: return
        self._done = True
        self.releaseKeyboard()
        self.close()
        self.selected.emit(crop)

    def cancel(self):
        if self._done: return
        self._done = True
        self.releaseKeyboard()
        self.close()
        self.cancelled.emit()

    # ---------- input ----------
    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self.cancel(); return
        if event.button() == Qt.LeftButton:
            self.start = event.position().toPoint()
            self.current = self.start
            self.update()

    def mouseMoveEvent(self, event):
        if self.start is not None:
            self.current = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self.start is None:
            return
        self.current = event.position().toPoint()
        rect = QRect(self.start, self.current).normalized().intersected(self.rect())
        self.start = None
        if rect.width() < 4 or rect.height() < 4:
            self.cancel(); return
        sx = self.image.width() / max(1, self.width())
        sy = self.image.height() / max(1, self.height())
        source = QRect(round(rect.x() * sx), round(rect.y() * sy),
                       round(rect.width() * sx), round(rect.height() * sy))
        source = source.intersected(QRect(0, 0, self.image.width(), self.image.height()))
        if source.width() < 2 or source.height() < 2:
            self.cancel(); return
        self._finish(self.image.copy(source))

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Escape, Qt.Key_Backspace):
            self.cancel()
        else:
            super().keyPressEvent(event)

    # ---------- painting ----------
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.drawPixmap(self.rect(), self.pixmap)
        painter.fillRect(self.rect(), QColor(8, 10, 16, 138))
        rect = None
        if self.start is not None and self.current is not None:
            rect = QRect(self.start, self.current).normalized().intersected(self.rect())
        if rect is not None and rect.width() > 1 and rect.height() > 1:
            sx = self.image.width() / max(1, self.width())
            sy = self.image.height() / max(1, self.height())
            source = QRect(round(rect.x() * sx), round(rect.y() * sy),
                           round(rect.width() * sx), round(rect.height() * sy))
            painter.drawPixmap(rect, self.pixmap, source)
            painter.setPen(QPen(self.accent, 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(rect.adjusted(0, 0, -1, -1))
            label = f'{source.width()} × {source.height()}'
            font = QFont('Inter'); font.setPixelSize(12); font.setBold(True)
            painter.setFont(font)
            metrics = painter.fontMetrics()
            width = metrics.horizontalAdvance(label) + 18
            box = QRect(rect.left(), max(8, rect.top() - 30), width, 24)
            if box.right() > self.width() - 8:
                box.moveRight(self.width() - 8)
            painter.setPen(Qt.NoPen); painter.setBrush(QColor(20, 23, 31, 220))
            painter.drawRoundedRect(box, 7, 7)
            painter.setPen(QColor(240, 235, 225))
            painter.drawText(box, Qt.AlignCenter, label)

        if self.hint:
            font = QFont('Inter'); font.setPixelSize(13); font.setWeight(QFont.Medium)
            painter.setFont(font)
            metrics = painter.fontMetrics()
            width = metrics.horizontalAdvance(self.hint) + 34
            box = QRect((self.width() - width) // 2, 22, width, 34)
            painter.setPen(Qt.NoPen); painter.setBrush(QColor(18, 21, 29, 230))
            painter.drawRoundedRect(box, 10, 10)
            painter.setPen(QColor(235, 232, 225))
            painter.drawText(box, Qt.AlignCenter, self.hint)
        painter.end()
