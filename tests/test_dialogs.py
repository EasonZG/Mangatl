from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialogButtonBox

from app.ranges_dialog import VisionRangeDialog


class VisionRangeDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def make_dialog(self, thinking: str = "low") -> VisionRangeDialog:
        return VisionRangeDialog(10, 2, thinking)

    def test_default_thinking_level(self) -> None:
        dialog = self.make_dialog("low")
        self.assertEqual(dialog.thinking_level(), "low")
        dialog.thinking_combo.setCurrentIndex(
            dialog.thinking_combo.findData("high")
        )
        self.assertEqual(dialog.thinking_level(), "high")
        dialog.close()

    def test_selection_and_ok_state(self) -> None:
        dialog = self.make_dialog()
        ok_button = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.assertFalse(ok_button.isEnabled())
        dialog.edit.setText("1-3, 9")
        self.assertEqual(dialog.selected_indices(), [0, 1, 2, 8])
        self.assertTrue(ok_button.isEnabled())
        self.assertIn("已选 4 页", dialog.preview.text())

        dialog.edit.setText("0")
        self.assertEqual(dialog.selected_indices(), [])
        self.assertFalse(ok_button.isEnabled())
        dialog.close()

    def test_force_option(self) -> None:
        dialog = self.make_dialog()
        self.assertFalse(dialog.force())
        dialog.force_box.setChecked(True)
        self.assertTrue(dialog.force())
        dialog.close()


if __name__ == "__main__":
    unittest.main()
