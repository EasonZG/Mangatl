from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from core import config


class SettingsDialog(QDialog):
    def __init__(
        self,
        key_present: bool,
        model: str,
        vision_model: str,
        thinking_level: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setMinimumWidth(480)

        self.key_edit = QLineEdit(self)
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        if key_present:
            self.key_edit.setPlaceholderText("已找到 API key，留空则保持不变")
        else:
            self.key_edit.setPlaceholderText("粘贴 DeepSeek API key")

        self.save_key = QCheckBox("保存到 Windows 凭据管理器", self)
        self.save_key.setChecked(True)

        self.model_edit = QLineEdit(self)
        self.model_edit.setText(model)

        self.vision_model_edit = QLineEdit(self)
        self.vision_model_edit.setText(vision_model)

        self.thinking_combo = QComboBox(self)
        for level in config.THINKING_LEVELS:
            self.thinking_combo.addItem(config.THINKING_LABELS[level], level)
        level = (thinking_level or "off").lower()
        index = self.thinking_combo.findData(level)
        self.thinking_combo.setCurrentIndex(index if index >= 0 else 0)

        form = QFormLayout()
        form.addRow("API key", self.key_edit)
        form.addRow("", self.save_key)
        form.addRow("文本翻译模型", self.model_edit)
        form.addRow("视觉精翻模型", self.vision_model_edit)
        form.addRow("精翻思考深度", self.thinking_combo)

        hint = QLabel(
            "翻译会把当前页的日文文本发送到 DeepSeek；视觉精翻会额外发送"
            "带有框线编号的整页图片。API key 也可以通过环境变量或 key.txt 提供。",
            self,
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#777;font-size:12px;")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if ok_button is not None:
            ok_button.setText("确定")
        if cancel_button is not None:
            cancel_button.setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(hint)
        layout.addStretch(1)
        layout.addWidget(buttons)

    def values(self) -> tuple[str, bool, str, str, str]:
        return (
            self.key_edit.text().strip(),
            self.save_key.isChecked(),
            self.model_edit.text().strip() or "deepseek-chat",
            self.vision_model_edit.text().strip() or "deepseek-flash",
            str(self.thinking_combo.currentData() or "off"),
        )
