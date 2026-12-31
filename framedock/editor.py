"""Small, self-contained screenshot editor.

It works on a copy of the loaded image and never modifies the original file.
The first version keeps the tool set intentionally small: rectangle, arrow,
text and pixelation for hiding sensitive details.
"""
from __future__ import annotations

import time
import uuid
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPalette, QPen
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QPushButton, QToolButton, QVBoxLayout, QWidget)

from .core import load_image
from .design import dot_icon, glyph
from .i18n import tr

ANNOTATION_COLORS = ['#ff6464', '#e8b06a', '#5fd0c0', '#f4f1ea']


def _button(text, callback, primary=False):
    widget = QPushButton(text)
    widget.setCursor(Qt.PointingHandCursor)
    if primary:
        widget.setObjectName('primary')
    widget.clicked.connect(callback)
    return widget


class EditorCanvas(QWidget):
    def __init__(self, image, parent=None):
        super().__init__(parent)
        self.image = image
        self.background = None
        self.annotations = []
        self.history = []
        self.tool = 'rect'
        self.color = ANNOTATION_COLORS[0]
        self.drag_start = None
        self.drag_end = None
        self.setMinimumSize(640, 420)
        self.setCursor(Qt.CrossCursor)
        self.setMouseTracking(True)

    def set_tool(self, tool):
        self.tool = tool
        self.setCursor(Qt.IBeamCursor if tool == 'text' else Qt.CrossCursor)

    def set_color(self, color):
        self.color = color

    def has_annotations(self):
        return bool(self.annotations)

    def undo(self):
        if self.history:
            self.annotations = self.history.pop()
            self.update()

    def reset(self):
        if self.annotations:
            self.history.append([dict(item) for item in self.annotations])
            self.annotations = []
            self.update()

    def _image_rect(self):
        if self.image.isNull():
            return QRectF()
        available = QRectF(self.rect()).adjusted(14, 14, -14, -14)
        scale = min(available.width() / self.image.width(), available.height() / self.image.height())
        width, height = self.image.width() * scale, self.image.height() * scale
        return QRectF(available.x() + (available.width() - width) / 2,
                      available.y() + (available.height() - height) / 2, width, height)

    def _to_image(self, point):
        rect = self._image_rect()
        if rect.isEmpty() or not rect.contains(point):
            return None
        return QPointF((point.x() - rect.x()) / rect.width() * self.image.width(),
                       (point.y() - rect.y()) / rect.height() * self.image.height())

    def _mapped(self, rect, point):
        return QPointF(rect.x() + point.x() / self.image.width() * rect.width(),
                       rect.y() + point.y() / self.image.height() * rect.height())

    def _mapped_rect(self, rect, x1, y1, x2, y2):
        left, right = sorted((x1, x2))
        top, bottom = sorted((y1, y2))
        return QRectF(self._mapped(rect, QPointF(left, top)),
                      self._mapped(rect, QPointF(right, bottom)))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor(self.background) if self.background else self.palette().color(QPalette.Window))
        image_rect = self._image_rect()
        if image_rect.isEmpty():
            return
        painter.drawImage(image_rect, self.image)
        for annotation in self.annotations:
            self._paint_annotation(painter, image_rect, annotation)
        if self.drag_start is not None and self.drag_end is not None:
            preview = {'kind': self.tool, 'x1': self.drag_start.x(), 'y1': self.drag_start.y(),
                       'x2': self.drag_end.x(), 'y2': self.drag_end.y(), 'color': self.color}
            self._paint_annotation(painter, image_rect, preview, preview=True)

    def _paint_annotation(self, painter, image_rect, annotation, preview=False):
        kind = annotation['kind']
        color = QColor(annotation.get('color') or self.color)
        pen = QPen(color, 3)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        if kind in ('rect', 'pixelate', 'redact'):
            rect = self._mapped_rect(image_rect, annotation['x1'], annotation['y1'],
                                     annotation['x2'], annotation['y2'])
            if kind == 'pixelate':
                painter.setBrush(QColor(color.red(), color.green(), color.blue(), 28))
                pen.setStyle(Qt.DashLine)
                painter.setPen(pen)
            elif kind == 'redact':
                painter.setBrush(QColor('#000000'))
                painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(rect, 3, 3)
        elif kind == 'arrow':
            start = self._mapped(image_rect, QPointF(annotation['x1'], annotation['y1']))
            end = self._mapped(image_rect, QPointF(annotation['x2'], annotation['y2']))
            painter.drawLine(start, end)
            length = ((end.x() - start.x()) ** 2 + (end.y() - start.y()) ** 2) ** 0.5
            if length > 4:
                dx, dy = (end.x() - start.x()) / length, (end.y() - start.y()) / length
                size = min(18, length * 0.35)
                left = QPointF(end.x() - dx * size - dy * size * 0.55,
                               end.y() - dy * size + dx * size * 0.55)
                right = QPointF(end.x() - dx * size + dy * size * 0.55,
                                end.y() - dy * size - dx * size * 0.55)
                painter.setBrush(color)
                painter.drawPolygon([end, left, right])
        elif kind == 'text':
            point = self._mapped(image_rect, QPointF(annotation['x1'], annotation['y1']))
            font = QFont(self.font())
            font.setPixelSize(max(14, min(64, int(self.image.height() * 0.032))))
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(color)
            painter.drawText(point, annotation.get('text', ''))

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        point = self._to_image(event.position())
        if point is None:
            return
        if self.tool == 'text':
            text, ok = QInputDialog.getText(self, tr('Текст'), tr('Текст на изображении'), QLineEdit.Normal, '')
            if ok and text.strip():
                self.annotations.append({'kind': 'text', 'x1': point.x(), 'y1': point.y(),
                                         'x2': point.x(), 'y2': point.y(), 'text': text.strip(), 'color': self.color})
                self.history.append([dict(item) for item in self.annotations[:-1]])
                self.update()
            return
        self.drag_start = point
        self.drag_end = point
        self.update()

    def mouseMoveEvent(self, event):
        if self.drag_start is None:
            return
        point = self._to_image(event.position())
        if point is not None:
            self.drag_end = point
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self.drag_start is None:
            return
        point = self._to_image(event.position())
        if point is not None:
            self.drag_end = point
        start, end = self.drag_start, self.drag_end
        self.drag_start = self.drag_end = None
        if start is not None and end is not None:
            distance = ((end.x() - start.x()) ** 2 + (end.y() - start.y()) ** 2) ** 0.5
            if distance > 3:
                annotation = {'kind': self.tool, 'x1': start.x(), 'y1': start.y(),
                              'x2': end.x(), 'y2': end.y(), 'color': self.color}
                self.annotations.append(annotation)
                self.history.append([dict(item) for item in self.annotations[:-1]])
        self.update()

    def render_result(self):
        output = self.image.convertToFormat(QImage.Format.Format_ARGB32)
        # Apply destructive raster effects before opening the annotation painter.
        # Opening a second QPainter on the same image silently breaks pixelation.
        for annotation in self.annotations:
            if annotation['kind'] == 'pixelate':
                left, right = sorted((int(annotation['x1']), int(annotation['x2'])))
                top, bottom = sorted((int(annotation['y1']), int(annotation['y2'])))
                self._pixelate(output, QRectF(left, top, right - left, bottom - top))
        painter = QPainter(output)
        painter.setRenderHint(QPainter.Antialiasing)
        for annotation in self.annotations:
            kind = annotation['kind']
            color = QColor(annotation.get('color') or self.color)
            if kind == 'pixelate':
                left, right = sorted((int(annotation['x1']), int(annotation['x2'])))
                top, bottom = sorted((int(annotation['y1']), int(annotation['y2'])))
                pen = QPen(color, 2, Qt.DashLine)
                painter.setPen(pen)
                painter.setBrush(Qt.NoBrush)
                painter.drawRect(QRectF(left, top, right - left, bottom - top))
            elif kind == 'redact':
                left, right = sorted((int(annotation['x1']), int(annotation['x2'])))
                top, bottom = sorted((int(annotation['y1']), int(annotation['y2'])))
                painter.setPen(Qt.NoPen);painter.setBrush(QColor('#000000'))
                painter.drawRect(QRectF(left, top, right - left, bottom - top))
            elif kind in ('rect', 'arrow', 'text'):
                pen = QPen(color, 3)
                pen.setCapStyle(Qt.RoundCap)
                pen.setJoinStyle(Qt.RoundJoin)
                painter.setPen(pen)
                if kind == 'rect':
                    left, right = sorted((annotation['x1'], annotation['x2']))
                    top, bottom = sorted((annotation['y1'], annotation['y2']))
                    painter.setBrush(Qt.NoBrush)
                    painter.drawRoundedRect(QRectF(left, top, right - left, bottom - top), 3, 3)
                elif kind == 'arrow':
                    start = QPointF(annotation['x1'], annotation['y1'])
                    end = QPointF(annotation['x2'], annotation['y2'])
                    painter.drawLine(start, end)
                    length = ((end.x() - start.x()) ** 2 + (end.y() - start.y()) ** 2) ** 0.5
                    if length > 4:
                        dx, dy = (end.x() - start.x()) / length, (end.y() - start.y()) / length
                        size = min(18, length * 0.35)
                        painter.setBrush(color)
                        painter.drawPolygon([end,
                            QPointF(end.x() - dx * size - dy * size * 0.55, end.y() - dy * size + dx * size * 0.55),
                            QPointF(end.x() - dx * size + dy * size * 0.55, end.y() - dy * size - dx * size * 0.55)])
                elif kind == 'text':
                    font = QFont(self.font())
                    font.setPixelSize(max(18, min(72, int(self.image.height() * 0.032))))
                    font.setBold(True)
                    painter.setFont(font)
                    painter.drawText(QPointF(annotation['x1'], annotation['y1']), annotation.get('text', ''))
        painter.end()
        return output

    @staticmethod
    def _pixelate(image, rect):
        rect = rect.intersected(QRectF(0, 0, image.width(), image.height()))
        if rect.width() < 4 or rect.height() < 4:
            return
        block = max(8, min(24, min(rect.width(), rect.height()) // 7))
        small = image.copy(rect.toRect()).scaled(max(1, int(rect.width()) // block),
                                                 max(1, int(rect.height()) // block),
                                                 Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        painter = QPainter(image)
        painter.drawImage(rect, small)
        painter.end()


class EditorDialog(QDialog):
    def __init__(self, path, config, library, parent=None):
        super().__init__(parent)
        self.config = config
        self.library = library
        self.colors = getattr(parent, 'colors', None) or {}
        self.saved_id = None
        self.setWindowTitle(tr('Редактор'))
        self.setWindowIcon(parent.windowIcon() if parent else self.windowIcon())
        self.resize(1100, 760)
        image = load_image(path)
        self.canvas = EditorCanvas(image, self)
        self.canvas.background = self.colors.get('bg')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(12)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        toolbar_label = QLabel(tr('Инструменты'))
        toolbar_label.setObjectName('muted')
        toolbar.addWidget(toolbar_label)
        self.tool_buttons = {}
        icon_color = self.colors.get('text') or ('#f4f1ea' if self.palette().color(QPalette.Window).lightness() < 128 else '#22211d')
        for tool, icon, label in [('rect', 'rect', 'Прямоугольник'), ('arrow', 'arrow', 'Стрелка'),
                                  ('redact', 'rect', 'Скрыть'), ('pixelate', 'pixelate', 'Пикселизация'), ('text', 'text', 'Текст')]:
            widget = QToolButton()
            widget.setObjectName('iconButton')
            widget.setFixedSize(38, 38)
            widget.setIcon(glyph(icon, icon_color))
            widget.setIconSize(QSize(20, 20))
            widget.setCheckable(True)
            widget.setToolTip(tr(label))
            widget.clicked.connect(lambda checked=False, value=tool: self.choose_tool(value))
            toolbar.addWidget(widget)
            self.tool_buttons[tool] = widget
        toolbar.addSpacing(10)
        toolbar.addWidget(QLabel(tr('Цвет')))
        self.color_buttons = []
        for color in ANNOTATION_COLORS:
            widget = QToolButton()
            widget.setObjectName('iconButton')
            widget.setFixedSize(30, 30)
            widget.setIcon(dot_icon(color, 12))
            widget.setIconSize(QSize(15, 15))
            widget.setCheckable(True)
            widget.setToolTip(color)
            widget.clicked.connect(lambda checked=False, value=color: self.choose_color(value))
            toolbar.addWidget(widget)
            self.color_buttons.append((color, widget))
        toolbar.addStretch()
        self.undo_button = _button(tr('Отменить'), self.canvas.undo)
        self.reset_button = _button(tr('Сбросить'), self.canvas.reset)
        toolbar.addWidget(self.undo_button)
        toolbar.addWidget(self.reset_button)
        outer.addLayout(toolbar)
        outer.addWidget(self.canvas, 1)
        footer = QHBoxLayout()
        footer.addStretch()
        footer.addWidget(_button(tr('Отмена'), self.reject))
        footer.addWidget(_button(tr('Сохранить копию'), self.save_copy, True))
        outer.addLayout(footer)
        self.choose_tool('rect')
        self.choose_color(ANNOTATION_COLORS[0])

    def choose_tool(self, tool):
        self.canvas.set_tool(tool)
        for key, button in self.tool_buttons.items():
            button.setChecked(key == tool)

    def choose_color(self, color):
        self.canvas.set_color(color)
        for value, button in self.color_buttons:
            button.setChecked(value == color)

    def save_copy(self):
        image = self.canvas.render_result()
        if image.isNull():
            return
        folder = self.config.captures / time.strftime('%Y-%m-%d')
        folder.mkdir(parents=True, exist_ok=True)
        name = 'edit-' + time.strftime('%H-%M-%S') + '-' + uuid.uuid4().hex[:6] + '.png'
        target = folder / name
        if not image.save(str(target), 'PNG'):
            return
        self.saved_id = self.library.add(target, source='edit')
        self.accept()
