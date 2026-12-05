from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QTextDocument,
    QTextOption,
)
from PySide6.QtWidgets import QGraphicsObject


class TranslationNoteItem(QGraphicsObject):
    """页面坐标中的译文便签，白底细黑框，可悬停、可点击编辑。"""

    hover_changed = Signal(bool)
    clicked = Signal(object)

    # 正文字号 = 页面宽度 * FONT_RATIO，再限制在 MIN_FONT_PX 到 MAX_FONT_PX 之间。
    # 想整体放大或缩小，优先改 FONT_RATIO；页面特别宽时同步调大 MAX_FONT_PX。
    MIN_FONT_PX = 13.0
    MAX_FONT_PX = 30.0
    FONT_RATIO = 0.018
    # 便签最大宽度占页面宽度的比例，只影响换行和盒子宽度，不改变字号。
    MAX_WIDTH_RATIO = 0.22
    # 内边距 = 字号 * PADDING_RATIO，只影响留白和盒子大小。
    PADDING_RATIO = 0.30
    # 便签与文本框的间距 = 字号 * GAP_RATIO。
    GAP_RATIO = 0.38

    def __init__(self) -> None:
        super().__init__()
        self._rect = QRectF()
        self._block = None
        self._content_width = 0.0
        self._content_height = 0.0
        self._padding = 5.0
        self._document = QTextDocument()
        self._document.setDocumentMargin(0.0)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        option.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._document.setDefaultTextOption(option)
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setZValue(100.0)
        self.hide()

    @property
    def block(self):
        return self._block

    def boundingRect(self) -> QRectF:
        if self._rect.isEmpty():
            return QRectF()
        return self._rect.adjusted(-3.0, -3.0, 3.0, 3.0)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(self._rect)
        return path

    def mousePressEvent(self, event) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._block is not None
        ):
            event.accept()
            self.clicked.emit(self._block)
            return
        super().mousePressEvent(event)

    def hoverEnterEvent(self, event) -> None:
        self.hover_changed.emit(True)
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        self.hover_changed.emit(False)
        super().hoverLeaveEvent(event)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        if self._rect.isEmpty():
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        border = QPen(QColor("#161616"))
        border.setWidthF(1.1)
        border.setCosmetic(True)
        painter.setPen(border)
        painter.setBrush(QColor("#ffffff"))
        painter.drawRect(self._rect)

        painter.translate(self._rect.topLeft() + QPointF(self._padding, self._padding))
        self._document.drawContents(
            painter,
            QRectF(0.0, 0.0, self._content_width, self._content_height + 1.0),
        )

    def show_for_block(
        self,
        block,
        block_rect: QRectF,
        image_width: float,
        image_height: float,
        obstacles: list[QRectF],
    ) -> None:
        text = (block.translation or "").strip() or "（未翻译）"
        font_px = max(
            self.MIN_FONT_PX,
            min(self.MAX_FONT_PX, image_width * self.FONT_RATIO),
        )
        padding = max(3.0, round(font_px * self.PADDING_RATIO))
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(round(font_px))
        font.setWeight(QFont.Weight.Normal)
        self._document.setDefaultFont(font)
        self._document.setPlainText(text)
        self._document.setTextWidth(-1.0)

        max_content_width = max(
            font_px * 3.0,
            image_width * self.MAX_WIDTH_RATIO - 2.0 * padding,
        )
        ideal_width = max(font_px * 2.5, self._document.idealWidth())
        content_width = min(max_content_width, ideal_width)
        self._document.setTextWidth(content_width)
        content_height = self._document.size().height()

        note_width = content_width + 2.0 * padding
        note_height = content_height + 2.0 * padding
        margin = 3.0
        gap = max(4.0, font_px * self.GAP_RATIO)
        max_x = max(margin, image_width - margin - note_width)
        max_y = max(margin, image_height - margin - note_height)

        def clamped(x: float, y: float) -> QRectF:
            return QRectF(
                min(max(x, margin), max_x),
                min(max(y, margin), max_y),
                note_width,
                note_height,
            )

        below_y = block_rect.bottom() + gap
        above_y = block_rect.top() - gap - note_height
        right_x = block_rect.right() + gap
        left_x = block_rect.left() - gap - note_width
        candidates: list[tuple[str, QRectF]] = []
        seen_rects: set[tuple[int, int, int, int]] = set()

        def add(kind: str, x: float, y: float) -> None:
            rect = clamped(x, y)
            key = (
                round(rect.x()),
                round(rect.y()),
                round(rect.width()),
                round(rect.height()),
            )
            if key in seen_rects:
                return
            seen_rects.add(key)
            candidates.append((kind, rect))

        xs = (
            block_rect.left(),
            block_rect.center().x() - note_width / 2.0,
            block_rect.right() - note_width,
        )
        for x in xs:
            add("below", x, below_y)
            add("above", x, above_y)
        ys = (
            block_rect.top(),
            block_rect.center().y() - note_height / 2.0,
            block_rect.bottom() - note_height,
        )
        for y in ys:
            add("right", right_x, y)
            add("left", left_x, y)

        def overlap_area(rect: QRectF, others: list[QRectF]) -> float:
            total = 0.0
            for other in others:
                inter = rect.intersected(other)
                if not inter.isEmpty():
                    total += inter.width() * inter.height()
            return total

        padded_obstacles = [
            other.adjusted(-4.0, -4.0, 4.0, 4.0) for other in obstacles
        ]
        padded_block = block_rect.adjusted(-3.0, -3.0, 3.0, 3.0)
        preference = {"below": 0.0, "above": 24.0, "right": 60.0, "left": 60.0}

        def score(item: tuple[str, QRectF]) -> tuple[float, float]:
            kind, rect = item
            obstacle_overlap = overlap_area(rect, padded_obstacles)
            block_overlap = overlap_area(rect, [padded_block])
            center = rect.center()
            block_center = block_rect.center()
            distance = (
                (center.x() - block_center.x()) ** 2
                + (center.y() - block_center.y()) ** 2
            ) ** 0.5
            return (
                obstacle_overlap * 4.0 + block_overlap * 12.0,
                preference[kind] + distance,
            )

        chosen = min(candidates, key=score)[1]

        self.prepareGeometryChange()
        self._rect = chosen
        self._block = block
        self._content_width = content_width
        self._content_height = content_height
        self._padding = padding
        self.update()
        self.show()
