from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.undo import UndoManager


class UndoManagerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_push_undo_order(self) -> None:
        manager = UndoManager(max_operations=20)
        manager.push("first", {"a.jpg": {"v": 1}})
        manager.push("second", {"a.jpg": {"v": 2}})
        self.assertTrue(manager.can_undo)
        self.assertEqual(manager.top_label, "second")
        label, snapshots = manager.undo()
        self.assertEqual(label, "second")
        self.assertEqual(snapshots, {"a.jpg": {"v": 2}})
        label, snapshots = manager.undo()
        self.assertEqual(label, "first")
        self.assertFalse(manager.can_undo)
        self.assertIsNone(manager.undo())

    def test_empty_push_ignored(self) -> None:
        manager = UndoManager()
        manager.push("empty", {})
        self.assertFalse(manager.can_undo)

    def test_limit(self) -> None:
        manager = UndoManager(max_operations=3)
        for index in range(5):
            manager.push(f"op{index}", {"a.jpg": {"v": index}})
        labels = []
        while manager.can_undo:
            label, _ = manager.undo()
            labels.append(label)
        self.assertEqual(labels, ["op4", "op3", "op2"])

    def test_clear(self) -> None:
        manager = UndoManager()
        manager.push("op", {"a.jpg": None})
        manager.clear()
        self.assertFalse(manager.can_undo)


if __name__ == "__main__":
    unittest.main()
