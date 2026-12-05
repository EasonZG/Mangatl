from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.page_view import PageView
from core.types import PageData, TextBlock


class PageViewInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.image_path = Path(self.tempdir.name) / "page.png"
        Image.new("RGB", (600, 900), "white").save(self.image_path)
        self.page = PageData(
            image=self.image_path.name,
            width=600,
            height=900,
            blocks=[
                TextBlock(
                    id="b00",
                    bbox=[50, 50, 150, 250],
                    text="あ",
                    translation="啊",
                ),
                TextBlock(
                    id="b01",
                    bbox=[300, 100, 400, 300],
                    text="い",
                    translation="伊",
                ),
            ],
        )
        self.view = PageView()
        self.view.resize(600, 800)
        self.view.show()
        self.view.set_page(self.image_path, self.page, preserve_view=False)
        self.app.processEvents()
        self.geometry: list[tuple[str, str, list[int]]] = []
        self.view.block_geometry_changed.connect(
            lambda block, kind: self.geometry.append(
                (block.id, kind, list(block.bbox))
            )
        )

    def tearDown(self) -> None:
        self.view.close()
        self.view.deleteLater()
        self.app.processEvents()
        self.tempdir.cleanup()

    # -- helpers ----------------------------------------------------------
    def _send(self, event_type, pos: QPoint, button, buttons) -> None:
        event = QMouseEvent(
            event_type,
            QPointF(pos),
            QPointF(self.view.viewport().mapToGlobal(pos)),
            button,
            buttons,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(self.view.viewport(), event)

    def _drag(self, start: QPoint, dx: int, dy: int, steps: int = 4) -> None:
        self._send(
            QEvent.Type.MouseButtonPress,
            start,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
        )
        for index in range(1, steps + 1):
            point = QPoint(
                start.x() + round(dx * index / steps),
                start.y() + round(dy * index / steps),
            )
            self._send(
                QEvent.Type.MouseMove,
                point,
                Qt.MouseButton.NoButton,
                Qt.MouseButton.LeftButton,
            )
        self._send(
            QEvent.Type.MouseButtonRelease,
            QPoint(start.x() + dx, start.y() + dy),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
        )
        self.app.processEvents()

    def _click(self, pos: QPoint, wait_ms: int = 0) -> None:
        QTest.mouseClick(
            self.view.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            pos,
        )
        if wait_ms:
            QTest.qWait(wait_ms)
        self.app.processEvents()

    def _block_point(self, item) -> QPoint:
        return self.view.mapFromScene(item.rect.center())

    # -- tests ------------------------------------------------------------
    def test_note_hover_delay_and_click(self) -> None:
        item = self.view._items[0]
        self.view._on_hover_changed(item.block, True)
        self.app.processEvents()
        self.assertTrue(self.view._note.isVisible())

        self.view._on_hover_changed(item.block, False)
        QTest.qWait(200)
        self.assertTrue(self.view._note.isVisible())
        QTest.qWait(250)
        self.assertFalse(self.view._note.isVisible())

        self.view._on_hover_changed(item.block, True)
        self.app.processEvents()
        self.view._on_note_hover_changed(True)
        QTest.qWait(450)
        self.assertTrue(self.view._note.isVisible())

        edits: list[str] = []
        self.view.block_edit_requested.connect(lambda block: edits.append(block.id))
        note_center = self.view.mapFromScene(self.view._note._rect.center())
        self._click(note_center, wait_ms=20)
        self.assertEqual(edits, ["b00"])
        self.assertFalse(self.view._note.isVisible())

    def test_block_drag_and_handle_resize(self) -> None:
        item = self.view._items[0]
        start = self._block_point(item)
        old = list(item.block.bbox)
        self._drag(start, 30, 20)
        self.assertEqual(self.geometry[-1][0], "b00")
        self.assertEqual(self.geometry[-1][1], "move")
        self.assertEqual(item.block.bbox[0], old[0] + 30)
        self.assertEqual(item.block.bbox[1], old[1] + 20)

        item = self.view._items[0]
        top_left = (item.rect.left(), item.rect.top())
        handle_center = self.view.mapFromScene(item._handle_rect().center())
        old_bbox = list(item.block.bbox)
        self._drag(handle_center, 40, 30)
        self.assertEqual(self.geometry[-1][1], "resize")
        self.assertAlmostEqual(item.rect.left(), top_left[0], delta=0.6)
        self.assertAlmostEqual(item.rect.top(), top_left[1], delta=0.6)
        self.assertGreater(item.rect.right(), old_bbox[2])
        self.assertGreater(item.rect.bottom(), old_bbox[3])

    def test_click_selects_and_blank_clears(self) -> None:
        item = self.view._items[0]
        self._click(self._block_point(item), wait_ms=10)
        self.assertIsNotNone(self.view.active_block())
        self.assertEqual(self.view.active_block().id, "b00")
        self._click(QPoint(300, 500), wait_ms=10)
        self.assertIsNone(self.view.active_block())

    def test_lock_blocks_drag_but_allows_note(self) -> None:
        self.view.set_locked(True)
        item = self.view._items[0]
        old = list(item.block.bbox)
        self._drag(self._block_point(item), 40, 40)
        self.assertEqual(item.block.bbox, old)
        self.assertEqual(self.geometry, [])
        self.view._on_hover_changed(item.block, True)
        self.app.processEvents()
        self.assertTrue(self.view._note.isVisible())

    def test_locked_handle_click_does_not_toggle_outlines(self) -> None:
        self.view.set_locked(True)
        item = self.view._items[0]
        handle_point = self.view.mapFromScene(item._handle_rect().center())
        toggles: list[int] = []
        self.view.outlines_toggle_requested.connect(lambda: toggles.append(1))
        self._click(handle_point, wait_ms=10)
        self.assertEqual(toggles, [])

    def test_hidden_outlines_disable_interaction_and_blank_restores(self) -> None:
        self.view.set_outlines_visible(False)
        item = self.view._items[0]
        self.assertFalse(item.isVisible())
        self.view._on_hover_changed(item.block, True)
        self.app.processEvents()
        self.assertFalse(self.view._note.isVisible())

        toggles: list[int] = []
        self.view.outlines_toggle_requested.connect(lambda: toggles.append(1))
        self._click(QPoint(300, 400), wait_ms=10)
        self.assertEqual(toggles, [1])
        self._click(QPoint(300, 420), wait_ms=10)
        self.assertEqual(toggles, [1])

    def test_edge_turn_and_rtl(self) -> None:
        previous: list[int] = []
        following: list[int] = []
        self.view.previous_page_requested.connect(lambda: previous.append(1))
        self.view.next_page_requested.connect(lambda: following.append(1))

        self._click(QPoint(5, 400), wait_ms=200)
        self.assertEqual(len(previous), 1)
        self.assertEqual(len(following), 0)

        self.view.set_reading_rtl(True)
        self._click(QPoint(5, 400), wait_ms=200)
        self.assertEqual(len(previous), 1)
        self.assertEqual(len(following), 1)

        self.view.set_reading_rtl(False)
        self._click(QPoint(595, 400), wait_ms=200)
        self.assertEqual(len(following), 2)

    def test_note_in_edge_does_not_turn_page(self) -> None:
        # 将第一个框移到左边缘，使便签靠近翻页区。
        item = self.view._items[0]
        item.rect = item.rect.translated(-40, 0)
        item.block.bbox = [
            int(item.rect.left()),
            int(item.rect.top()),
            int(item.rect.right()),
            int(item.rect.bottom()),
        ]
        self.view._on_hover_changed(item.block, True)
        self.app.processEvents()
        note_center = self.view.mapFromScene(self.view._note._rect.center())
        if note_center.x() < self.view.viewport().width() * 0.2:
            previous: list[int] = []
            self.view.previous_page_requested.connect(lambda: previous.append(1))
            edits: list[str] = []
            self.view.block_edit_requested.connect(
                lambda block: edits.append(block.id)
            )
            self._click(note_center, wait_ms=20)
            self.assertEqual(previous, [])
            self.assertEqual(edits, ["b00"])

    def test_escape_and_delete(self) -> None:
        item = self.view._items[0]
        item.selected.emit(item)
        self.assertIsNotNone(self.view.active_block())
        QTest.keyClick(self.view, Qt.Key.Key_Escape)
        self.app.processEvents()
        self.assertIsNone(self.view.active_block())

        item.selected.emit(item)
        deletes: list[str] = []
        self.view.block_delete_requested.connect(
            lambda block: deletes.append(block.id)
        )
        QTest.keyClick(self.view, Qt.Key.Key_Delete)
        self.assertEqual(deletes, ["b00"])

        self.view.set_locked(True)
        item.selected.emit(item)
        QTest.keyClick(self.view, Qt.Key.Key_Delete)
        self.assertEqual(deletes, ["b00"])

    def test_note_goes_above_when_below_blocked(self) -> None:
        page = PageData(
            image=self.image_path.name,
            width=600,
            height=900,
            blocks=[
                TextBlock(
                    id="b00",
                    bbox=[50, 50, 150, 150],
                    text="あ",
                    translation="啊",
                ),
                TextBlock(
                    id="b01",
                    bbox=[40, 170, 160, 400],
                    text="い",
                    translation="伊",
                ),
            ],
        )
        self.view.set_page(self.image_path, page, preserve_view=False)
        self.app.processEvents()
        item = self.view._items[0]
        self.view._on_hover_changed(item.block, True)
        self.app.processEvents()
        note = self.view._note._rect
        self.assertLessEqual(note.bottom(), item.rect.top() + 1.0)

    def test_note_uses_side_for_tall_block(self) -> None:
        page = PageData(
            image=self.image_path.name,
            width=600,
            height=900,
            blocks=[
                TextBlock(
                    id="b00",
                    bbox=[50, 100, 150, 700],
                    text="あ",
                    translation="啊",
                )
            ],
        )
        self.view.set_page(self.image_path, page, preserve_view=False)
        self.app.processEvents()
        item = self.view._items[0]
        self.view._on_hover_changed(item.block, True)
        self.app.processEvents()
        note = self.view._note._rect
        self.assertTrue(
            note.left() >= item.rect.right() - 1.0
            or note.right() <= item.rect.left() + 1.0
        )

    def test_double_click_block_emits_deferred(self) -> None:
        item = self.view._items[0]
        double: list[str] = []
        self.view.block_double_clicked.connect(
            lambda block: double.append(block.id)
        )
        self.view._on_block_double_clicked(item.block)
        self.assertEqual(double, [])
        self.app.processEvents()
        self.assertEqual(double, ["b00"])


if __name__ == "__main__":
    unittest.main()
