"""Notes UI: a card-based home screen and a clean full-page editor."""
from __future__ import annotations

from PySide6.QtCore import QDate, QDateTime, QLocale, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QPainter, QPainterPath, QPen,
                           QTextBlockFormat, QTextCharFormat, QTextCursor,
                           QTextListFormat)
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QScrollArea, QStackedWidget, QStyle, QStyledItemDelegate,
    QTextEdit, QToolButton, QVBoxLayout, QWidget)

from .design import dot_icon, glyph
from .i18n import get_language, tr, trf
from .notes import NotesError, NotesStore

CANVAS_COLORS = ['#e8b06a', '#5fd0c0', '#8ab4f8', '#f08a8a', '#a78bfa']


def _label(text, style=''):
    widget = QLabel(text)
    if style: widget.setObjectName(style)
    widget.setWordWrap(True)
    return widget


def _button(text, callback, primary=False):
    widget = QPushButton(text)
    widget.setCursor(Qt.PointingHandCursor)
    if primary:
        widget.setObjectName('primary')
    widget.clicked.connect(callback)
    return widget


def _mode_button(text, tip, icon, callback):
    widget = QToolButton()
    widget.setObjectName('noteMode')
    widget.setText(text)
    widget.setProperty('glyph', icon)
    widget.setIcon(glyph(icon, '#8f95a5', 15))
    widget.setIconSize(QSize(15, 15))
    widget.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    widget.setToolTip(tip)
    widget.setAccessibleName(tip)
    widget.setCheckable(True)
    widget.setMinimumWidth(88)
    widget.setFixedHeight(30)
    widget.setCursor(Qt.PointingHandCursor)
    widget.clicked.connect(callback)
    return widget


def _tool(text, tip, callback, checkable=False, icon=None, object_name='noteTool'):
    widget = QToolButton()
    widget.setObjectName(object_name)
    if icon:
        widget.setProperty('glyph', icon)
        widget.setIcon(glyph(icon, '#8f95a5', 17))
        widget.setIconSize(QSize(17, 17))
    else:
        widget.setText(text)
    widget.setToolTip(tip)
    widget.setAccessibleName(tip)
    widget.setCheckable(checkable)
    widget.setFixedSize(32, 30)
    widget.setCursor(Qt.PointingHandCursor)
    widget.clicked.connect(callback)
    return widget


def _date_label(stamp):
    locale = QLocale(QLocale.Russian if get_language() == 'ru' else QLocale.English)
    moment = QDateTime.fromSecsSinceEpoch(int(stamp or 0))
    pattern = 'd MMM' if moment.date().year() == QDate.currentDate().year() else 'd MMM yyyy'
    return locale.toString(moment, pattern)


def _wrap_lines(text, metrics, width, limit):
    lines = []
    current = ''
    for word in str(text or '').split():
        candidate = (current + ' ' + word).strip()
        if metrics.horizontalAdvance(candidate) <= width:
            current = candidate
        else:
            if current: lines.append(current)
            current = word
            if len(lines) >= limit: return lines[:limit]
    if current and len(lines) < limit:
        lines.append(current)
    return lines


