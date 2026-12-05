from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QThread, Signal


class PipelineWorker(QThread):
    event = Signal(str, object)
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        mode: str,
        folder: str | Path,
        index: int = 0,
        api_key: str | None = None,
        model: str | None = None,
        device: str | None = None,
        block_id: str | None = None,
        indices: list[int] | None = None,
        force: bool = False,
        vision_model: str | None = None,
        thinking_level: str | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.mode = mode
        self.folder = Path(folder)
        self.index = index
        self.api_key = api_key
        self.model = model
        self.device = device
        self.block_id = block_id
        self.indices = list(indices) if indices is not None else None
        self.force = force
        self.vision_model = vision_model
        self.thinking_level = thinking_level
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            from core.pipeline import Pipeline

            pipeline = Pipeline(
                device=self.device,
                api_key=self.api_key,
                model=self.model,
                on_event=lambda event, **data: self.event.emit(event, data),
            )
            cancel = self._cancel.is_set
            if self.mode == "all":
                result = pipeline.process_folder(
                    self.folder,
                    translate=True,
                    should_cancel=cancel,
                )
            elif self.mode == "page":
                result = pipeline.process_folder(
                    self.folder,
                    translate=True,
                    start=self.index,
                    limit=1,
                    should_cancel=cancel,
                )
            elif self.mode == "redo_page":
                result = pipeline.process_folder(
                    self.folder,
                    translate=True,
                    start=self.index,
                    limit=1,
                    redo=True,
                    should_cancel=cancel,
                )
            elif self.mode == "reocr_block":
                if not self.block_id:
                    raise ValueError("重新识别本框缺少 block_id。")
                result = pipeline.reocr_block(
                    self.folder,
                    self.index,
                    self.block_id,
                )
            elif self.mode == "translate_all":
                result = pipeline.translate_folder(
                    self.folder,
                    should_cancel=cancel,
                )
            elif self.mode == "translate_page":
                result = pipeline.translate_folder(
                    self.folder,
                    start=self.index,
                    limit=1,
                    should_cancel=cancel,
                )
            elif self.mode in {"vision_page", "vision_range"}:
                indices = self.indices or [self.index]
                result = pipeline.vision_folder(
                    self.folder,
                    indices,
                    vision_model=self.vision_model,
                    thinking_level=self.thinking_level,
                    translate=True,
                    force=self.force,
                    should_cancel=cancel,
                )
            else:
                raise ValueError(f"未知任务类型：{self.mode}")
            self.finished_ok.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))
