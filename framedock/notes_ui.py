"""Notes UI: rich text, folders/tags, infinite canvas and quick lock."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QPainter, QPainterPath, QPen,
                           QTextBlockFormat, QTextCharFormat, QTextCursor,
                           QTextListFormat)
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton,
    QSplitter, QStyle, QStyledItemDelegate, QTabWidget, QTextEdit, QToolButton,
    QVBoxLayout, QWidget)

from .design import dot_icon, glyph
from .i18n import tr, trf
from .notes import NotesError, NotesStore

CANVAS_COLORS = ['#e8b06a', '#5fd0c0', '#8ab4f8', '#f08a8a', '#f4f1ea']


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


def _tool(text, tip, callback, checkable=False, icon=None):
    widget = QToolButton()
    widget.setObjectName('noteTool')
    if icon:
        widget.setIcon(glyph(icon, '#a4a9bd', 17))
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


class NoteItemDelegate(QStyledItemDelegate):
    """Two-line note card: bold title plus a muted preview snippet."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text_color = QColor('#e6e3dc')
        self.muted = QColor('#9aa0b0')
        self.accent = QColor('#e8b06a')
        self.soft = QColor(232, 176, 106, 40)

    def set_colors(self, colors):
        self.text_color = QColor(colors['text'])
        self.muted = QColor(colors['muted'])
        self.accent = QColor(colors['accent'])
        self.soft = QColor(colors['accent'])
        self.soft.setAlpha(38)
        self.parent().viewport().update()

    def sizeHint(self, option, index):
        return QSize(200, 58)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        rect = option.rect.adjusted(2, 2, -2, -2)
        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)
        if selected or hovered:
            painter.setPen(Qt.NoPen)
            painter.setBrush(self.soft if selected else QColor(255, 255, 255, 14))
            painter.drawRoundedRect(rect, 9, 9)
        title = str(index.data(Qt.DisplayRole) or '')
        snippet = str(index.data(Qt.UserRole + 2) or '')
        pinned = bool(index.data(Qt.UserRole + 3))
        left = rect.left() + 10
        width = rect.width() - 20
        font = QFont(option.font); font.setPixelSize(13); font.setBold(True)
        painter.setFont(font); painter.setPen(self.accent if selected else self.text_color)
        prefix = '● ' if pinned else ''
        title = painter.fontMetrics().elidedText(prefix + (title or tr('Без названия')), Qt.ElideRight, width)
        painter.drawText(QRectF(left, rect.top() + 7, width, 20), Qt.AlignLeft | Qt.AlignVCenter, title)
        font.setBold(False); font.setPixelSize(11)
        painter.setFont(font); painter.setPen(self.muted)
        snippet = snippet.replace('\n', ' ')
        snippet = painter.fontMetrics().elidedText(snippet or tr('Пустая заметка'), Qt.ElideRight, width)
        painter.drawText(QRectF(left, rect.top() + 29, width, 18), Qt.AlignLeft | Qt.AlignVCenter, snippet)
        painter.restore()


