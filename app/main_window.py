from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Iterable

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTextEdit,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from core import config
from core.store import ProjectStore

from .page_view import PageView
from .qt_image import load_thumbnail
from .ranges_dialog import VisionRangeDialog
from .settings_dialog import SettingsDialog
from .undo import UndoManager
from .worker import PipelineWorker


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Mangatl")
        self.resize(1320, 880)

        self.store: ProjectStore | None = None
        self.current_index = -1
        self.worker: PipelineWorker | None = None
        self.model = config.DEEPSEEK_MODEL
        self.vision_model = config.DEEPSEEK_VISION_MODEL
        self.vision_thinking = config.VISION_THINKING_LEVEL
        self._busy = False
        self._pending_undo: tuple[str, dict[str, dict[str, Any] | None]] | None = None
        try:
            self.api_key: str | None = config.load_api_key()
        except Exception:
            self.api_key = None
        self._syncing = False
        self._thumb_queue: list[tuple[QListWidgetItem, Path]] = []
        self.undo = UndoManager(parent=self)
        self.undo.changed.connect(self._update_action_state)
        try:
            self._settings = QSettings(
                str(config.SETTINGS_FILE),
                QSettings.Format.IniFormat,
            )
        except Exception:
            self._settings = None
        if self._settings is not None:
            try:
                saved_thinking = str(
                    self._settings.value(
                        "vision/thinking", self.vision_thinking
                    )
                ).lower()
            except Exception:
                saved_thinking = self.vision_thinking
            if saved_thinking in config.THINKING_LEVELS:
                self.vision_thinking = saved_thinking
        self._last_folder = ""
        if self._settings is not None:
            try:
                self._last_folder = str(
                    self._settings.value("paths/last_folder", "") or ""
                )
            except Exception:
                self._last_folder = ""

        self._build_actions()
        self._build_ui()
        self._build_menus()
        self._update_action_state()

    def _build_actions(self) -> None:
        self.open_action = QAction("打开文件夹", self)
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_action.triggered.connect(self.open_folder)

        self.quit_action = QAction("退出", self)
        self.quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        self.quit_action.triggered.connect(self.close)

        self.process_all_action = QAction("处理全部", self)
        self.process_all_action.setShortcut(QKeySequence("Ctrl+Return"))
        self.process_all_action.triggered.connect(lambda: self.start_processing("all"))

        self.process_page_action = QAction("处理本页", self)
        self.process_page_action.setShortcut(QKeySequence("F5"))
        self.process_page_action.triggered.connect(lambda: self.start_processing("page"))

        self.vision_page_action = QAction("精翻本页", self)
        self.vision_page_action.setShortcut(QKeySequence("Ctrl+F5"))
        self.vision_page_action.setStatusTip(
            "把本页整页图发给 deepseek-flash，校正日文并找出漏检文字"
        )
        self.vision_page_action.triggered.connect(self.vision_current_page)

        self.vision_range_action = QAction("精翻范围…", self)
        self.vision_range_action.setStatusTip("按页码范围批量执行视觉精翻")
        self.vision_range_action.triggered.connect(self.vision_range)

        self.vision_thinking_group = QActionGroup(self)
        self.vision_thinking_group.setExclusive(True)
        self.vision_thinking_actions: dict[str, QAction] = {}
        for level in config.THINKING_LEVELS:
            thinking_action = QAction(config.THINKING_LABELS[level], self)
            thinking_action.setCheckable(True)
            thinking_action.setChecked(level == self.vision_thinking)
            thinking_action.triggered.connect(
                lambda checked=False, value=level: self._set_vision_thinking(value)
            )
            self.vision_thinking_group.addAction(thinking_action)
            self.vision_thinking_actions[level] = thinking_action

        self.translate_all_action = QAction("翻译全部", self)
        self.translate_all_action.setShortcut(QKeySequence("Ctrl+T"))
        self.translate_all_action.triggered.connect(
            lambda: self.start_processing("translate_all")
        )

        self.redo_page_action = QAction("重新识别本页", self)
        self.redo_page_action.setShortcut(QKeySequence("Ctrl+Shift+F5"))
        self.redo_page_action.setStatusTip(
            "重新检测并 OCR 本页，会覆盖本页的手工框和文字修改"
        )
        self.redo_page_action.triggered.connect(self.redo_current_page)

        self.reocr_block_action = QAction("重新识别本框", self)
        self.reocr_block_action.setShortcut(QKeySequence("Ctrl+Shift+F6"))
        self.reocr_block_action.setStatusTip("只重新识别当前选中的文本框")
        self.reocr_block_action.triggered.connect(self.reocr_active_block)

        self.stop_action = QAction("停止", self)
        self.stop_action.setShortcut(QKeySequence("Ctrl+."))
        self.stop_action.triggered.connect(self.stop_processing)
        self.stop_action.setEnabled(False)

        self.settings_action = QAction("设置", self)
        self.settings_action.setShortcut(QKeySequence("Ctrl+,"))
        self.settings_action.triggered.connect(self.open_settings)

        self.prev_action = QAction("上一页", self)
        self.prev_action.setShortcut(QKeySequence(Qt.Key.Key_PageUp))
        self.prev_action.triggered.connect(self.previous_page)

        self.next_action = QAction("下一页", self)
        self.next_action.setShortcut(QKeySequence(Qt.Key.Key_PageDown))
        self.next_action.triggered.connect(self.next_page)

        self.rtl_action = QAction("从右往左阅读", self)
        self.rtl_action.setCheckable(True)
        self.rtl_action.setStatusTip("勾选后右边缘为上一页，左边缘为下一页")
        rtl = False
        if self._settings is not None:
            try:
                rtl = bool(self._settings.value("reading/rtl", False, type=bool))
            except Exception:
                rtl = False
        self.rtl_action.setChecked(rtl)
        self.rtl_action.toggled.connect(self._toggle_reading_rtl)

        self.fit_page_action = QAction("适应页面", self)
        self.fit_page_action.setShortcut(QKeySequence("Ctrl+0"))
        self.fit_page_action.triggered.connect(lambda: self.view.fit_page())

        self.fit_width_action = QAction("适应宽度", self)
        self.fit_width_action.setShortcut(QKeySequence("Ctrl+1"))
        self.fit_width_action.triggered.connect(lambda: self.view.fit_width())

        self.outlines_action = QAction("显示识别框", self)
        self.outlines_action.setCheckable(True)
        self.outlines_action.setChecked(True)
        self.outlines_action.setShortcut(QKeySequence("L"))
        self.outlines_action.setStatusTip("也可以点击页面空白处切换")
        self.outlines_action.toggled.connect(self._toggle_outlines)

        self.lock_boxes_action = QAction("锁定框", self)
        self.lock_boxes_action.setCheckable(True)
        self.lock_boxes_action.setChecked(False)
        self.lock_boxes_action.setShortcut(QKeySequence("Ctrl+L"))
        self.lock_boxes_action.setStatusTip(
            "锁定后禁止拖动、缩放和删除文本框，但仍可悬停查看和编辑译文"
        )
        self.lock_boxes_action.toggled.connect(self._toggle_lock_boxes)

        self.undo_action = QAction("撤销", self)
        self.undo_action.setShortcut(QKeySequence.StandardKey.Undo)
        self.undo_action.setEnabled(False)
        self.undo_action.triggered.connect(self._undo)

        self.about_action = QAction("关于 Mangatl", self)
        self.about_action.triggered.connect(self.show_about)

    def _build_ui(self) -> None:
        toolbar = QToolBar("主工具栏", self)
        toolbar.setMovable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addToolBar(toolbar)
        toolbar.addAction(self.process_page_action)
        toolbar.addAction(self.process_all_action)
        toolbar.addAction(self.vision_page_action)
        toolbar.addAction(self.stop_action)

        self.page_list = QListWidget(self)
        self.page_list.setViewMode(QListWidget.ViewMode.ListMode)
        self.page_list.setIconSize(QSize(72, 102))
        self.page_list.setSpacing(2)
        self.page_list.currentRowChanged.connect(self._on_row_changed)

        left = QWidget(self)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(8, 8, 4, 8)
        left_layout.addWidget(QLabel("页面"))
        left_layout.addWidget(self.page_list, 1)

        self.view = PageView(self)
        self.view.set_reading_rtl(self.rtl_action.isChecked())
        self.view.previous_page_requested.connect(self.previous_page)
        self.view.next_page_requested.connect(self.next_page)
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.addWidget(left)
        splitter.addWidget(self.view)
        splitter.setSizes([250, 1050])
        splitter.setStretchFactor(1, 1)
        self.setCentralWidget(splitter)

        self.status_label = QLabel("打开一个图片文件夹开始。")
        self.progress = QProgressBar(self)
        self.progress.setFixedWidth(220)
        self.progress.setTextVisible(True)
        self.progress.hide()
        self.statusBar().addWidget(self.status_label, 1)
        self.statusBar().addPermanentWidget(self.progress)

        self.view.block_double_clicked.connect(self._edit_block)
        self.view.block_edit_requested.connect(self._edit_block)
        self.view.block_geometry_changed.connect(self._on_block_geometry_changed)
        self.view.block_delete_requested.connect(self._delete_block)
        self.view.outlines_toggle_requested.connect(self._on_blank_toggle_outlines)

        self._thumb_timer = QTimer(self)
        self._thumb_timer.setInterval(0)
        self._thumb_timer.timeout.connect(self._load_one_thumbnail)

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu("文件")
        file_menu.addAction(self.open_action)
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)

        process_menu = self.menuBar().addMenu("处理")
        standard_menu = process_menu.addMenu("标准处理")
        standard_menu.addAction(self.process_page_action)
        standard_menu.addAction(self.process_all_action)
        vision_menu = process_menu.addMenu("精翻")
        vision_menu.addAction(self.vision_page_action)
        vision_menu.addAction(self.vision_range_action)
        thinking_menu = vision_menu.addMenu("思考深度")
        for level in config.THINKING_LEVELS:
            thinking_menu.addAction(self.vision_thinking_actions[level])
        fix_menu = process_menu.addMenu("修正")
        fix_menu.addAction(self.redo_page_action)
        fix_menu.addAction(self.reocr_block_action)
        fix_menu.addSeparator()
        fix_menu.addAction(self.translate_all_action)
        process_menu.addSeparator()
        process_menu.addAction(self.stop_action)

        edit_menu = self.menuBar().addMenu("编辑")
        edit_menu.addAction(self.undo_action)

        view_menu = self.menuBar().addMenu("视图")
        view_menu.addAction(self.prev_action)
        view_menu.addAction(self.next_action)
        view_menu.addAction(self.rtl_action)
        view_menu.addSeparator()
        view_menu.addAction(self.fit_page_action)
        view_menu.addAction(self.fit_width_action)
        view_menu.addAction(self.outlines_action)
        view_menu.addAction(self.lock_boxes_action)
        view_menu.addSeparator()
        view_menu.addAction(self.settings_action)

        help_menu = self.menuBar().addMenu("帮助")
        help_menu.addAction(self.about_action)

    # -- folder / pages ---------------------------------------------------
    def _dialog_start_dir(self) -> str:
        if self._last_folder:
            # 从上次打开目录的父目录开始，方便在同一父目录下直接选择下一篇漫画。
            candidate = Path(self._last_folder).parent
            for path in (candidate, *candidate.parents):
                try:
                    if path.is_dir():
                        return str(path)
                except OSError:
                    continue
        return str(Path.home())

    def open_folder(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            QMessageBox.information(self, "提示", "当前任务还在运行，请先等待或停止。")
            return
        folder = QFileDialog.getExistingDirectory(
            self, "选择图片文件夹", self._dialog_start_dir()
        )
        if folder:
            self.load_folder(Path(folder))

    def load_folder(self, folder: Path) -> None:
        store = ProjectStore(folder)
        images = store.images
        if not images:
            QMessageBox.information(
                self,
                "没有图片",
                "这个文件夹里没有支持的图片文件。\n"
                "支持 jpg、png、webp、bmp、gif、tif。",
            )
            return

        self.store = store
        self.current_index = -1
        self._pending_undo = None
        self._last_folder = str(folder.resolve())
        if self._settings is not None:
            try:
                self._settings.setValue("paths/last_folder", self._last_folder)
                self._settings.sync()
            except Exception:
                pass
        self.undo.clear()
        self._populate_page_list()
        self._update_action_state()
        self.status_label.setText(f"已打开 {folder.name}，共 {len(images)} 页。")
        self.statusBar().showMessage(self._page_turn_hint(), 7000)
        self.setWindowTitle(f"{folder.name} - Mangatl")
        if images:
            self._syncing = True
            self.page_list.setCurrentRow(0)
            self._syncing = False
            self.load_page(0, preserve_view=False)

    def _populate_page_list(self) -> None:
        assert self.store is not None
        self._thumb_timer.stop()
        self._thumb_queue.clear()
        self._syncing = True
        self.page_list.clear()
        for index, image_path in enumerate(self.store.images):
            base_text = f"{index + 1:03d}  {image_path.name}"
            suffix = self._page_suffix(image_path)
            item = QListWidgetItem(base_text + (f"  · {suffix}" if suffix else ""))
            item.setData(Qt.ItemDataRole.UserRole, index)
            item.setData(Qt.ItemDataRole.UserRole + 1, base_text)
            item.setSizeHint(QSize(0, 104))
            self.page_list.addItem(item)
            self._thumb_queue.append((item, image_path))
        self._syncing = False
        self._thumb_timer.start()

    def _load_one_thumbnail(self) -> None:
        if not self._thumb_queue:
            self._thumb_timer.stop()
            return
        item, image_path = self._thumb_queue.pop(0)
        pixmap = load_thumbnail(image_path, width=72)
        if not pixmap.isNull():
            item.setIcon(QIcon(pixmap))
        if not self._thumb_queue:
            self._thumb_timer.stop()

    def _page_suffix(self, image_path: Path) -> str:
        if self.store is None:
            return ""
        page = self.store.load_page(image_path)
        if page is None:
            return ""
        text_blocks = [block for block in page.blocks if block.text.strip()]
        if not text_blocks:
            return "无字"
        if all(block.translation.strip() for block in text_blocks):
            return "译"
        return "OCR"

    def _refresh_item(self, index: int) -> None:
        if self.store is None or index < 0 or index >= len(self.store.images):
            return
        item = self.page_list.item(index)
        if item is None:
            return
        base_text = item.data(Qt.ItemDataRole.UserRole + 1) or ""
        suffix = self._page_suffix(self.store.images[index])
        item.setText(base_text + (f"  · {suffix}" if suffix else ""))

    def _on_row_changed(self, row: int) -> None:
        if self._syncing:
            return
        self.load_page(row)

    def load_page(self, index: int, preserve_view: bool = True) -> None:
        if self.store is None:
            return
        images = self.store.images
        if index < 0 or index >= len(images):
            return
        self.current_index = index
        image_path = images[index]
        page = self.store.load_page(image_path)
        self.view.set_page(image_path, page, preserve_view=preserve_view)
        if self.page_list.currentRow() != index:
            self._syncing = True
            self.page_list.setCurrentRow(index)
            self._syncing = False
        self._update_status()

    def _update_status(self) -> None:
        if self.store is None:
            self.status_label.setText("打开一个图片文件夹开始。")
            return
        images = self.store.images
        index = self.current_index
        if index < 0 or index >= len(images):
            return
        self.setWindowTitle(f"{images[index].name} - {index + 1}/{len(images)} - Mangatl")
        page = self.view.page
        if page is None:
            self.status_label.setText(f"第 {index + 1} / {len(images)} 页 · 未处理")
            return
        text_blocks = [block for block in page.blocks if block.text.strip()]
        translated = sum(1 for block in text_blocks if block.translation.strip())
        self.status_label.setText(
            f"第 {index + 1} / {len(images)} 页 · "
            f"{page.width}x{page.height} · "
            f"文本块 {len(page.blocks)} · 已翻译 {translated}"
        )

    def _toggle_outlines(self, checked: bool) -> None:
        self.view.set_outlines_visible(checked)
        if checked:
            self.statusBar().showMessage("已显示识别框。点击页面空白可隐藏。", 3000)
        else:
            self.statusBar().showMessage(
                "已隐藏识别框和译文。点击页面空白处恢复显示。", 4000
            )

    def _on_blank_toggle_outlines(self) -> None:
        self.outlines_action.setChecked(not self.outlines_action.isChecked())

    def _set_vision_thinking(self, level: str, persist: bool = True) -> None:
        level = str(level or "off").lower()
        if level not in config.THINKING_LEVELS:
            level = "off"
        changed = level != self.vision_thinking
        self.vision_thinking = level
        action = self.vision_thinking_actions.get(level)
        if action is not None and not action.isChecked():
            action.setChecked(True)
        self.vision_page_action.setStatusTip(
            f"把本页整页图发给视觉模型校正日文（当前思考深度：{level}）"
        )
        if persist and self._settings is not None:
            try:
                self._settings.setValue("vision/thinking", level)
                self._settings.sync()
            except Exception:
                pass
        if changed:
            self.statusBar().showMessage(f"精翻思考深度：{level}", 3000)

    def _toggle_lock_boxes(self, checked: bool) -> None:
        self.view.set_locked(checked)
        if checked:
            self.statusBar().showMessage(
                "已锁定框：不能拖动、缩放或删除，仍可悬停查看和点击译文编辑。",
                5000,
            )
        else:
            self.statusBar().showMessage("已解锁框。", 3000)

    def _page_turn_hint(self) -> str:
        if self.rtl_action.isChecked():
            return "点击页面边缘翻页：右边缘上一页，左边缘下一页；PageUp/PageDown 也可翻页。"
        return "点击页面边缘翻页：左边缘上一页，右边缘下一页；PageUp/PageDown 也可翻页。"

    def _toggle_reading_rtl(self, checked: bool) -> None:
        if hasattr(self, "view"):
            self.view.set_reading_rtl(checked)
        if self._settings is not None:
            try:
                self._settings.setValue("reading/rtl", checked)
                self._settings.sync()
            except Exception:
                pass
        self.statusBar().showMessage(self._page_turn_hint(), 5000)

    def previous_page(self) -> None:
        if self.store is None:
            return
        if self.current_index <= 0:
            self.statusBar().showMessage("已经是第一页", 1500)
            return
        self.load_page(self.current_index - 1)

    def next_page(self) -> None:
        if self.store is None:
            return
        if self.current_index >= len(self.store.images) - 1:
            self.statusBar().showMessage("已经是最后一页", 1500)
            return
        self.load_page(self.current_index + 1)

    # -- snapshots / undo -------------------------------------------------
    def _read_page_json(self, image_path: Path) -> dict[str, Any] | None:
        if self.store is None:
            return None
        path = self.store.page_json_path(image_path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def _capture_pages(self, indices: Iterable[int]) -> dict[str, dict[str, Any] | None]:
        if self.store is None:
            return {}
        snapshots: dict[str, dict[str, Any] | None] = {}
        images = self.store.images
        for index in sorted({int(value) for value in indices}):
            if 0 <= index < len(images):
                image_path = images[index]
                snapshots[str(image_path)] = self._read_page_json(image_path)
        return snapshots

    def _restore_snapshots(self, snapshots: dict[str, dict[str, Any] | None]) -> None:
        if self.store is None:
            return
        for image_name, data in snapshots.items():
            image_path = Path(image_name)
            if data is None:
                self.store.delete_page(image_path)
            else:
                self.store.save_page_dict(image_path, data)

    def _undo(self) -> None:
        if self.store is None or self._busy:
            return
        entry = self.undo.undo()
        if entry is None:
            return
        label, snapshots = entry
        self._restore_snapshots(snapshots)
        affected = {Path(name).name for name in snapshots}
        for index, image_path in enumerate(self.store.images):
            if image_path.name in affected:
                self._refresh_item(index)
        if (
            self.current_index >= 0
            and self.store.images[self.current_index].name in affected
        ):
            self.load_page(self.current_index, preserve_view=True)
        else:
            self._update_status()
        self.statusBar().showMessage(f"已撤销：{label}", 5000)
        self._update_action_state()

    # -- editing ----------------------------------------------------------
    def _edit_block(self, block) -> None:
        if self.store is None or self.view.page is None:
            return
        self.view.suspend_note()
        dialog = QDialog(self)
        dialog.setWindowTitle("编辑文本块")
        dialog.setMinimumWidth(520)

        info = QLabel(
            f"{block.id} · {'竖排' if block.vertical else '横排'} · "
            f"bbox={block.bbox}"
        )
        info.setStyleSheet("color:#666;")

        original_label = QLabel("OCR 原文")
        original = QTextEdit(block.text)
        original.setMinimumHeight(100)

        translation_label = QLabel("译文")
        translation = QTextEdit(block.translation)
        translation.setMinimumHeight(130)

        hint = QLabel(
            "页面上可直接拖动文本框移动，拖右下角手柄缩放；"
            "“视图 → 锁定框”可防止误改。"
        )
        hint.setStyleSheet("color:#777;font-size:12px;")
        hint.setWordWrap(True)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel,
            parent=dialog,
        )
        save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if save_button is not None:
            save_button.setText("保存")
        if cancel_button is not None:
            cancel_button.setText("取消")
        delete_button = QPushButton("删除此框", dialog)
        delete_button.setEnabled(not self.view.locked)
        if self.view.locked:
            delete_button.setToolTip("已锁定框，请先取消“锁定框”")
        buttons.addButton(
            delete_button,
            QDialogButtonBox.ButtonRole.DestructiveRole,
        )
        delete_button.clicked.connect(lambda: dialog.done(2))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)

        layout = QVBoxLayout(dialog)
        layout.addWidget(info)
        layout.addWidget(original_label)
        layout.addWidget(original)
        layout.addWidget(translation_label)
        layout.addWidget(translation)
        layout.addWidget(hint)
        layout.addWidget(buttons)

        result = dialog.exec()
        if result == 2:
            self._delete_block(block)
            self.view.after_note_edit(None)
            return
        if result != QDialog.DialogCode.Accepted:
            self.view.after_note_edit(block)
            return

        new_text = original.toPlainText().strip()
        new_translation = translation.toPlainText().strip()
        if new_text == block.text.strip() and new_translation == block.translation.strip():
            self.view.after_note_edit(block)
            return

        snapshot = self._capture_pages([self.current_index])
        block.text = new_text
        block.translation = new_translation
        block.manual = True
        self.store.save_page(self.store.images[self.current_index], self.view.page)
        self.view.update_block(block)
        self._refresh_item(self.current_index)
        self._update_status()
        self.undo.push("编辑文字", snapshot)
        self.view.after_note_edit(block)
        self.statusBar().showMessage(f"{block.id} 已保存，Ctrl+Z 可撤销。", 4000)

    def _on_block_geometry_changed(self, block, kind: str) -> None:
        if self.store is None or self.view.page is None or self.current_index < 0:
            return
        snapshot = self._capture_pages([self.current_index])
        self.store.save_page(self.store.images[self.current_index], self.view.page)
        label = "缩放文本框" if kind == "resize" else "移动文本框"
        self.undo.push(label, snapshot)
        self.statusBar().showMessage(f"{block.id} 范围已更新。", 3000)

    def _delete_block(self, block) -> None:
        if self.store is None or self.view.page is None or self.current_index < 0:
            return
        if self.view.locked:
            self.statusBar().showMessage("已锁定框，不能删除。先取消“锁定框”。", 4000)
            return
        page = self.view.page
        index = next(
            (i for i, item in enumerate(page.blocks) if item.id == block.id),
            -1,
        )
        if index < 0:
            return
        snapshot = self._capture_pages([self.current_index])
        page.blocks.pop(index)
        self.store.save_page(self.store.images[self.current_index], page)
        self.view.remove_block(block)
        self.undo.push("删除文本框", snapshot)
        self._refresh_item(self.current_index)
        self._update_status()
        self.statusBar().showMessage("已删除文本框，按 Ctrl+Z 撤销。", 5000)

    # -- settings ---------------------------------------------------------
    def open_settings(self) -> None:
        key_present = False
        try:
            config.load_api_key()
            key_present = True
        except Exception:
            pass

        dialog = SettingsDialog(
            key_present,
            self.model,
            self.vision_model,
            self.vision_thinking,
            self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        key, save_key, model, vision_model, thinking = dialog.values()
        self.model = model
        self.vision_model = vision_model
        self._set_vision_thinking(thinking)
        if key:
            self.api_key = key
            if save_key:
                try:
                    import keyring

                    keyring.set_password(config.APP_NAME, "deepseek", key)
                except Exception as exc:
                    QMessageBox.warning(
                        self,
                        "保存失败",
                        f"API key 只在本次运行中有效。\n{exc}",
                    )
        self.statusBar().showMessage("设置已更新。", 3000)

    # -- processing -------------------------------------------------------
    def start_processing(
        self,
        mode: str,
        block_id: str | None = None,
        indices: list[int] | None = None,
        force: bool = False,
        pending_undo: tuple[str, dict[str, dict[str, Any] | None]] | None = None,
    ) -> None:
        if self.store is None:
            QMessageBox.information(self, "提示", "请先打开一个图片文件夹。")
            return
        if self.worker is not None and self.worker.isRunning():
            return
        if self.current_index < 0:
            return
        if mode == "reocr_block" and not block_id:
            return
        if mode == "vision_range" and not indices:
            return

        if self.api_key is None:
            try:
                self.api_key = config.load_api_key()
            except Exception as exc:
                QMessageBox.warning(self, "缺少 API key", str(exc))
                return

        index = (
            self.current_index
            if mode
            in {"page", "translate_page", "redo_page", "reocr_block", "vision_page"}
            else 0
        )
        self.worker = PipelineWorker(
            mode,
            self.store.folder,
            index=index,
            api_key=self.api_key,
            model=self.model,
            block_id=block_id,
            indices=indices,
            force=force,
            vision_model=self.vision_model,
            thinking_level=self.vision_thinking,
            parent=self,
        )
        self._pending_undo = pending_undo
        self.worker.event.connect(self._on_worker_event)
        self.worker.finished_ok.connect(self._on_worker_finished)
        self.worker.failed.connect(self._on_worker_failed)
        self._set_busy(True)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.worker.start()

    def _backup_page(self, index: int) -> Path | None:
        if self.store is None or index < 0 or index >= len(self.store.images):
            return None
        source = self.store.page_json_path(self.store.images[index])
        if not source.is_file():
            return None
        backup = source.with_suffix(source.suffix + ".bak")
        shutil.copy2(source, backup)
        return backup

    def vision_current_page(self) -> None:
        if self.store is None or self.current_index < 0:
            return
        if self.worker is not None and self.worker.isRunning():
            return
        if self.api_key is None:
            try:
                self.api_key = config.load_api_key()
            except Exception as exc:
                QMessageBox.warning(self, "缺少 API key", str(exc))
                return
        index = self.current_index
        snapshot = self._capture_pages([index])
        self.start_processing(
            "vision_page",
            indices=[index],
            force=True,
            pending_undo=("精翻本页", snapshot),
        )

    def vision_range(self) -> None:
        if self.store is None:
            QMessageBox.information(self, "提示", "请先打开一个图片文件夹。")
            return
        if self.worker is not None and self.worker.isRunning():
            return
        if self.api_key is None:
            try:
                self.api_key = config.load_api_key()
            except Exception as exc:
                QMessageBox.warning(self, "缺少 API key", str(exc))
                return
        total = len(self.store.images)
        dialog = VisionRangeDialog(
            total, self.current_index, self.vision_thinking, self
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        indices = dialog.selected_indices()
        if not indices:
            return
        self._set_vision_thinking(dialog.thinking_level())
        snapshot = self._capture_pages(indices)
        self.start_processing(
            "vision_range",
            indices=indices,
            force=dialog.force(),
            pending_undo=("精翻范围", snapshot),
        )

    def redo_current_page(self) -> None:
        if self.store is None or self.current_index < 0:
            return
        if self.worker is not None and self.worker.isRunning():
            return
        index = self.current_index
        source = self.store.page_json_path(self.store.images[index])
        backup = (
            source.with_suffix(source.suffix + ".bak")
            if source.is_file()
            else None
        )
        detail = (
            "将重新检测本页所有文本框，并重新 OCR、翻译。\n"
            "本页手工调整的框位置、删除的框和手工修改的文字都会丢失。"
        )
        if backup is not None:
            detail += f"\n\n旧结果会备份为：{backup.name}"
        detail += "\n\n确定继续吗？"
        reply = QMessageBox.warning(
            self,
            "重新识别本页",
            detail,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        if source.is_file():
            try:
                self._backup_page(index)
            except OSError as exc:
                QMessageBox.critical(
                    self,
                    "备份失败",
                    f"无法备份旧结果，已取消重新识别：\n{exc}",
                )
                return
        snapshot = self._capture_pages([index])
        self.start_processing(
            "redo_page",
            pending_undo=("重新识别本页", snapshot),
        )

    def reocr_active_block(self) -> None:
        if self.store is None or self.current_index < 0:
            return
        if self.worker is not None and self.worker.isRunning():
            return
        block = self.view.active_block()
        if block is None:
            QMessageBox.information(
                self,
                "重新识别本框",
                "请先在页面上单击要重新识别的文本框（选中后会显示手柄），"
                "再执行此操作。",
            )
            return
        source = self.store.page_json_path(self.store.images[self.current_index])
        if not source.is_file():
            QMessageBox.information(
                self,
                "重新识别本框",
                "本页还没有 OCR 结果，请先执行“处理本页”。",
            )
            return
        backup = source.with_suffix(source.suffix + ".bak")
        detail = (
            f"将重新识别文本框 {block.id}，并替换该框的 OCR 文字。\n"
            "如果文字发生变化，会重新翻译这个框。"
        )
        if block.manual:
            detail += "\n\n该框有手工修改，继续会覆盖它。"
        detail += f"\n\n旧结果会备份为：{backup.name}"
        detail += "\n\n确定继续吗？"
        reply = QMessageBox.question(
            self,
            "重新识别本框",
            detail,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            self._backup_page(self.current_index)
        except OSError as exc:
            QMessageBox.critical(
                self,
                "备份失败",
                f"无法备份旧结果，已取消重新识别：\n{exc}",
            )
            return
        snapshot = self._capture_pages([self.current_index])
        self.start_processing(
            "reocr_block",
            block_id=block.id,
            pending_undo=("重新识别本框", snapshot),
        )

    def stop_processing(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel()
            self.status_label.setText("正在停止，当前页处理完成后结束…")

    def _on_worker_event(self, event: str, data: dict) -> None:
        if event == "model":
            self.status_label.setText(str(data.get("message", "")))
        elif event == "page_start":
            total = int(data.get("total", 0))
            index = int(data.get("index", 0))
            position = int(data.get("position", index))
            self.progress.setRange(0, max(total, 1))
            self.progress.setValue(position)
            self.progress.setFormat(f"%v / %m 页")
            self.status_label.setText(f"正在处理：{data.get('image', '')}")
        elif event == "stage":
            stage = data.get("stage", "")
            if stage == "detect":
                self.status_label.setText(f"检测文本：{data.get('image', '')}")
            elif stage == "translate":
                self.status_label.setText(f"翻译：{data.get('image', '')}")
            elif stage == "reocr":
                self.status_label.setText(f"重新识别文本块：{data.get('image', '')}")
            elif stage == "vision":
                self.status_label.setText(f"视觉精翻：{data.get('image', '')}")
        elif event == "warning":
            self.statusBar().showMessage(
                f"{data.get('image', '')}：{data.get('message', '')}",
                8000,
            )
        elif event == "page_done":
            index = int(data.get("index", -1))
            if index >= 0:
                self._refresh_item(index)
                if index == self.current_index:
                    self.load_page(index)
            if data.get("skipped"):
                self.statusBar().showMessage(
                    f"{data.get('image', '')}：签名未变，已跳过。", 4000
                )
            elif "corrected" in data:
                self.statusBar().showMessage(
                    f"{data.get('image', '')}：修正 {data.get('corrected', 0)} 块，"
                    f"新增 {data.get('added', 0)} 块，"
                    f"合并重复框 {data.get('duplicates_removed', 0)} 个，"
                    f"跳过 {data.get('skipped_blocks', 0)} 块。",
                    5000,
                )
        elif event == "error":
            self.statusBar().showMessage(
                f"{data.get('image', '')}：{data.get('message', '')}",
                10000,
            )

    @staticmethod
    def _result_modified(result: Any) -> bool:
        if isinstance(result, dict):
            if "modified" in result:
                return bool(result.get("modified"))
            return bool(result.get("completed") or result.get("processed"))
        return bool(result)

    @staticmethod
    def _vision_summary_text(result: dict) -> str:
        completed = len(result.get("completed") or [])
        skipped_pages = len(result.get("skipped") or [])
        failed = len(result.get("failed") or [])
        corrected = int(result.get("corrected", 0))
        added = int(result.get("added", 0))
        skipped_blocks = int(result.get("skipped_blocks", 0))
        filtered = int(result.get("filtered_blocks", 0))
        uncertain = int(result.get("uncertain_blocks", 0))
        duplicates = int(result.get("duplicates_removed", 0))
        fallback = int(result.get("fallback", 0))
        low = int(result.get("low_confidence", 0))
        input_tokens = int(result.get("input_tokens", 0))
        output_tokens = int(result.get("output_tokens", 0))
        if completed == 0 and skipped_pages > 0 and failed == 0:
            return f"精翻：{skipped_pages} 页签名未变，已跳过。"
        parts = [
            f"精翻完成：修正 {corrected} 块，新增 {added} 块，跳过 {skipped_blocks} 块"
        ]
        if filtered:
            parts.append(f"其中过滤 {filtered} 个小文本块")
        if uncertain:
            parts.append(f"低置信未改 {uncertain} 块")
        if duplicates:
            parts.append(f"合并重复框 {duplicates} 个")
        if skipped_pages:
            parts.append(f"跳过 {skipped_pages} 页（未变化）")
        if fallback:
            parts.append(f"{fallback} 页回退 off")
        if failed:
            parts.append(f"失败 {failed} 页")
        if low:
            parts.append(f"低置信度 {low} 块")
        if input_tokens or output_tokens:
            parts.append(f"token {input_tokens}→{output_tokens}")
        parts.append("Ctrl+Z 撤销")
        return "；".join(parts)

    def _on_worker_finished(self, result) -> None:
        pending = self._pending_undo
        self._pending_undo = None
        self._finish_worker()
        if pending is not None and self._result_modified(result):
            self.undo.push(pending[0], pending[1])
        for index in range(self.page_list.count()):
            self._refresh_item(index)
        if self.current_index >= 0:
            self.load_page(self.current_index)
        if isinstance(result, dict) and "completed" in result:
            message = self._vision_summary_text(result)
            self.status_label.setText(message)
            self.statusBar().showMessage(message, 15000)
            failed = result.get("failed") or []
            if failed:
                detail = "\n".join(
                    f"{item.get('image', '')}：{item.get('message', '')}"
                    for item in failed[:8]
                )
                QMessageBox.warning(
                    self,
                    "精翻部分失败",
                    f"{len(failed)} 页失败，其余页面已处理。\n\n{detail}",
                )
        else:
            self.status_label.setText("处理完成。")
        self._update_action_state()

    def _on_worker_failed(self, message: str) -> None:
        self._pending_undo = None
        self._finish_worker()
        QMessageBox.critical(self, "处理失败", message)

    def _finish_worker(self) -> None:
        if self.worker is not None:
            self.worker.wait(2000)
            self.worker.deleteLater()
            self.worker = None
        self._set_busy(False)
        self._update_action_state()
        self.progress.hide()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.progress.setVisible(busy)
        if not busy:
            self.progress.setRange(0, 0)
        self._update_action_state()

    def _update_action_state(self) -> None:
        busy = getattr(self, "_busy", False)
        has_store = self.store is not None
        enabled = has_store and not busy
        self.open_action.setEnabled(not busy)
        self.process_all_action.setEnabled(enabled)
        self.process_page_action.setEnabled(enabled)
        self.vision_page_action.setEnabled(enabled)
        self.vision_range_action.setEnabled(enabled)
        self.translate_all_action.setEnabled(enabled)
        self.redo_page_action.setEnabled(enabled)
        self.reocr_block_action.setEnabled(enabled)
        self.stop_action.setEnabled(busy)
        self.prev_action.setEnabled(has_store)
        self.next_action.setEnabled(has_store)
        self.outlines_action.setEnabled(has_store)
        self.lock_boxes_action.setEnabled(has_store)
        self.undo_action.setEnabled((not busy) and has_store and self.undo.can_undo)

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            "关于 Mangatl",
            "Mangatl\n\n"
            "本地漫画翻译与阅读器。\n"
            "检测：comic-text-detector\n"
            "OCR：manga-ocr\n"
            "翻译：DeepSeek\n"
            "视觉精翻：deepseek-flash\n\n"
            "悬停文本框查看译文，点击译文可编辑；"
            "拖动文本框移动，拖右下角手柄缩放；"
            "点击页面空白显示或隐藏框线。",
        )

    def closeEvent(self, event) -> None:
        if self.worker is not None and self.worker.isRunning():
            reply = QMessageBox.question(
                self,
                "任务正在运行",
                "当前任务还在运行，停止并退出吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.worker.cancel()
            if not self.worker.wait(5000):
                QMessageBox.warning(
                    self,
                    "仍在处理",
                    "当前页面尚未处理完，请稍后再关闭。",
                )
                event.ignore()
                return
            self.worker.deleteLater()
            self.worker = None
        event.accept()