class NoteCardDelegate(QStyledItemDelegate):
    """A rounded note card with a bold title, preview, date and tag chips."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.colors = {
            'card': '#262b38', 'line': '#3a4152', 'text': '#ece9e2', 'muted': '#9aa0b0',
            'accent': '#e8b06a', 'soft': 'rgba(232,176,106,38)',
        }

    def set_colors(self, colors):
        self.colors = dict(colors)
        self.parent().viewport().update()

    def sizeHint(self, option, index):
        return QSize(252, 188)

    def paint(self, painter, option, index):
        colors = self.colors
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        rect = option.rect.adjusted(4, 4, -4, -4)
        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)
        background = QColor(colors['card'])
        if hovered: background = background.lighter(108)
        border = QColor(colors['accent']) if selected else QColor(colors['line'])
        painter.setPen(QPen(border, 1.5 if selected else 1))
        painter.setBrush(background)
        painter.drawRoundedRect(rect, 14, 14)

        pinned = bool(index.data(Qt.UserRole + 3))
        if pinned:
            painter.setPen(Qt.NoPen); painter.setBrush(QColor(colors['accent']))
            painter.drawEllipse(QPointF(rect.right() - 17, rect.top() + 18), 4, 4)

        left = rect.left() + 16
        width = rect.width() - 32
        title = str(index.data(Qt.DisplayRole) or tr('Без названия'))
        font = QFont(option.font); font.setPixelSize(15); font.setBold(True)
        painter.setFont(font); painter.setPen(QColor(colors['text']))
        title = painter.fontMetrics().elidedText(title, Qt.ElideRight, width - 18)
        painter.drawText(QRectF(left, rect.top() + 13, width - 18, 22),
                         Qt.AlignLeft | Qt.AlignVCenter, title)

        snippet = str(index.data(Qt.UserRole + 2) or '')
        drawing = int(index.data(Qt.UserRole + 6) or 0)
        if not snippet and drawing:
            snippet = tr('Рисунок')
        font.setBold(False); font.setPixelSize(12)
        painter.setFont(font); painter.setPen(QColor(colors['muted']))
        metrics = painter.fontMetrics()
        y = rect.top() + 43
        for line in _wrap_lines(snippet or tr('Пустая заметка'), metrics, width, 3):
            painter.drawText(QRectF(left, y, width, 17), Qt.AlignLeft | Qt.AlignVCenter, line)
            y += 17

        footer_y = rect.bottom() - 25
        font.setPixelSize(10); painter.setFont(font)
        painter.setPen(QColor(colors['muted']))
        footer_metrics = painter.fontMetrics()
        date = _date_label(index.data(Qt.UserRole + 5))
        painter.drawText(QRectF(left, footer_y, width, 18), Qt.AlignLeft | Qt.AlignVCenter, date)
        if drawing:
            painter.setPen(QColor(colors['accent']))
            painter.drawText(QRectF(left + footer_metrics.horizontalAdvance(date) + 8, footer_y, 20, 18),
                             Qt.AlignLeft | Qt.AlignVCenter, '✎')

        tags = list(index.data(Qt.UserRole + 4) or [])
        x = rect.right() - 16
        for tag in reversed(tags[:2]):
            text = '#' + str(tag)
            chip_width = footer_metrics.horizontalAdvance(text) + 15
            chip = QRectF(x - chip_width, footer_y - 1, chip_width, 19)
            painter.setPen(Qt.NoPen); painter.setBrush(QColor(colors['accent']))
            painter.setOpacity(.16); painter.drawRoundedRect(chip, 9, 9); painter.setOpacity(1)
            painter.setPen(QColor(colors['accent']))
            painter.drawText(chip, Qt.AlignCenter, text)
            x -= chip_width + 5
        painter.restore()


class NotesTextEdit(QTextEdit):
    """QTextEdit with clickable checklist markers and a quiet placeholder."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('noteBody')
        self.setAcceptRichText(True)
        self.setPlaceholderText(tr('Начни писать…'))
        self.setFont(QFont('Inter', 13))

    def insert_checklist(self):
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.StartOfBlock)
        cursor.insertText('☐ ')
        self.setTextCursor(cursor)

    def toggle_checklist(self):
        cursor = self.textCursor()
        block = cursor.block()
        text = block.text()
        position = block.position()
        if text.startswith('☐ ') or text.startswith('☑ '):
            cursor.setPosition(position)
            cursor.movePosition(QTextCursor.Right, QTextCursor.KeepAnchor, 1)
            cursor.insertText('☑' if text[0] == '☐' else '☐')
            self.setTextCursor(cursor)
        else:
            self.insert_checklist()

    def mouseReleaseEvent(self, event):
        cursor = self.cursorForPosition(event.position().toPoint())
        block = cursor.block()
        if cursor.positionInBlock() <= 2 and block.text()[:1] in ('☐', '☑'):
            self.toggle_checklist()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class InfiniteCanvas(QWidget):
    """Vector canvas with unlimited pan/zoom; strokes use world coordinates."""

    changed = Signal()
    zoom_changed = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.strokes = []
        self.scale = 1.0
        self.offset = QPointF(24, 24)
        self.tool = 'pen'
        self.color = CANVAS_COLORS[0]
        self.pen_width = 3
        self.background = None
        self.grid = None
        self.drag = None
        self.pan = None
        self.setMinimumSize(420, 320)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.CrossCursor)

    def set_strokes(self, data):
        if isinstance(data, dict):
            self.strokes = list(data.get('strokes') or [])
        elif isinstance(data, list):
            self.strokes = list(data)
        else:
            self.strokes = []
        self.reset_zoom()

    def drawing(self):
        return {'version': 1, 'strokes': self.strokes}

    def set_tool(self, tool):
        self.tool = tool
        self.setCursor(Qt.OpenHandCursor if tool == 'hand' else Qt.CrossCursor)

    def set_color(self, color):
        self.color = color

    def _world(self, point):
        return QPointF((point.x() - self.offset.x()) / self.scale,
                       (point.y() - self.offset.y()) / self.scale)

    def _screen(self, point):
        return QPointF(self.offset.x() + point.x() * self.scale,
                       self.offset.y() + point.y() * self.scale)

    def _world_rect(self, stroke):
        if stroke.get('kind') == 'text':
            point = QPointF(stroke.get('x', 0), stroke.get('y', 0))
            size = float(stroke.get('size', 18))
            width = max(40, len(str(stroke.get('text', ''))) * size * .58)
            return QRectF(point.x(), point.y() - size, width, size * 1.4)
        points = []
        if stroke.get('kind') == 'stroke':
            points = [QPointF(x, y) for x, y in stroke.get('points', [])]
        else:
            points = [QPointF(stroke.get('x1', 0), stroke.get('y1', 0)),
                      QPointF(stroke.get('x2', 0), stroke.get('y2', 0))]
        if not points:
            return QRectF()
        left = min(point.x() for point in points); right = max(point.x() for point in points)
        top = min(point.y() for point in points); bottom = max(point.y() for point in points)
        return QRectF(left, top, right - left, bottom - top).normalized()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), self.background or self.palette().color(self.backgroundRole()))
        step = 40.0
        while step * self.scale < 18:
            step *= 2
        grid_color = QColor(self.grid or '#303846'); grid_color.setAlpha(90)
        painter.setPen(QPen(grid_color, 1))
        left = (0 - self.offset.x()) / self.scale; right = (self.width() - self.offset.x()) / self.scale
        top = (0 - self.offset.y()) / self.scale; bottom = (self.height() - self.offset.y()) / self.scale
        start_x = int(left // step) * step; start_y = int(top // step) * step
        x = start_x
        while x <= right:
            painter.drawLine(self._screen(QPointF(x, top)), self._screen(QPointF(x, bottom)))
            x += step
        y = start_y
        while y <= bottom:
            painter.drawLine(self._screen(QPointF(left, y)), self._screen(QPointF(right, y)))
            y += step
        painter.save()
        painter.translate(self.offset)
        painter.scale(self.scale, self.scale)
        for stroke in self.strokes:
            self._paint_stroke(painter, stroke)
        if self.drag:
            self._paint_stroke(painter, self.drag)
        painter.restore()

    def _paint_stroke(self, painter, stroke):
        kind = stroke.get('kind')
        color = QColor(stroke.get('color') or self.color)
        width = max(.5, float(stroke.get('width', self.pen_width)) / max(self.scale, .2))
        pen = QPen(color, width)
        pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen); painter.setBrush(Qt.NoBrush)
        if kind == 'stroke':
            points = stroke.get('points', [])
            if len(points) > 1:
                path = QPainterPath(QPointF(*points[0]))
                for point in points[1:]:
                    path.lineTo(QPointF(*point))
                painter.drawPath(path)
        elif kind == 'rect':
            rect = QRectF(QPointF(stroke.get('x1', 0), stroke.get('y1', 0)),
                          QPointF(stroke.get('x2', 0), stroke.get('y2', 0))).normalized()
            painter.drawRect(rect)
        elif kind == 'arrow':
            start = QPointF(stroke.get('x1', 0), stroke.get('y1', 0))
            end = QPointF(stroke.get('x2', 0), stroke.get('y2', 0))
            painter.drawLine(start, end)
            length = ((end.x() - start.x()) ** 2 + (end.y() - start.y()) ** 2) ** .5
            if length > 4:
                dx, dy = (end.x() - start.x()) / length, (end.y() - start.y()) / length
                size = max(10, min(24, length * .25))
                painter.setBrush(color)
                painter.drawPolygon([end,
                    QPointF(end.x() - dx * size - dy * size * .5, end.y() - dy * size + dx * size * .5),
                    QPointF(end.x() - dx * size + dy * size * .5, end.y() - dy * size - dx * size * .5)])
        elif kind == 'text':
            font = QFont('Inter'); font.setPixelSize(max(10, int(stroke.get('size', 18))))
            painter.setFont(font); painter.setPen(color)
            painter.drawText(QPointF(stroke.get('x', 0), stroke.get('y', 0)), str(stroke.get('text', '')))

    def mousePressEvent(self, event):
        if event.button() == Qt.MiddleButton or (event.button() == Qt.LeftButton and self.tool == 'hand'):
            self.pan = (event.position(), QPointF(self.offset))
            self.setCursor(Qt.ClosedHandCursor); event.accept(); return
        if event.button() != Qt.LeftButton:
            return
        point = self._world(event.position())
        if self.tool == 'text':
            text, ok = QInputDialog.getText(self, tr('Текст на холсте'), tr('Текст'), QLineEdit.Normal, '')
            if ok and text.strip():
                self.strokes.append({'kind': 'text', 'x': point.x(), 'y': point.y(),
                                     'text': text.strip(), 'color': self.color, 'size': 18})
                self.changed.emit(); self.update()
            return
        if self.tool == 'eraser':
            self._erase(point); return
        if self.tool == 'pen':
            self.drag = {'kind': 'stroke', 'points': [[point.x(), point.y()]],
                         'color': self.color, 'width': self.pen_width}
        else:
            self.drag = {'kind': self.tool, 'x1': point.x(), 'y1': point.y(),
                         'x2': point.x(), 'y2': point.y(), 'color': self.color, 'width': self.pen_width}
        self.update()

    def mouseMoveEvent(self, event):
        if self.pan:
            start, original = self.pan
            self.offset = original + (event.position() - start)
            self.update(); event.accept(); return
        if not self.drag:
            return
        point = self._world(event.position())
        if self.drag['kind'] == 'stroke':
            self.drag['points'].append([point.x(), point.y()])
        else:
            self.drag['x2'] = point.x(); self.drag['y2'] = point.y()
        self.update()

    def mouseReleaseEvent(self, event):
        if self.pan:
            self.pan = None; self.setCursor(Qt.OpenHandCursor if self.tool == 'hand' else Qt.CrossCursor); return
        if not self.drag:
            return
        stroke = self.drag; self.drag = None
        if stroke['kind'] == 'stroke' and len(stroke.get('points', [])) < 2:
            self.update(); return
        self.strokes.append(stroke); self.changed.emit(); self.update()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
            before = self._world(event.position())
            self.scale = max(.15, min(5.0, self.scale * factor))
            self.offset = event.position() - QPointF(before.x() * self.scale, before.y() * self.scale)
            self.zoom_changed.emit(self.scale); self.update(); event.accept(); return
        delta = event.angleDelta()
        self.offset += QPointF(delta.x() / 2, delta.y() / 2)
        self.update(); event.accept()

    def reset_zoom(self):
        self.scale = 1.0
        self.offset = QPointF(24, 24)
        self.zoom_changed.emit(self.scale)
        self.update()

    def keyPressEvent(self, event):
        if event.modifiers() & Qt.ControlModifier and event.key() in (Qt.Key_0, Qt.Key_Home):
            self.reset_zoom(); event.accept(); return
        super().keyPressEvent(event)

    @staticmethod
    def _segment_distance(point, start, end):
        dx = end.x() - start.x(); dy = end.y() - start.y()
        if dx == 0 and dy == 0:
            return ((point.x() - start.x()) ** 2 + (point.y() - start.y()) ** 2) ** .5
        t = ((point.x() - start.x()) * dx + (point.y() - start.y()) * dy) / (dx * dx + dy * dy)
        t = max(0.0, min(1.0, t))
        return ((point.x() - (start.x() + t * dx)) ** 2 + (point.y() - (start.y() + t * dy)) ** 2) ** .5

    def _erase(self, point):
        threshold = 10 / max(self.scale, .2)
        for index in range(len(self.strokes) - 1, -1, -1):
            stroke = self.strokes[index]
            hit = False
            kind = stroke.get('kind')
            if kind == 'stroke':
                points = [QPointF(x, y) for x, y in stroke.get('points', [])]
                if len(points) == 1:
                    hit = self._segment_distance(point, points[0], points[0]) <= threshold
                else:
                    hit = any(self._segment_distance(point, points[i], points[i + 1]) <= threshold
                              for i in range(len(points) - 1))
            elif kind in ('rect', 'arrow'):
                start = QPointF(stroke.get('x1', 0), stroke.get('y1', 0))
                end = QPointF(stroke.get('x2', 0), stroke.get('y2', 0))
                if kind == 'arrow':
                    hit = self._segment_distance(point, start, end) <= threshold
                else:
                    corners = [start, QPointF(end.x(), start.y()), end, QPointF(start.x(), end.y())]
                    hit = any(self._segment_distance(point, corners[i], corners[(i + 1) % 4]) <= threshold
                              for i in range(4))
            else:
                rect = self._world_rect(stroke)
                hit = rect.adjusted(-threshold, -threshold, threshold, threshold).contains(point)
            if hit:
                del self.strokes[index]; self.changed.emit(); self.update(); return

    def undo(self):
        if self.strokes:
            self.strokes.pop(); self.changed.emit(); self.update()

    def clear(self):
        if self.strokes:
            self.strokes = []; self.changed.emit(); self.update()