class NotesTextEdit(QTextEdit):
    """QTextEdit with simple, clickable checklist markers."""

    def __init__(self, parent=None):
        super().__init__(parent)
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
    """Vector canvas with unlimited pan/zoom; strokes are stored in world coordinates."""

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
                margin = threshold
                hit = rect.adjusted(-margin, -margin, margin, margin).contains(point)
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
        self.current_folder = None
        self.current_tag = None
        self._loading = False
        self._autosave = QTimer(self)
        self._autosave.setSingleShot(True)
        self._autosave.timeout.connect(self.save_note)
        self._build()
        self.refresh_filters()
        self.refresh_notes()
        if self.store.recovered:
            self.status.setText(tr('Повреждённый файл заметок сохранён; создан новый.'))

    # ---------- construction ----------
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 10, 0, 0)
        outer.setSpacing(14)
        header = QHBoxLayout()
        header.addWidget(_label(tr('Заметки'),'title'))
        self.status = QLabel('')
        self.status.setObjectName('sectionhint')
        header.addWidget(self.status, 0, Qt.AlignVCenter)
        header.addStretch()
        self.new_note_button = _button(tr('Новая заметка'), self.new_note, True)
        self.new_folder_button = _button(tr('Новая папка'), self.new_folder)
        self.lock_button = _button(tr('Заблокировать'), self.lock_requested.emit)
        header.addWidget(self.new_folder_button); header.addWidget(self.new_note_button); header.addWidget(self.lock_button)
        outer.addLayout(header)
        self.workspace_page = self._make_workspace()
        outer.addWidget(self.workspace_page, 1)

    def _make_workspace(self):
        page = QWidget(); layout = QVBoxLayout(page); layout.setContentsMargins(0, 0, 0, 0); layout.setSpacing(0)
        splitter = QSplitter(Qt.Horizontal); layout.addWidget(splitter)
        sidebar = QWidget(); side = QVBoxLayout(sidebar); side.setContentsMargins(0, 0, 10, 0); side.setSpacing(8)
        self.search = QLineEdit(); self.search.setPlaceholderText(tr('Поиск по заметкам')); self.search.setClearButtonEnabled(True); self.search.textChanged.connect(self.refresh_notes); side.addWidget(self.search)
        side.addWidget(_label(tr('Папки'),'muted'))
        self.folders = QListWidget(); self.folders.setMinimumWidth(155); self.folders.currentItemChanged.connect(self.filters_changed); self.folders.setContextMenuPolicy(Qt.CustomContextMenu); self.folders.customContextMenuRequested.connect(self.folder_menu); side.addWidget(self.folders, 1)
        side.addWidget(_label(tr('Теги'),'muted'))
        self.tags = QListWidget(); self.tags.setMaximumHeight(170); self.tags.currentItemChanged.connect(self.filters_changed); side.addWidget(self.tags, 1)
        splitter.addWidget(sidebar)
        middle = QWidget(); mid = QVBoxLayout(middle); mid.setContentsMargins(0, 0, 10, 0); mid.setSpacing(8)
        self.notes = QListWidget(); self.notes.currentItemChanged.connect(self.note_selected); self.notes.setMinimumWidth(210); self.notes.setMouseTracking(True); self.notes_delegate = NoteItemDelegate(self.notes); self.notes.setItemDelegate(self.notes_delegate); mid.addWidget(self.notes, 1)
        splitter.addWidget(middle)
        editor = QWidget(); edit = QVBoxLayout(editor); edit.setContentsMargins(0, 0, 0, 0); edit.setSpacing(8)
        self.title_edit = QLineEdit(); self.title_edit.setPlaceholderText(tr('Заголовок')); self.title_edit.textChanged.connect(self.schedule_save); edit.addWidget(self.title_edit)
        meta = QHBoxLayout(); meta.setSpacing(8)
        self.folder_combo = QComboBox(); self.folder_combo.setMinimumWidth(150); self.folder_combo.currentIndexChanged.connect(self.schedule_save); meta.addWidget(self.folder_combo)
        self.tags_edit = QLineEdit(); self.tags_edit.setPlaceholderText(tr('Теги через запятую')); self.tags_edit.textChanged.connect(self.schedule_save); meta.addWidget(self.tags_edit, 1)
        self.pin_button = QToolButton(); self.pin_button.setObjectName('noteTool'); self.pin_button.setCheckable(True); self.pin_button.setText('📌'); self.pin_button.setToolTip(tr('Закрепить')); self.pin_button.clicked.connect(self.schedule_save); meta.addWidget(self.pin_button)
        self.delete_button = _button(tr('Удалить'), self.delete_note); meta.addWidget(self.delete_button); edit.addLayout(meta)
        self.tabs = QTabWidget(); edit.addWidget(self.tabs, 1)
        text_page = QWidget(); text_layout = QVBoxLayout(text_page); text_layout.setContentsMargins(0, 0, 0, 0); text_layout.setSpacing(6)
        toolbar = QHBoxLayout(); toolbar.setSpacing(3)
        for label, tip, callback in [('B', tr('Жирный'), lambda:self._char_weight(QFont.Bold)), ('I', tr('Курсив'), self._italic), ('U', tr('Подчёркнутый'), self._underline), ('S', tr('Зачёркнутый'), self._strike), ('H1', tr('Заголовок 1'), lambda:self._heading(1)), ('H2', tr('Заголовок 2'), lambda:self._heading(2)), ('•', tr('Список'), lambda:self._list(QTextListFormat.ListDisc)), ('1.', tr('Нумерованный список'), lambda:self._list(QTextListFormat.ListDecimal)), ('☐', tr('Чек-лист'), self._checklist), ('</>', tr('Код'), self._code), ('▦', tr('Таблица'), self._table)]:
            toolbar.addWidget(_tool(label, tip, callback))
        toolbar.addStretch(); text_layout.addLayout(toolbar)
        self.text_edit = NotesTextEdit(); self.text_edit.textChanged.connect(self.schedule_save); text_layout.addWidget(self.text_edit, 1)
        self.tabs.addTab(text_page, tr('Текст'))
        canvas_page = QWidget(); canvas_layout = QVBoxLayout(canvas_page); canvas_layout.setContentsMargins(0, 0, 0, 0); canvas_layout.setSpacing(6)
        canvas_bar = QHBoxLayout(); canvas_bar.setSpacing(3)
        self.canvas_tools = {}
        for key, label, tip, icon in [('pen','✎',tr('Перо'),'pen'), ('rect','▭',tr('Рамка'),'rect'), ('arrow','→',tr('Стрелка'),'arrow'), ('text','T',tr('Текст'),'text'), ('eraser','⌫',tr('Ластик'),'eraser'), ('hand','✋',tr('Перемещение'),'hand')]:
            control = _tool(label, tip, lambda checked=False, value=key:self._canvas_tool(value), True, icon); self.canvas_tools[key] = control; canvas_bar.addWidget(control)
        for color in CANVAS_COLORS:
            swatch = QToolButton(); swatch.setObjectName('noteSwatch'); swatch.setFixedSize(24,24); swatch.setIcon(dot_icon(color, 10)); swatch.setIconSize(QSize(14,14)); swatch.setToolTip(color); swatch.clicked.connect(lambda checked=False, value=color:self.canvas.set_color(value)); canvas_bar.addWidget(swatch)
        canvas_bar.addWidget(_tool('', tr('Отменить'), lambda:self.canvas.undo(), icon='undo'))
        canvas_bar.addWidget(_tool('', tr('Очистить холст'), self._clear_canvas, icon='trash'))
        canvas_bar.addStretch(); self.zoom_label = QLabel('100%'); self.zoom_label.setObjectName('sectionhint'); canvas_bar.addWidget(self.zoom_label); canvas_layout.addLayout(canvas_bar)
        self.canvas = InfiniteCanvas(); self.canvas.changed.connect(self.schedule_save); self.canvas.zoom_changed.connect(lambda value: self.zoom_label.setText(f'{int(value * 100)}%')); canvas_layout.addWidget(self.canvas, 1)
        self._canvas_tool('pen')
        self.tabs.addTab(canvas_page, tr('Холст'))
        splitter.addWidget(editor); splitter.setSizes([190, 230, 700]); edit.addWidget(QLabel(''), 0)
        return page

    # ---------- filters and notes ----------
    def refresh_filters(self):
        current = self.current_folder
        self.folders.blockSignals(True); self.folders.clear()
        for label, value in [(tr('Все заметки'), '__all__'), (tr('Закреплённые'), '__pinned__')]:
            item = QListWidgetItem(label); item.setData(Qt.UserRole, value); self.folders.addItem(item)
        for folder in self.store.folders():
            item = QListWidgetItem(folder); item.setData(Qt.UserRole, folder); self.folders.addItem(item)
        self.folders.blockSignals(False)
        index = next((i for i in range(self.folders.count()) if self.folders.item(i).data(Qt.UserRole) == current), 0)
        self.folders.blockSignals(True);self.folders.setCurrentRow(index);self.folders.blockSignals(False); self.current_folder = self.folders.item(index).data(Qt.UserRole)
        self.refresh_tags()
        selected_folder = self.folder_combo.currentData()
        self.folder_combo.blockSignals(True); self.folder_combo.clear(); self.folder_combo.addItem(tr('Без папки'), '')
        for folder in self.store.folders(): self.folder_combo.addItem(folder, folder)
        index = self.folder_combo.findData(selected_folder)
        self.folder_combo.setCurrentIndex(max(0, index))
        self.folder_combo.blockSignals(False)
        self.refresh_notes()

    def refresh_tags(self):
        current_tag = self.current_tag
        self.tags.blockSignals(True); self.tags.clear()
        item = QListWidgetItem(tr('Все теги')); item.setData(Qt.UserRole, None); self.tags.addItem(item)
        for tag in self.store.tags():
            item = QListWidgetItem('#'+tag); item.setData(Qt.UserRole, tag); self.tags.addItem(item)
        index = next((i for i in range(self.tags.count()) if self.tags.item(i).data(Qt.UserRole) == current_tag), 0)
        self.tags.setCurrentRow(index); self.tags.blockSignals(False)
        self.current_tag = self.tags.item(index).data(Qt.UserRole)

    def filters_changed(self, *args):
        if self._loading:return
        self.save_note()
        self.current_folder = self.folders.currentItem().data(Qt.UserRole) if self.folders.currentItem() else '__all__'
        self.current_tag = self.tags.currentItem().data(Qt.UserRole) if self.tags.currentItem() else None
        self.refresh_notes()

    def refresh_notes(self, *args):
        folder = None if self.current_folder in (None, '__all__', '__pinned__') else self.current_folder
        pinned = self.current_folder == '__pinned__'
        selected = self.current_note_id
        rows = self.store.search(self.search.text(), folder=folder, tag=self.current_tag, pinned_only=pinned)
        self.notes.blockSignals(True); self.notes.clear()
        for note in rows:
            title = note.get('title') or tr('Без названия')
            text = NotesStore.note_text(note)
            item = QListWidgetItem(title)
            item.setData(Qt.UserRole, note.get('id'))
            item.setData(Qt.UserRole + 2, text[:160])
            item.setData(Qt.UserRole + 3, bool(note.get('pinned')))
            item.setToolTip((title + '\n' + text[:300]) if text else title)
            self.notes.addItem(item)
        self.notes.blockSignals(False)
        index = next((i for i in range(self.notes.count()) if self.notes.item(i).data(Qt.UserRole) == selected), 0 if self.notes.count() else -1)
        if index >= 0: self.notes.setCurrentRow(index)
        self.status.setText(tr('1 заметка') if len(rows) == 1 else trf('{count} заметок', count=len(rows)))
        self._update_editor_enabled(bool(rows))

    def _update_editor_enabled(self, enabled):
        for widget in (self.title_edit, self.folder_combo, self.tags_edit, self.pin_button, self.delete_button, self.text_edit, self.tabs):
            widget.setEnabled(enabled)

    def note_selected(self, current, previous):
        if self._loading: return
        self.save_note()
        note = self.store.note(current.data(Qt.UserRole)) if current else None
        self.current_note_id = note.get('id') if note else None
        self._loading = True
        if note:
            self.title_edit.setText(note.get('title', ''))
            self.tags_edit.setText(', '.join(note.get('tags', [])))
            self.pin_button.setChecked(bool(note.get('pinned')))
            index = self.folder_combo.findData(note.get('folder', '')); self.folder_combo.setCurrentIndex(max(0, index))
            self.text_edit.setHtml(note.get('body_html', ''))
            self.canvas.set_strokes(note.get('drawing') or {})
            self.tabs.setCurrentIndex(0)
        else:
            self.title_edit.clear(); self.tags_edit.clear(); self.text_edit.clear(); self.canvas.set_strokes([]); self.pin_button.setChecked(False)
        self._loading = False

    def schedule_save(self, *args):
        if self._loading or not self.current_note_id: return
        self.status.setText(tr('Сохранение…')); self._autosave.start(700)

    def save_note(self):
        if self._loading or not self.current_note_id: return
        self._autosave.stop()
        tags = [tag.strip().lstrip('#') for tag in self.tags_edit.text().split(',') if tag.strip()]
        try:
            note = self.store.update_note(self.current_note_id, title=self.title_edit.text(),
                body_html=self.text_edit.toHtml(), drawing=self.canvas.drawing(), tags=tags,
                folder=self.folder_combo.currentData() or '', pinned=self.pin_button.isChecked())
        except NotesError as error:
            self.status.setText(str(error)); return
        self.status.setText(tr('Сохранено'))
        current = self.notes.currentItem()
        if current and current.data(Qt.UserRole) == self.current_note_id:
            current.setData(Qt.DisplayRole, self.title_edit.text() or tr('Без названия'))
            current.setData(Qt.UserRole + 2, NotesStore.note_text(note)[:160])
            current.setData(Qt.UserRole + 3, self.pin_button.isChecked())
        self.refresh_tags()

    def new_note(self):
        self.save_note()
        if self.search.text():
            self.search.blockSignals(True); self.search.clear(); self.search.blockSignals(False)
        self.current_tag = None
        if self.current_folder == '__pinned__':
            self.current_folder = '__all__'
        folder = self.current_folder if self.current_folder not in (None, '__all__') else ''
        note = self.store.add_note(folder, '')
        self.current_note_id = None
        self._loading = True
        self.refresh_filters()
        self._loading = False
        index = next((i for i in range(self.notes.count()) if self.notes.item(i).data(Qt.UserRole) == note['id']), -1)
        if index >= 0:
            item = self.notes.item(index)
            self.notes.setCurrentRow(index)
            if self.current_note_id != note['id']:
                self.note_selected(item, None)
        self.title_edit.setFocus()

    def delete_note(self):
        if not self.current_note_id: return
        box = QMessageBox(self); box.setIcon(QMessageBox.Warning); box.setWindowTitle(tr('Удалить заметку'))
        box.setText(tr('Удалить эту заметку? Это действие нельзя отменить.'))
        delete = box.addButton(tr('Удалить'), QMessageBox.DestructiveRole); cancel = box.addButton(tr('Отмена'), QMessageBox.RejectRole); box.setDefaultButton(cancel); box.exec()
        if box.clickedButton() is not delete: return
        self._autosave.stop(); self.store.delete_note(self.current_note_id); self.current_note_id = None; self.refresh_filters(); self.refresh_notes()
        if self.notes.count(): self.notes.setCurrentRow(0)

    def new_folder(self):
        name, ok = QInputDialog.getText(self, tr('Новая папка'), tr('Название папки'))
        if not ok or not name.strip(): return
        try: self.store.add_folder(name)
        except NotesError as error: return self.status.setText(str(error))
        self.refresh_filters()

    def folder_menu(self, position):
        item = self.folders.itemAt(position)
        if not item: return
        value = item.data(Qt.UserRole)
        if value in ('__all__', '__pinned__'): return
        menu = QMenu(self); rename = menu.addAction(tr('Переименовать…')); remove = menu.addAction(tr('Удалить папку'))
        chosen = menu.exec(self.folders.mapToGlobal(position))
        if chosen is rename:
            name, ok = QInputDialog.getText(self, tr('Переименовать папку'), tr('Новое название'), QLineEdit.Normal, value)
            if ok:
                try: self.store.rename_folder(value, name)
                except NotesError as error: return self.status.setText(str(error))
                self.refresh_filters()
        elif chosen is remove:
            box = QMessageBox(self); box.setIcon(QMessageBox.Warning); box.setWindowTitle(tr('Удалить папку'))
            box.setText(trf('Удалить папку «{name}»? Заметки останутся без папки.', name=value))
            delete = box.addButton(tr('Удалить'), QMessageBox.DestructiveRole); cancel = box.addButton(tr('Отмена'), QMessageBox.RejectRole); box.setDefaultButton(cancel); box.exec()
            if box.clickedButton() is delete:
                self.store.delete_folder(value); self.refresh_filters()

    # ---------- formatting ----------
    def _char_weight(self, weight):
        cursor = self.text_edit.textCursor(); fmt = QTextCharFormat()
        fmt.setFontWeight(weight); cursor.mergeCharFormat(fmt); self.text_edit.setTextCursor(cursor)

    def _italic(self):
        cursor = self.text_edit.textCursor(); fmt = QTextCharFormat()
        fmt.setFontItalic(not cursor.charFormat().fontItalic()); cursor.mergeCharFormat(fmt); self.text_edit.setTextCursor(cursor)

    def _underline(self):
        cursor = self.text_edit.textCursor(); fmt = QTextCharFormat()
        fmt.setFontUnderline(not cursor.charFormat().fontUnderline()); cursor.mergeCharFormat(fmt); self.text_edit.setTextCursor(cursor)

    def _strike(self):
        cursor = self.text_edit.textCursor(); fmt = QTextCharFormat()
        fmt.setFontStrikeOut(not cursor.charFormat().fontStrikeOut()); cursor.mergeCharFormat(fmt); self.text_edit.setTextCursor(cursor)

    def _heading(self, level):
        cursor = self.text_edit.textCursor(); block = QTextBlockFormat(); block.setHeadingLevel(level)
        cursor.setBlockFormat(block); fmt = QTextCharFormat(); fmt.setFontPointSize(20 if level == 1 else 16); fmt.setFontWeight(QFont.Bold)
        cursor.mergeCharFormat(fmt); self.text_edit.setTextCursor(cursor)

    def _list(self, style):
        cursor = self.text_edit.textCursor(); fmt = QTextListFormat(); fmt.setStyle(style)
        cursor.createList(fmt); self.text_edit.setTextCursor(cursor)

    def _checklist(self):
        self.text_edit.toggle_checklist()

    def _code(self):
        cursor = self.text_edit.textCursor(); block = QTextBlockFormat(); block.setBackground(QColor('#1b1f27')); cursor.setBlockFormat(block)
        fmt = QTextCharFormat(); fmt.setFontFamilies(['monospace']); fmt.setForeground(QColor('#d8e0f0')); fmt.setFontPointSize(11)
        cursor.mergeCharFormat(fmt); self.text_edit.setTextCursor(cursor)

    def _table(self):
        cursor = self.text_edit.textCursor(); cursor.insertTable(2, 2); self.text_edit.setTextCursor(cursor)

    # ---------- canvas ----------
    def _canvas_tool(self, tool):
        self.canvas.set_tool(tool)
        for key, button in self.canvas_tools.items(): button.setChecked(key == tool)

    def _clear_canvas(self):
        box = QMessageBox(self); box.setIcon(QMessageBox.Warning); box.setWindowTitle(tr('Очистить холст'))
        box.setText(tr('Удалить все рисунки на этом холсте?'))
        clear = box.addButton(tr('Очистить'), QMessageBox.DestructiveRole); cancel = box.addButton(tr('Отмена'), QMessageBox.RejectRole); box.setDefaultButton(cancel); box.exec()
        if box.clickedButton() is clear: self.canvas.clear()

    def apply_theme(self, colors):
        self.canvas.background = QColor(colors['bg'])
        self.canvas.grid = QColor(colors['line'])
        self.canvas.update()
        if hasattr(self, 'notes_delegate'):
            self.notes_delegate.set_colors(colors)

    def save_on_exit(self):
        self.save_note()
