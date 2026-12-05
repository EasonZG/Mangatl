from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsObject, QGraphicsScene, QGraphicsView

from .qt_image import load_pixmap
from .tooltip import TranslationNoteItem


class BlockItem(QGraphicsObject):
    hover_changed = Signal(object, bool)
    double_clicked = Signal(object)
    selected = Signal(object)
    geometry_changed = Signal(object, str)
    drag_started = Signal()
    drag_finished = Signal()

    HANDLE_SCREEN_PX = 10.0
    MIN_SIZE = 10.0
    DRAG_THRESHOLD_PX = 5.0
    HIT_MARGIN = 40.0

    def __init__(self, block, show_outlines: bool = True) -> None:
        super().__init__()
        self.block = block
        x1, y1, x2, y2 = [float(value) for value in block.bbox]
        self.rect = QRectF(x1, y1, max(2.0, x2 - x1), max(2.0, y2 - y1))
        self._show_outlines = show_outlines
        self._locked = False
        self._hovered = False
        self._selected = False
        self._drag_mode: str | None = None
        self._drag_start_rect: QRectF | None = None
        self._drag_start_pos: QPointF | None = None
        self._dragging = False
        self.setAcceptHoverEvents(True)
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setZValue(10)
        self.setVisible(bool(show_outlines) and not block.hidden)

    # -- geometry helpers -------------------------------------------------
    def boundingRect(self) -> QRectF:
        margin = self.HIT_MARGIN
        return self.rect.adjusted(-margin, -margin, margin, margin)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        # 默认奇偶填充会把嵌套的手柄矩形挖成洞，导致手柄不接收鼠标事件。
        path.setFillRule(Qt.FillRule.WindingFill)
        path.addRect(self.rect)
        if self._show_outlines:
            path.addRect(self._handle_rect())
        return path

    def _view_scale(self) -> float:
        scene = self.scene()
        views = scene.views() if scene is not None else []
        return views[0].transform().m11() if views else 1.0

    def _handle_size(self) -> float:
        # 限制在 boundingRect 的留白内，极端缩小页面时手柄不会画出可命中区域。
        return min(
            self.HIT_MARGIN,
            self.HANDLE_SCREEN_PX / max(self._view_scale(), 0.01),
        )

    def _handle_rect(self) -> QRectF:
        # 手柄完全放在框内，避免超出框外遮挡或误判为空白。
        size = min(
            self._handle_size(),
            max(4.0, min(self.rect.width(), self.rect.height()) * 0.5),
        )
        inset = max(1.0, size * 0.15)
        return QRectF(
            self.rect.right() - size - inset,
            self.rect.bottom() - size - inset,
            size,
            size,
        )

    def _hit_handle(self, pos: QPointF) -> bool:
        handle = self._handle_rect()
        margin = min(handle.width(), handle.height()) * 0.25
        return handle.adjusted(-margin, -margin, margin, margin).contains(pos)

    def handle_contains(self, scene_pos: QPointF) -> bool:
        # 仅用于命中判断；锁定只禁止拖动缩放，手柄区域仍视为识别框的一部分。
        if not self._show_outlines:
            return False
        handle = self._handle_rect()
        margin = min(handle.width(), handle.height()) * 0.25
        return handle.adjusted(-margin, -margin, margin, margin).contains(scene_pos)

    def is_hovered(self) -> bool:
        return self._hovered

    # -- painting ---------------------------------------------------------
    def paint(self, painter: QPainter, option, widget=None) -> None:
        if not self._show_outlines:
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setOpacity(0.55 if self._locked else 1.0)
        active = self._hovered or self._selected

        fill = QColor(245, 236, 214)
        fill.setAlpha(86 if self._selected else (62 if active else 38))
        border = QPen(
            QColor(12, 12, 12, 255 if self._selected else (235 if active else 205))
        )
        border.setWidthF(2.2 if self._selected else (1.7 if active else 1.3))
        border.setCosmetic(True)
        painter.setPen(border)
        painter.setBrush(fill)
        painter.drawRect(self.rect)

        handle_rect = self._handle_rect()
        alpha = 235 if active else (150 if not self._locked else 90)
        painter.setPen(
            QPen(QColor(255, 255, 255, 235 if active else 175), 1.0)
        )
        painter.setBrush(QColor(48, 48, 48, alpha))
        painter.drawRect(handle_rect)

    # -- state ------------------------------------------------------------
    def set_outlines_visible(self, visible: bool) -> None:
        self._show_outlines = visible
        if not visible:
            self._hovered = False
        self.setVisible(visible and not self.block.hidden)
        self.update()

    def set_locked(self, locked: bool) -> None:
        self._locked = locked
        if locked:
            self._reset_drag()
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.update()

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self.update()

    def _reset_drag(self) -> None:
        self._drag_mode = None
        self._drag_start_rect = None
        self._drag_start_pos = None
        self._dragging = False

    # -- events -----------------------------------------------------------
    def hoverEnterEvent(self, event) -> None:
        if not self._show_outlines:
            event.ignore()
            return
        self._hovered = True
        self.update()
        self.hover_changed.emit(self.block, True)
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        if self._show_outlines:
            self.hover_changed.emit(self.block, False)
        super().hoverLeaveEvent(event)

    def hoverMoveEvent(self, event) -> None:
        if not self._show_outlines:
            event.ignore()
            return
        if not self._locked and self._hit_handle(event.pos()):
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif not self._locked:
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        else:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        event.accept()

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self._show_outlines:
            event.ignore()
            return
        self.selected.emit(self)
        if self._locked:
            self._drag_mode = None
            event.accept()
            return
        self._drag_mode = "resize" if self._hit_handle(event.pos()) else "move"
        self._drag_start_rect = QRectF(self.rect)
        self._drag_start_pos = event.scenePos()
        self._dragging = False
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if (
            self._drag_mode is not None
            and self._drag_start_rect is not None
            and self._drag_start_pos is not None
        ):
            delta = event.scenePos() - self._drag_start_pos
            if not self._dragging:
                threshold = self.DRAG_THRESHOLD_PX / max(self._view_scale(), 0.01)
                if abs(delta.x()) + abs(delta.y()) < threshold:
                    event.accept()
                    return
                self._dragging = True
                self.drag_started.emit()
                self.setCursor(
                    Qt.CursorShape.SizeFDiagCursor
                    if self._drag_mode == "resize"
                    else Qt.CursorShape.SizeAllCursor
                )

            scene_rect = self.scene().sceneRect()
            rect = QRectF(self._drag_start_rect)
            if self._drag_mode == "move":
                dx = min(
                    max(delta.x(), scene_rect.left() - rect.left()),
                    scene_rect.right() - rect.right(),
                )
                dy = min(
                    max(delta.y(), scene_rect.top() - rect.top()),
                    scene_rect.bottom() - rect.bottom(),
                )
                rect.translate(dx, dy)
            else:
                right = rect.right() + delta.x()
                bottom = rect.bottom() + delta.y()
                rect.setRight(
                    min(
                        scene_rect.right(),
                        max(rect.left() + self.MIN_SIZE, right),
                    )
                )
                rect.setBottom(
                    min(
                        scene_rect.bottom(),
                        max(rect.top() + self.MIN_SIZE, bottom),
                    )
                )

            self.prepareGeometryChange()
            self.rect = rect
            self.block.bbox = [
                int(round(rect.left())),
                int(round(rect.top())),
                int(round(rect.right())),
                int(round(rect.bottom())),
            ]
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self._dragging:
                mode = self._drag_mode or "move"
                self._reset_drag()
                self.drag_finished.emit()
                self.geometry_changed.emit(self.block, mode)
                event.accept()
                return
            if self._drag_mode is not None:
                self._reset_drag()
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._show_outlines:
            self._reset_drag()
            self.double_clicked.emit(self.block)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class PageView(QGraphicsView):
    PAGE_TURN_ZONE_RATIO = 0.20
    PAGE_TURN_MIN_EDGE = 48.0
    PAGE_TURN_MAX_DRAG = 6.0
    PAGE_TURN_COOLDOWN = 0.15
    NOTE_HIDE_DELAY_MS = 350
    BLANK_TOGGLE_COOLDOWN = 0.30

    previous_page_requested = Signal()
    next_page_requested = Signal()
    block_double_clicked = Signal(object)
    block_edit_requested = Signal(object)
    block_geometry_changed = Signal(object, str)
    block_delete_requested = Signal(object)
    outlines_toggle_requested = Signal()
    view_changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setBackgroundBrush(QColor("#1d1d1f"))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._items: list[BlockItem] = []
        self._selected: BlockItem | None = None
        self._fit_mode = "width"
        self._show_outlines = True
        self._locked = False
        self._pixmap_item = None
        self._note: TranslationNoteItem | None = None
        self._note_block = None
        self._note_last_rect = QRectF()
        self._restore_state: tuple[float, float, float, str] | None = None
        self._reading_rtl = False
        self._press_pos: QPointF | None = None
        self._press_zone: str | None = None
        self._press_hit_block = False
        self._press_hit_note = False
        self._press_started_blank = False
        self._press_max_delta = 0.0
        self._last_page_turn = 0.0
        self._last_blank_toggle = 0.0
        self.page = None

        self._note_timer = QTimer(self)
        self._note_timer.setSingleShot(True)
        self._note_timer.setInterval(self.NOTE_HIDE_DELAY_MS)
        self._note_timer.timeout.connect(self._hide_note)

        self.horizontalScrollBar().valueChanged.connect(self._on_view_moved)
        self.verticalScrollBar().valueChanged.connect(self._on_view_moved)

    @property
    def has_page(self) -> bool:
        return self._pixmap_item is not None

    @property
    def outlines_visible(self) -> bool:
        return self._show_outlines

    @property
    def locked(self) -> bool:
        return self._locked

    def active_block(self):
        if self._selected is not None:
            return self._selected.block
        return None

    def set_page(self, image_path: str | Path, page, preserve_view: bool = True) -> None:
        restore = None
        if preserve_view and self._pixmap_item is not None:
            old_rect = self._scene.sceneRect()
            if old_rect.width() > 0 and old_rect.height() > 0:
                center = self.mapToScene(self.viewport().rect().center())
                restore = (
                    self.transform().m11(),
                    (center.x() - old_rect.left()) / old_rect.width(),
                    (center.y() - old_rect.top()) / old_rect.height(),
                    self._fit_mode,
                )

        self._note_timer.stop()
        self._note = None
        self._note_block = None
        self._note_last_rect = QRectF()
        self._scene.clear()
        self._items = []
        self._selected = None
        self._press_pos = None
        self._press_zone = None
        self._press_hit_block = False
        self._press_hit_note = False
        self._press_started_blank = False
        self._press_max_delta = 0.0
        self.page = page

        pixmap = load_pixmap(image_path)
        if pixmap.isNull():
            self._pixmap_item = None
            return
        self._pixmap_item = self._scene.addPixmap(pixmap)
        self._pixmap_item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self._scene.setSceneRect(QRectF(pixmap.rect()))

        self._note = TranslationNoteItem()
        self._note.hover_changed.connect(self._on_note_hover_changed)
        self._note.clicked.connect(self._on_note_clicked)
        self._scene.addItem(self._note)

        if page is not None:
            for block in page.blocks:
                if block.hidden:
                    continue
                item = BlockItem(block, show_outlines=self._show_outlines)
                item.hover_changed.connect(self._on_hover_changed)
                item.double_clicked.connect(self._on_block_double_clicked)
                item.selected.connect(self._on_block_selected)
                item.geometry_changed.connect(self._on_geometry_changed)
                item.drag_started.connect(self._on_block_drag_started)
                item.drag_finished.connect(self._on_block_drag_finished)
                item.set_locked(self._locked)
                self._scene.addItem(item)
                self._items.append(item)

        self._restore_state = restore
        QTimer.singleShot(0, self._after_page_set)

    def _after_page_set(self) -> None:
        if self._pixmap_item is None:
            return
        state = self._restore_state
        self._restore_state = None
        rect = self._scene.sceneRect()
        if state is None:
            self._fit_mode = "width"
            self._apply_fit()
            return

        scale, cx, cy, mode = state
        self._fit_mode = mode
        if mode == "free":
            self.resetTransform()
            self.scale(scale, scale)
        else:
            self._apply_fit()
        if rect.width() > 0 and rect.height() > 0:
            self.centerOn(
                rect.left() + cx * rect.width(),
                rect.top() + cy * rect.height(),
            )
        self._emit_view_changed()

    def update_block(self, block) -> None:
        for item in self._items:
            if item.block.id == block.id:
                item.block = block
                item.setVisible(self._show_outlines and not block.hidden)
                item.update()
                if (
                    self._note_block is not None
                    and self._note_block.id == block.id
                ):
                    if block.hidden or not self._show_outlines:
                        self._hide_note()
                    elif self._note is not None and self._note.isVisible():
                        self._show_note(block)
                break

    def set_outlines_visible(self, visible: bool) -> None:
        self._show_outlines = bool(visible)
        if not visible:
            self._note_timer.stop()
            self._hide_note()
            self._clear_selection()
        for item in self._items:
            item.set_outlines_visible(self._show_outlines)

    def set_locked(self, locked: bool) -> None:
        self._locked = bool(locked)
        if self._locked:
            self._clear_selection()
        for item in self._items:
            item.set_locked(self._locked)

    def set_reading_rtl(self, enabled: bool) -> None:
        self._reading_rtl = bool(enabled)

    def remove_block(self, block) -> None:
        item = self._item_for_block(block)
        if item is None:
            return
        if self._note_block is not None and self._note_block.id == block.id:
            self._hide_note()
        if self._selected is item:
            self._selected = None
        self._scene.removeItem(item)
        self._items.remove(item)

    def _clear_selection(self) -> None:
        if self._selected is not None:
            self._selected.set_selected(False)
            self._selected = None

    def _on_block_selected(self, item) -> None:
        if self._selected is item:
            return
        self._clear_selection()
        self._selected = item
        item.set_selected(True)

    def fit_page(self) -> None:
        self._fit_mode = "page"
        self._apply_fit()

    def fit_width(self) -> None:
        self._fit_mode = "width"
        self._apply_fit()

    def _apply_fit(self) -> None:
        if self._pixmap_item is None:
            return
        rect = self._scene.sceneRect()
        if rect.width() <= 0 or rect.height() <= 0:
            return
        if self._fit_mode == "page":
            self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        else:
            factor = max(0.05, (self.viewport().width() - 2) / rect.width())
            self.resetTransform()
            self.scale(factor, factor)
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().minimum())
            self.verticalScrollBar().setValue(self.verticalScrollBar().minimum())
        self._emit_view_changed()

    # -- translation note -------------------------------------------------
    def _on_hover_changed(self, block, entered: bool) -> None:
        if not self._show_outlines:
            return
        if entered:
            self._note_timer.stop()
            self._show_note(block)
        elif self._note is not None and self._note.isVisible():
            self._note_timer.start()

    def _on_note_hover_changed(self, entered: bool) -> None:
        if entered:
            self._note_timer.stop()
        elif self._note is not None and self._note.isVisible():
            self._note_timer.start()

    def _on_note_clicked(self, block) -> None:
        self._note_timer.stop()
        self._hide_note()
        QTimer.singleShot(0, lambda: self._emit_block_edit(block))

    def _emit_block_edit(self, block) -> None:
        if self._item_for_block(block) is not None:
            self.block_edit_requested.emit(block)

    def _on_block_double_clicked(self, block) -> None:
        QTimer.singleShot(0, lambda: self._emit_block_double_click(block))

    def _emit_block_double_click(self, block) -> None:
        if self._item_for_block(block) is not None:
            self.block_double_clicked.emit(block)

    def after_note_edit(self, block) -> None:
        self._note_timer.stop()
        if (
            block is None
            or not self._show_outlines
            or self._note is None
        ):
            self._hide_note()
            return
        item = self._item_for_block(block)
        if item is None or not item.isVisible():
            self._hide_note()
            return
        cursor_scene = self.mapToScene(
            self.viewport().mapFromGlobal(QCursor.pos())
        )
        if self._note_last_rect.contains(cursor_scene) or item.rect.contains(
            cursor_scene
        ):
            self._show_note(block)
        else:
            self._hide_note()

    def _show_note(self, block) -> None:
        if not self._show_outlines or self._note is None:
            return
        item = self._item_for_block(block)
        if item is None or not item.isVisible():
            return
        rect = self._scene.sceneRect()
        obstacles = [
            other.rect
            for other in self._items
            if other is not item and other.isVisible()
        ]
        self._note.show_for_block(
            item.block,
            item.rect,
            rect.width(),
            rect.height(),
            obstacles,
        )
        self._note_block = item.block
        self._note_last_rect = QRectF(self._note.boundingRect())

    def _hide_note(self) -> None:
        self._note_timer.stop()
        if self._note is not None:
            self._note.hide()
        self._note_block = None

    def suspend_note(self) -> None:
        """编辑对话框等模态操作开始前停止计时并隐藏译文。"""

        self._note_timer.stop()
        self._hide_note()

    def _item_for_block(self, block) -> BlockItem | None:
        for item in self._items:
            if item.block is block or item.block.id == block.id:
                return item
        return None

    def _block_at(self, pos: QPointF) -> BlockItem | None:
        scene_pos = self.mapToScene(pos.toPoint())
        for item in reversed(self._items):
            if not item.isVisible():
                continue
            if item.rect.contains(scene_pos) or item.handle_contains(scene_pos):
                return item
        return None

    def _note_visible_at(self, pos: QPointF) -> bool:
        if self._note is None or not self._note.isVisible():
            return False
        return self._note.shape().contains(self.mapToScene(pos.toPoint()))

    # -- drag / geometry --------------------------------------------------
    def _on_block_drag_started(self) -> None:
        self._note_timer.stop()
        self._hide_note()
        self.setDragMode(QGraphicsView.DragMode.NoDrag)

    def _on_block_drag_finished(self) -> None:
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)

    def _on_geometry_changed(self, block, kind: str) -> None:
        self._note_timer.stop()
        self._hide_note()
        self.block_geometry_changed.emit(block, kind)
        item = self._item_for_block(block)
        if item is not None and item.is_hovered() and self._show_outlines:
            self._show_note(block)

    # -- input ------------------------------------------------------------
    def _page_zone(self, pos: QPointF) -> str | None:
        width = self.viewport().width()
        if width <= 0:
            return None
        edge = max(self.PAGE_TURN_MIN_EDGE, width * self.PAGE_TURN_ZONE_RATIO)
        edge = min(edge, width * 0.45)
        if pos.x() < edge:
            return "left"
        if pos.x() > width - edge:
            return "right"
        return None

    def _on_view_moved(self, _value: int) -> None:
        self._emit_view_changed()

    def _emit_view_changed(self) -> None:
        self.view_changed.emit()

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
            current = self.transform().m11()
            target = current * factor
            if 0.03 <= target <= 12:
                self.scale(factor, factor)
                self._fit_mode = "free"
            event.accept()
            self._emit_view_changed()
            return
        super().wheelEvent(event)
        self._emit_view_changed()

    def mousePressEvent(self, event) -> None:
        self.setFocus()
        pos = event.position()
        self._press_pos = None
        self._press_zone = None
        self._press_hit_block = False
        self._press_hit_note = False
        self._press_started_blank = False
        self._press_max_delta = 0.0
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = pos
            note_hit = self._note_visible_at(pos)
            block = None if note_hit else self._block_at(pos)
            self._press_hit_note = note_hit
            self._press_hit_block = block is not None
            if not note_hit and block is None:
                self._press_started_blank = True
                self._press_zone = self._page_zone(pos)
                self._clear_selection()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._press_pos is not None and (
            event.buttons() & Qt.MouseButton.LeftButton
        ):
            delta = event.position() - self._press_pos
            self._press_max_delta = max(
                self._press_max_delta,
                abs(delta.x()) + abs(delta.y()),
            )
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        turn: str | None = None
        toggle_outlines = False
        pos = event.position()
        zone = self._page_zone(pos)
        now = time.monotonic()
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._press_pos is not None
        ):
            small = self._press_max_delta <= self.PAGE_TURN_MAX_DRAG
            if not self._press_hit_note and self._press_started_blank and small:
                if (
                    self._press_zone is not None
                    and zone == self._press_zone
                    and self._block_at(pos) is None
                    and now - self._last_page_turn >= self.PAGE_TURN_COOLDOWN
                ):
                    self._last_page_turn = now
                    turn = zone
                elif (
                    self._press_zone is None
                    and self._block_at(pos) is None
                    and not self._note_visible_at(pos)
                    and now - self._last_blank_toggle
                    >= self.BLANK_TOGGLE_COOLDOWN
                ):
                    self._last_blank_toggle = now
                    toggle_outlines = True

        self._press_pos = None
        self._press_zone = None
        self._press_hit_block = False
        self._press_hit_note = False
        self._press_started_blank = False
        self._press_max_delta = 0.0
        super().mouseReleaseEvent(event)

        if turn == "left":
            if self._reading_rtl:
                self.next_page_requested.emit()
            else:
                self.previous_page_requested.emit()
        elif turn == "right":
            if self._reading_rtl:
                self.previous_page_requested.emit()
            else:
                self.next_page_requested.emit()
        elif toggle_outlines:
            self.outlines_toggle_requested.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._note_timer.stop()
            self._hide_note()
            self._clear_selection()
            event.accept()
            return
        if (
            event.key() == Qt.Key.Key_Delete
            and self._show_outlines
            and not self._locked
            and self._selected is not None
        ):
            self.block_delete_requested.emit(self._selected.block)
            event.accept()
            return
        super().keyPressEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._pixmap_item is not None and self._fit_mode in {"page", "width"}:
            QTimer.singleShot(0, self._apply_fit)