class NotesPage(QWidget):
    lock_requested = Signal()

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.store = NotesStore(config.root)
        self.current_note_id = None
        self.current_filter = None
        self._loading = False
        self._empty_mode = 'new'
        self._autosave = QTimer(self)
        self._autosave.setSingleShot(True)
        self._autosave.timeout.connect(self.save_note)
        self._build()
        self.refresh_filters()
        self.refresh_notes()
        if self.store.recovered:
            self.editor_status.setText(tr('Повреждённый файл заметок сохранён; создан новый.'))

    # ---------- construction ----------
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.root_stack = QStackedWidget()
        outer.addWidget(self.root_stack)
        self.home = self._make_home()
        self.editor = self._make_editor()
        self.root_stack.addWidget(self.home)
        self.root_stack.addWidget(self.editor)
        self.root_stack.setCurrentWidget(self.home)

    def _make_home(self):
        page = QWidget()
        layout = QVBoxLayout(page); layout.setContentsMargins(0, 10, 0, 0); layout.setSpacing(16)
        header = QHBoxLayout(); header.setSpacing(10)
        header.addWidget(_label(tr('Заметки'), 'title'))
        self.count_label = _label('', 'sectionhint')
        header.addWidget(self.count_label, 0, Qt.AlignVCenter)
        header.addStretch()
        self.search = QLineEdit(); self.search.setPlaceholderText(tr('Поиск по заметкам'))
        self.search.setClearButtonEnabled(True); self.search.setMaximumWidth(290)
        self.search.textChanged.connect(self.refresh_notes)
        header.addWidget(self.search)
        self.new_note_button = _button(tr('Новая заметка'), self.new_note, True)
        header.addWidget(self.new_note_button)
        self.home_lock = _tool('', tr('Заблокировать'), self.lock_requested.emit, icon='lock')
        header.addWidget(self.home_lock)
        layout.addLayout(header)

        self.filters_scroll = QScrollArea()
        self.filters_scroll.setWidgetResizable(True)
        self.filters_scroll.setFixedHeight(46)
        self.filters_scroll.setFrameShape(QFrame.NoFrame)
        self.filters_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.filters_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.filters_widget = QWidget()
        self.filters_layout = QHBoxLayout(self.filters_widget)
        self.filters_layout.setContentsMargins(0, 0, 0, 0); self.filters_layout.setSpacing(8)
        self.filters_scroll.setWidget(self.filters_widget)
        self.filter_group = QButtonGroup(self); self.filter_group.setExclusive(True)
        layout.addWidget(self.filters_scroll)

        self.home_stack = QStackedWidget()
        self.notes = QListWidget()
        self.notes.setObjectName('noteGrid')
        self.notes.setViewMode(QListView.IconMode)
        self.notes.setResizeMode(QListView.Adjust)
        self.notes.setMovement(QListView.Static)
        self.notes.setWrapping(True)
        self.notes.setFlow(QListView.LeftToRight)
        self.notes.setSpacing(6)
        self.notes.setGridSize(QSize(260, 196))
        self.notes.setUniformItemSizes(True)
        self.notes.setSelectionMode(QListView.SingleSelection)
        self.notes.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.notes.setMouseTracking(True)
        self.notes_delegate = NoteCardDelegate(self.notes)
        self.notes.setItemDelegate(self.notes_delegate)
        self.notes.itemClicked.connect(self._open_item)
        self.home_stack.addWidget(self.notes)

        empty = QWidget(); empty_layout = QVBoxLayout(empty); empty_layout.setAlignment(Qt.AlignCenter)
        card = QFrame(); card.setObjectName('section'); card.setMaximumWidth(470)
        card_layout = QVBoxLayout(card); card_layout.setContentsMargins(34, 30, 34, 30); card_layout.setSpacing(12)
        icon = QLabel(); icon.setAlignment(Qt.AlignCenter)
        icon.setPixmap(glyph('note', '#e8b06a', 52).pixmap(52, 52))
        self.empty_icon = icon; card_layout.addWidget(icon, 0, Qt.AlignHCenter)
        self.empty_title = _label('', 'cardtitle'); self.empty_title.setAlignment(Qt.AlignCenter)
        card_layout.addWidget(self.empty_title)
        self.empty_hint = _label('', 'sectionhint'); self.empty_hint.setAlignment(Qt.AlignCenter)
        card_layout.addWidget(self.empty_hint)
        self.empty_button = _button('', self._empty_action, True)
        card_layout.addWidget(self.empty_button, 0, Qt.AlignHCenter)
        empty_layout.addWidget(card)
        self.empty_page = empty
        self.home_stack.addWidget(empty)
        layout.addWidget(self.home_stack, 1)
        return page

    def _make_editor(self):
        page = QWidget()
        layout = QVBoxLayout(page); layout.setContentsMargins(0, 10, 0, 0); layout.setSpacing(14)
        top = QHBoxLayout(); top.setSpacing(8)
        self.back_button = _tool('', tr('К заметкам'), self.close_editor, icon='back')
        top.addWidget(self.back_button)
        self.editor_status = _label('', 'sectionhint')
        top.addWidget(self.editor_status, 0, Qt.AlignVCenter)
        self.editor_date = _label('', 'sectionhint')
        top.addWidget(self.editor_date, 0, Qt.AlignVCenter)
        top.addStretch()
        self.mode_group = QButtonGroup(self); self.mode_group.setExclusive(True)
        self.write_mode = _mode_button(tr('Текст'), tr('Текст'), 'note',
                                       lambda checked=False: self.set_mode('write'))
        self.draw_mode = _mode_button(tr('Рисовать'), tr('Рисовать'), 'pen',
                                      lambda checked=False: self.set_mode('draw'))
        self.mode_group.addButton(self.write_mode)
        self.mode_group.addButton(self.draw_mode)
        top.addWidget(self.write_mode); top.addWidget(self.draw_mode)
        self.pin_button = _tool('', tr('Закрепить'), self._pin_changed, True, icon='pin')
        self.delete_button = _tool('', tr('Удалить'), self.delete_note, icon='trash')
        top.addWidget(self.pin_button); top.addWidget(self.delete_button)
        layout.addLayout(top)

        sheet = QFrame(); sheet.setObjectName('noteSheet')
        sheet_layout = QVBoxLayout(sheet); sheet_layout.setContentsMargins(30, 24, 30, 24); sheet_layout.setSpacing(6)
        self.title_edit = QLineEdit(); self.title_edit.setObjectName('noteTitle')
        self.title_edit.setPlaceholderText(tr('Заголовок'))
        self.title_edit.textChanged.connect(self.schedule_save)
        sheet_layout.addWidget(self.title_edit)
        self.tags_edit = QLineEdit(); self.tags_edit.setObjectName('noteTags')
        self.tags_edit.setPlaceholderText(tr('Добавь теги через запятую'))
        self.tags_edit.textChanged.connect(self.schedule_save)
        sheet_layout.addWidget(self.tags_edit)

        self.editor_stack = QStackedWidget()
        write_page = QWidget(); write_layout = QVBoxLayout(write_page)
        write_layout.setContentsMargins(0, 8, 0, 0); write_layout.setSpacing(8)
        toolbar = QHBoxLayout(); toolbar.setSpacing(2)
        for icon, tip, callback in [
            ('bold', tr('Жирный'), lambda: self._char_weight(QFont.Bold)),
            ('italic', tr('Курсив'), self._italic),
            ('underline', tr('Подчёркнутый'), self._underline),
            ('strike', tr('Зачёркнутый'), self._strike),
            ('heading', tr('Заголовок'), self._heading),
            ('list', tr('Список'), lambda: self._list(QTextListFormat.ListDisc)),
            ('numbered', tr('Нумерованный список'), lambda: self._list(QTextListFormat.ListDecimal)),
            ('checklist', tr('Чек-лист'), self._checklist),
            ('code', tr('Код'), self._code),
            ('table', tr('Таблица'), self._table),
        ]:
            toolbar.addWidget(_tool('', tip, callback, icon=icon))
        toolbar.addStretch(); write_layout.addLayout(toolbar)
        self.text_edit = NotesTextEdit()
        self.text_edit.textChanged.connect(self.schedule_save)
        write_layout.addWidget(self.text_edit, 1)
        self.editor_stack.addWidget(write_page)

        draw_page = QWidget(); draw_layout = QVBoxLayout(draw_page)
        draw_layout.setContentsMargins(0, 8, 0, 0); draw_layout.setSpacing(8)
        canvas_bar = QHBoxLayout(); canvas_bar.setSpacing(3)
        self.canvas_tools = {}
        for key, tip, icon in [('pen', tr('Перо'), 'pen'), ('rect', tr('Рамка'), 'rect'),
                               ('arrow', tr('Стрелка'), 'arrow'), ('text', tr('Текст'), 'text'),
                               ('eraser', tr('Ластик'), 'eraser'), ('hand', tr('Перемещение'), 'hand')]:
            control = _tool('', tip, lambda checked=False, value=key: self._canvas_tool(value),
                            True, icon=icon)
            self.canvas_tools[key] = control; canvas_bar.addWidget(control)
        for color in CANVAS_COLORS:
            swatch = QToolButton(); swatch.setObjectName('noteSwatch'); swatch.setFixedSize(24, 24)
            swatch.setIcon(dot_icon(color, 10)); swatch.setIconSize(QSize(14, 14))
            swatch.setToolTip(color)
            swatch.clicked.connect(lambda checked=False, value=color: self.canvas.set_color(value))
            canvas_bar.addWidget(swatch)
        canvas_bar.addWidget(_tool('', tr('Отменить'), lambda: self.canvas.undo(), icon='undo'))
        canvas_bar.addWidget(_tool('', tr('Очистить холст'), self._clear_canvas, icon='trash'))
        canvas_bar.addStretch()
        self.zoom_label = _label('100%', 'sectionhint')
        canvas_bar.addWidget(self.zoom_label)
        draw_layout.addLayout(canvas_bar)
        self.canvas = InfiniteCanvas()
        self.canvas.changed.connect(self.schedule_save)
        self.canvas.zoom_changed.connect(lambda value: self.zoom_label.setText(f'{int(value * 100)}%'))
        draw_layout.addWidget(self.canvas, 1)
        self.editor_stack.addWidget(draw_page)
        self._canvas_tool('pen')

        sheet_layout.addWidget(self.editor_stack, 1)
        layout.addWidget(sheet, 1)
        self.set_mode('write')
        return page

    # ---------- home ----------
    def refresh_filters(self):
        tags = self.store.tags()
        current = self.current_filter
        if current == '__pinned__':
            pass
        elif current is not None and current not in tags:
            current = None
        while self.filters_layout.count():
            item = self.filters_layout.takeAt(0)
            widget = item.widget()
            if widget: widget.deleteLater()
        choices = [(None, tr('Все')), ('__pinned__', tr('Закреплённые'))]
        choices += [(tag, '#' + tag) for tag in tags]
        for value, label in choices:
            chip = QPushButton(label)
            chip.setObjectName('noteChip'); chip.setCheckable(True); chip.setCursor(Qt.PointingHandCursor)
            chip.clicked.connect(lambda checked=False, selected=value: self.set_filter(selected))
            self.filter_group.addButton(chip)
            self.filters_layout.addWidget(chip)
            if value == current: chip.setChecked(True)
        self.filters_layout.addStretch()
        self.current_filter = current
        if current is None and self.filters_layout.count():
            first = self.filters_layout.itemAt(0).widget()
            if first: first.setChecked(True)

    def set_filter(self, value):
        self.current_filter = value
        self.refresh_notes()

    def refresh_notes(self, *args):
        pinned = self.current_filter == '__pinned__'
        tag = self.current_filter if self.current_filter not in (None, '__pinned__') else None
        rows = self.store.search(self.search.text(), tag=tag, pinned_only=pinned)
        self.notes.blockSignals(True); self.notes.clear()
        for note in rows:
            item = QListWidgetItem(note.get('title') or tr('Без названия'))
            item.setData(Qt.UserRole, note.get('id'))
            item.setData(Qt.UserRole + 2, NotesStore.note_text(note)[:260])
            item.setData(Qt.UserRole + 3, bool(note.get('pinned')))
            item.setData(Qt.UserRole + 4, list(note.get('tags', [])))
            item.setData(Qt.UserRole + 5, note.get('updated', 0))
            item.setData(Qt.UserRole + 6, NotesStore.drawing_count(note))
            self.notes.addItem(item)
        self.notes.blockSignals(False)
        count = len(rows)
        self.count_label.setText(tr('1 заметка') if count == 1 else trf('{count} заметок', count=count))
        if rows:
            self.home_stack.setCurrentWidget(self.notes)
        else:
            self._show_empty()
        return rows

    def _show_empty(self):
        searching = bool(self.search.text().strip()) or self.current_filter is not None
        if searching:
            self._empty_mode = 'reset'
            self.empty_title.setText(tr('Ничего не найдено'))
            self.empty_hint.setText(tr('Попробуй другой запрос или сбрось фильтр.'))
            self.empty_button.setText(tr('Показать все'))
        else:
            self._empty_mode = 'new'
            self.empty_title.setText(tr('Пока нет заметок'))
            self.empty_hint.setText(tr('Создай первую заметку — она появится здесь.'))
            self.empty_button.setText(tr('Создать заметку'))
        self.home_stack.setCurrentWidget(self.empty_page)

    def _empty_action(self):
        if self._empty_mode == 'reset':
            self.search.blockSignals(True); self.search.clear(); self.search.blockSignals(False)
            self.set_filter(None)
            self.refresh_filters()
        else:
            self.new_note()

    def _open_item(self, item):
        if item: self.open_note(item.data(Qt.UserRole))

    # ---------- editor ----------
    def new_note(self):
        self.save_note()
        note = self.store.add_note('')
        self.open_note(note['id'], focus_title=True)

    def open_note(self, note_id, focus_title=False):
        note = self.store.note(note_id)
        if not note: return
        self.save_note()
        self.current_note_id = note_id
        self._loading = True
        self.title_edit.setText(note.get('title', ''))
        self.tags_edit.setText(', '.join('#'+tag for tag in note.get('tags', [])))
        self.pin_button.setChecked(bool(note.get('pinned')))
        self.text_edit.setHtml(note.get('body_html', ''))
        self.canvas.set_strokes(note.get('drawing') or {})
        self._loading = False
        has_text = bool(NotesStore.note_text({'body_html': note.get('body_html', '')}))
        drawing = NotesStore.drawing_count(note)
        self.set_mode('write' if has_text or not drawing else 'draw')
        self.editor_status.setText(tr('Сохранено'))
        self.editor_date.setText(_date_label(note.get('updated', 0)))
        self.root_stack.setCurrentWidget(self.editor)
        if focus_title or not has_text:
            self.title_edit.setFocus()
        else:
            self.text_edit.setFocus()
            self.text_edit.moveCursor(QTextCursor.End)

    def close_editor(self):
        self.save_note()
        self.refresh_filters()
        self.refresh_notes()
        self.root_stack.setCurrentWidget(self.home)

    def set_mode(self, mode):
        self.write_mode.setChecked(mode == 'write')
        self.draw_mode.setChecked(mode == 'draw')
        self.editor_stack.setCurrentIndex(0 if mode == 'write' else 1)
        if mode == 'draw': self.canvas.setFocus()

    def _pin_changed(self, checked=False):
        if not self.current_note_id: return
        try:
            self.store.update_note(self.current_note_id, pinned=self.pin_button.isChecked())
        except NotesError as error:
            self.editor_status.setText(str(error)); return
        self.editor_status.setText(tr('Сохранено'))

    def delete_note(self):
        if not self.current_note_id: return
        box = QMessageBox(self); box.setIcon(QMessageBox.Warning); box.setWindowTitle(tr('Удалить заметку'))
        box.setText(tr('Удалить эту заметку? Это действие нельзя отменить.'))
        delete = box.addButton(tr('Удалить'), QMessageBox.DestructiveRole)
        cancel = box.addButton(tr('Отмена'), QMessageBox.RejectRole)
        box.setDefaultButton(cancel); box.exec()
        if box.clickedButton() is not delete: return
        self._autosave.stop()
        self.store.delete_note(self.current_note_id)
        self.current_note_id = None
        self.close_editor()

    def schedule_save(self, *args):
        if self._loading or not self.current_note_id: return
        self.editor_status.setText(tr('Сохранение…'))
        self._autosave.start(650)

    def save_note(self):
        if self._loading or not self.current_note_id: return
        self._autosave.stop()
        tags = [tag.strip().lstrip('#') for tag in self.tags_edit.text().split(',') if tag.strip()]
        try:
            note = self.store.update_note(self.current_note_id, title=self.title_edit.text(),
                body_html=self.text_edit.toHtml(), drawing=self.canvas.drawing(),
                tags=tags, pinned=self.pin_button.isChecked())
        except NotesError as error:
            self.editor_status.setText(str(error)); return
        self.editor_status.setText(tr('Сохранено'))
        self.editor_date.setText(_date_label(note.get('updated', 0)))

    def apply_theme(self, colors):
        self.canvas.background = QColor(colors['bg'])
        self.canvas.grid = QColor(colors['line'])
        self.canvas.update()
        self.notes_delegate.set_colors(colors)
        for button in self.findChildren(QToolButton):
            name = button.property('glyph')
            if name:
                button.setIcon(glyph(name, colors['muted'], 17))
        if hasattr(self, 'empty_icon'):
            self.empty_icon.setPixmap(glyph('note', colors['accent'], 52).pixmap(52, 52))

    def save_on_exit(self):
        self.save_note()

    # ---------- formatting ----------
    def _char_weight(self, weight):
        cursor = self.text_edit.textCursor(); fmt = QTextCharFormat()
        current = cursor.charFormat().fontWeight()
        fmt.setFontWeight(QFont.Normal if current >= QFont.Bold else QFont.Bold)
        cursor.mergeCharFormat(fmt); self.text_edit.setTextCursor(cursor)

    def _italic(self):
        cursor = self.text_edit.textCursor(); fmt = QTextCharFormat()
        fmt.setFontItalic(not cursor.charFormat().fontItalic())
        cursor.mergeCharFormat(fmt); self.text_edit.setTextCursor(cursor)

    def _underline(self):
        cursor = self.text_edit.textCursor(); fmt = QTextCharFormat()
        fmt.setFontUnderline(not cursor.charFormat().fontUnderline())
        cursor.mergeCharFormat(fmt); self.text_edit.setTextCursor(cursor)

    def _strike(self):
        cursor = self.text_edit.textCursor(); fmt = QTextCharFormat()
        fmt.setFontStrikeOut(not cursor.charFormat().fontStrikeOut())
        cursor.mergeCharFormat(fmt); self.text_edit.setTextCursor(cursor)

    def _heading(self):
        cursor = self.text_edit.textCursor(); block = QTextBlockFormat()
        heading = cursor.blockFormat().headingLevel() == 0
        block.setHeadingLevel(1 if heading else 0)
        cursor.setBlockFormat(block)
        fmt = QTextCharFormat(); fmt.setFontPointSize(24 if heading else 13)
        fmt.setFontWeight(QFont.Bold if heading else QFont.Normal)
        cursor.mergeCharFormat(fmt); self.text_edit.setTextCursor(cursor)

    def _list(self, style):
        cursor = self.text_edit.textCursor(); fmt = QTextListFormat(); fmt.setStyle(style)
        cursor.createList(fmt); self.text_edit.setTextCursor(cursor)

    def _checklist(self):
        self.text_edit.toggle_checklist()

    def _code(self):
        cursor = self.text_edit.textCursor(); block = QTextBlockFormat()
        block.setBackground(QColor('#1b1f27')); cursor.setBlockFormat(block)
        fmt = QTextCharFormat(); fmt.setFontFamilies(['monospace'])
        fmt.setForeground(QColor('#d8e0f0')); fmt.setFontPointSize(11)
        cursor.mergeCharFormat(fmt); self.text_edit.setTextCursor(cursor)

    def _table(self):
        cursor = self.text_edit.textCursor(); cursor.insertTable(2, 2)
        self.text_edit.setTextCursor(cursor)

    # ---------- canvas ----------
    def _canvas_tool(self, tool):
        self.canvas.set_tool(tool)
        for key, button in self.canvas_tools.items():
            button.setChecked(key == tool)

    def _clear_canvas(self):
        box = QMessageBox(self); box.setIcon(QMessageBox.Warning); box.setWindowTitle(tr('Очистить холст'))
        box.setText(tr('Удалить все рисунки на этом холсте?'))
        clear = box.addButton(tr('Очистить'), QMessageBox.DestructiveRole)
        cancel = box.addButton(tr('Отмена'), QMessageBox.RejectRole)
        box.setDefaultButton(cancel); box.exec()
        if box.clickedButton() is clear: self.canvas.clear()
