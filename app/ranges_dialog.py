from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core import config
from core.ranges import parse_page_ranges


class VisionRangeDialog(QDialog):
    def __init__(
        self,
        total_pages: int,
        current_page: int,
        thinking_level: str = "off",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("精翻范围")
        self.setMinimumWidth(520)
        self._total = max(0, int(total_pages))
        self._current = max(0, int(current_page))
        self._indices: list[int] = []

        hint = QLabel(
            "输入页码，从 1 开始，例如 1-5, 8, 10-12；也可以输入“全部”。",
            self,
        )
        hint.setWordWrap(True)

        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText("例如 1-5, 8")
        self.edit.textChanged.connect(self._validate)

        current_button = QPushButton("当前页", self)
        current_button.clicked.connect(
            lambda: self.edit.setText(str(self._current + 1))
        )
        all_button = QPushButton("全部", self)
        all_button.clicked.connect(
            lambda: self.edit.setText(f"1-{self._total}")
        )
        quick = QHBoxLayout()
        quick.addWidget(current_button)
        quick.addWidget(all_button)
        quick.addStretch(1)

        self.thinking_combo = QComboBox(self)
        for level in config.THINKING_LEVELS:
            self.thinking_combo.addItem(config.THINKING_LABELS[level], level)
        index = self.thinking_combo.findData((thinking_level or "off").lower())
        self.thinking_combo.setCurrentIndex(index if index >= 0 else 0)

        self.force_box = QCheckBox("强制重做（不跳过未变化的页面）", self)
        self.force_box.setChecked(False)

        options = QFormLayout()
        options.addRow("思考深度", self.thinking_combo)

        self.preview = QLabel("", self)
        self.preview.setStyleSheet("color:#666;")

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel_button = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if ok_button is not None:
            ok_button.setText("开始精翻")
        if cancel_button is not None:
            cancel_button.setText("取消")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self.edit)
        layout.addLayout(quick)
        layout.addLayout(options)
        layout.addWidget(self.force_box)
        layout.addWidget(self.preview)
        layout.addStretch(1)
        layout.addWidget(self.buttons)

        self._validate(self.edit.text())
        self.edit.setFocus()

    def _validate(self, text: str) -> None:
        try:
            self._indices = parse_page_ranges(text, self._total)
        except ValueError as exc:
            self._indices = []
            self.preview.setText(str(exc))
            self.preview.setStyleSheet("color:#c0392b;")
        else:
            self.preview.setText(f"已选 {len(self._indices)} 页")
            self.preview.setStyleSheet("color:#1e8449;")
        ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_button is not None:
            ok_button.setEnabled(bool(self._indices))

    def selected_indices(self) -> list[int]:
        return list(self._indices)

    def force(self) -> bool:
        return self.force_box.isChecked()

    def thinking_level(self) -> str:
        return str(self.thinking_combo.currentData() or "off")
