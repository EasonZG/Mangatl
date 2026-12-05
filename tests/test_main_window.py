from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from unittest import mock

from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from app.main_window import MainWindow
from core import config
from core.store import ProjectStore
from core.types import PageData, TextBlock


class MainWindowUndoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.folder = Path(self.tempdir.name)
        self._old_settings_file = config.SETTINGS_FILE
        config.SETTINGS_FILE = self.folder / "settings.ini"
        self.addCleanup(
            setattr, config, "SETTINGS_FILE", self._old_settings_file
        )
        self.image_path = self.folder / "page1.png"
        Image.new("RGB", (600, 900), "white").save(self.image_path)
        Image.new("RGB", (600, 900), "white").save(self.folder / "page2.png")
        store = ProjectStore(self.folder)
        stat = self.image_path.stat()
        page = PageData(
            image=self.image_path.name,
            width=600,
            height=900,
            image_size=stat.st_size,
            image_mtime=stat.st_mtime,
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
        store.save_page(self.image_path, page)
        self.store = store
        self.window = MainWindow()
        self.window.resize(1200, 800)
        self.window.show()
        self.window.load_folder(self.folder)
        self.app.processEvents()

    def tearDown(self) -> None:
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.tempdir.cleanup()

    def _json_blocks(self, image_path: Path | None = None) -> list[dict]:
        path = self.store.page_json_path(image_path or self.image_path)
        return json.loads(path.read_text(encoding="utf-8"))["blocks"]

    def _drag(self, dx: int, dy: int) -> None:
        item = self.window.view._items[0]
        start = self.window.view.mapFromScene(item.rect.center())
        viewport = self.window.view.viewport()

        def send(event_type, pos, button, buttons) -> None:
            QApplication.sendEvent(
                viewport,
                QMouseEvent(
                    event_type,
                    QPointF(pos),
                    QPointF(viewport.mapToGlobal(pos)),
                    button,
                    buttons,
                    Qt.KeyboardModifier.NoModifier,
                ),
            )

        send(
            QEvent.Type.MouseButtonPress,
            start,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
        )
        end = QPoint(start.x() + dx, start.y() + dy)
        send(
            QEvent.Type.MouseMove,
            end,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
        )
        send(
            QEvent.Type.MouseButtonRelease,
            end,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
        )
        self.app.processEvents()

    def test_drag_saves_and_undo_restores(self) -> None:
        old = self._json_blocks()[0]["bbox"][:]
        self._drag(25, 25)
        new = self._json_blocks()[0]["bbox"][:]
        self.assertNotEqual(old, new)
        self.assertTrue(self.window.undo_action.isEnabled())
        self.assertEqual(self.window.undo.top_label, "移动文本框")

        self.window.undo_action.trigger()
        self.app.processEvents()
        restored = self._json_blocks()[0]["bbox"][:]
        self.assertEqual(restored, old)
        self.assertFalse(self.window.undo.can_undo)
        self.assertFalse(self.window.undo_action.isEnabled())

    def test_delete_and_undo(self) -> None:
        item = self.window.view._items[0]
        item.selected.emit(item)
        QTest.keyClick(self.window.view, Qt.Key.Key_Delete)
        self.app.processEvents()
        self.assertEqual(len(self._json_blocks()), 1)
        self.assertEqual(self.window.undo.top_label, "删除文本框")

        self.window.undo_action.trigger()
        self.app.processEvents()
        blocks = self._json_blocks()
        self.assertEqual(len(blocks), 2)
        self.assertEqual(blocks[0]["id"], "b00")

    def test_undo_removes_page_created_after_snapshot(self) -> None:
        second = self.folder / "page2.png"
        snapshots = self.window._capture_pages([1])
        self.assertIsNone(snapshots[str(second)])
        store = ProjectStore(self.folder)
        store.save_page(second, PageData(image=second.name, width=600, height=900))
        self.assertTrue(store.page_json_path(second).is_file())

        self.window._restore_snapshots(snapshots)
        self.assertFalse(store.page_json_path(second).is_file())

    def test_vision_finish_pushes_pending_undo(self) -> None:
        snapshot = self.window._capture_pages([0])
        self.window._pending_undo = ("精翻本页", snapshot)
        self.window._on_worker_finished(
            {
                "modified": [0],
                "completed": [0],
                "skipped": [],
                "failed": [],
                "corrected": 2,
                "added": 1,
                "skipped_blocks": 0,
                "low_confidence": 0,
                "input_tokens": 10,
                "output_tokens": 5,
            }
        )
        self.app.processEvents()
        self.assertEqual(self.window.undo.top_label, "精翻本页")
        self.assertTrue(self.window.undo.can_undo)
        self.assertIn("修正 2 块", self.window.status_label.text())

    def test_last_folder_remembered_and_dialog_starts_at_parent(self) -> None:
        expected = str(self.folder.resolve())
        parent = str(self.folder.resolve().parent)
        self.assertEqual(self.window._last_folder, expected)
        self.assertEqual(self.window._dialog_start_dir(), parent)

        with mock.patch.object(
            QFileDialog, "getExistingDirectory", return_value=""
        ) as dialog:
            self.window.open_folder()
        dialog.assert_called_once()
        self.assertEqual(dialog.call_args.args[2], parent)

        second = MainWindow()
        self.addCleanup(second.deleteLater)
        self.assertEqual(second._last_folder, expected)
        self.assertEqual(second._dialog_start_dir(), parent)
        second.close()

    def test_dialog_starts_at_parent_of_nested_volume(self) -> None:
        series = self.folder / "series"
        volume = series / "vol1"
        volume.mkdir(parents=True)
        self.window._last_folder = str(volume)
        self.assertEqual(self.window._dialog_start_dir(), str(series))

    def test_dialog_start_falls_back_when_parent_missing(self) -> None:
        missing = self.folder / "missing" / "sub"
        self.window._last_folder = str(missing)
        self.assertEqual(self.window._dialog_start_dir(), str(self.folder))

    def test_vision_finish_without_modification_does_not_push(self) -> None:
        snapshot = self.window._capture_pages([0])
        self.window._pending_undo = ("精翻范围", snapshot)
        self.window._on_worker_finished(
            {
                "modified": [],
                "completed": [],
                "skipped": [0],
                "failed": [],
                "corrected": 0,
                "added": 0,
                "skipped_blocks": 0,
                "low_confidence": 0,
                "input_tokens": 0,
                "output_tokens": 0,
            }
        )
        self.app.processEvents()
        self.assertFalse(self.window.undo.can_undo)


if __name__ == "__main__":
    unittest.main()
