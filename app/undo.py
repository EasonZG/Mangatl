from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, Signal

PageSnapshot = dict[str, dict[str, Any] | None]


class UndoManager(QObject):
    """会话内的操作级撤销栈。

    每个操作保存受影响页面的原始 JSON 快照；值为 None 表示操作前该页
    没有 JSON，撤销时应删除生成的文件。
    """

    changed = Signal()

    def __init__(self, max_operations: int = 20, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.max_operations = max(1, int(max_operations))
        self._stack: list[tuple[str, PageSnapshot]] = []

    @property
    def can_undo(self) -> bool:
        return bool(self._stack)

    @property
    def top_label(self) -> str:
        return self._stack[-1][0] if self._stack else ""

    def clear(self) -> None:
        if not self._stack:
            return
        self._stack.clear()
        self.changed.emit()

    def push(self, label: str, snapshots: PageSnapshot) -> None:
        if not snapshots:
            return
        self._stack.append((label, snapshots))
        if len(self._stack) > self.max_operations:
            del self._stack[: len(self._stack) - self.max_operations]
        self.changed.emit()

    def undo(self) -> tuple[str, PageSnapshot] | None:
        if not self._stack:
            return None
        label, snapshots = self._stack.pop()
        self.changed.emit()
        return label, snapshots
