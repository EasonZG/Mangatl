from __future__ import annotations

import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import numpy as np

from . import config
from .imageio import imread_bgr
from .store import ProjectStore
from .types import PageData, TextBlock, TextLine

EventCallback = Callable[..., None]


class Pipeline:
    def __init__(
        self,
        device: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        on_event: EventCallback | None = None,
    ) -> None:
        self.device = device or config.best_device()
        self.api_key = api_key
        self.model = model
        self.on_event = on_event
        self._detector = None
        self._ocr = None
        self._translator = None
        self._vision = None
        self._vision_key: tuple[str, str] | None = None

    def _emit(self, event: str, **data: Any) -> None:
        if self.on_event is not None:
            try:
                self.on_event(event, **data)
            except Exception:
                pass

    def _ensure_detector(self):
        if self._detector is None:
            self._emit("model", message=f"加载文本检测模型（{self.device}）")
            from .detector import ComicTextDetector

            self._detector = ComicTextDetector(device=self.device)
        return self._detector

    def _ensure_ocr(self):
        if self._ocr is None:
            self._emit("model", message=f"加载 manga-ocr 模型（{self.device}）")
            from .ocr import MangaOcrEngine

            self._ocr = MangaOcrEngine(device=self.device)
        return self._ocr

    def _ensure_translator(self):
        if self._translator is None:
            self._emit("model", message="初始化 DeepSeek 翻译")
            from .translator import DeepSeekTranslator

            self._translator = DeepSeekTranslator(api_key=self.api_key, model=self.model)
        return self._translator

    def _ensure_vision(self, model: str, thinking_level: str):
        key = (model, thinking_level)
        if self._vision is None or self._vision_key != key:
            self._emit("model", message=f"初始化视觉精翻（{model}）")
            from .vision import DeepSeekVisionClient

            self._vision = DeepSeekVisionClient(
                api_key=self.api_key,
                model=model,
                thinking_level=thinking_level,
            )
            self._vision_key = key
        return self._vision

    def process_image(self, image_path: str | Path, page_index: int = 0) -> PageData:
        image_path = Path(image_path)
        image = imread_bgr(image_path)
        height, width = image.shape[:2]

        detector = self._ensure_detector()
        self._emit("stage", stage="detect", image=image_path.name)
        raw_blocks, mask_refined = detector.detect(image)

        ocr = self._ensure_ocr()
        blocks: list[TextBlock] = []
        total = max(len(raw_blocks), 1)
        for index, raw_block in enumerate(raw_blocks):
            self._emit(
                "progress",
                stage="ocr",
                image=image_path.name,
                current=index + 1,
                total=total,
            )
            line_texts = ocr.ocr_block_lines(image, mask_refined, raw_block)
            lines: list[TextLine] = []
            for line_index, quad_raw in enumerate(raw_block.lines):
                quad = np.asarray(quad_raw, dtype=np.float64).reshape(-1, 2)
                if quad.size == 0:
                    continue
                x1, y1 = quad.min(axis=0)
                x2, y2 = quad.max(axis=0)
                lines.append(
                    TextLine(
                        bbox=[int(x1), int(y1), int(x2), int(y2)],
                        quad=[[int(x), int(y)] for x, y in quad],
                        text=(
                            line_texts[line_index].strip()
                            if line_index < len(line_texts)
                            else ""
                        ),
                    )
                )

            text = "\n".join(line.text for line in lines if line.text.strip()).strip()
            bbox = [int(value) for value in raw_block.xyxy]
            blocks.append(
                TextBlock(
                    id=f"b{index:02d}",
                    bbox=bbox,
                    lines=lines,
                    text=text,
                    vertical=bool(raw_block.vertical),
                    language=str(raw_block.language),
                    font_size=int(raw_block.font_size or 0),
                    order=index,
                )
            )

        try:
            stat = os.stat(image_path)
        except OSError:
            stat = None
        page = PageData(
            image=image_path.name,
            width=width,
            height=height,
            blocks=blocks,
            image_size=stat.st_size if stat else 0,
            image_mtime=stat.st_mtime if stat else 0.0,
            engine={
                "detector": "comic-text-detector",
                "ocr": "manga-ocr-base",
                "device": self.device,
            },
        )
        self._emit("stage", stage="ocr_done", image=image_path.name, blocks=len(blocks))
        return page

    @staticmethod
    def _raw_groups_for_box(raw_blocks: list[Any], bbox: list[int]) -> dict[int, list[int]]:
        x1, y1, x2, y2 = [int(value) for value in bbox]
        box_area = max(1, (x2 - x1) * (y2 - y1))
        best_index = -1
        best_area = 0
        for index, raw in enumerate(raw_blocks):
            rx1, ry1, rx2, ry2 = [int(value) for value in raw.xyxy]
            left = max(x1, rx1)
            top = max(y1, ry1)
            right = min(x2, rx2)
            bottom = min(y2, ry2)
            if right <= left or bottom <= top:
                continue
            area = (right - left) * (bottom - top)
            raw_area = max(1, (rx2 - rx1) * (ry2 - ry1))
            if area < 0.2 * min(box_area, raw_area):
                continue
            if area > best_area:
                best_area = area
                best_index = index
        if best_index < 0:
            return {}
        return {best_index: list(range(len(raw_blocks[best_index].lines)))}

    @staticmethod
    def _synthetic_block(block: TextBlock):
        from utils.textblock import TextBlock as RawTextBlock  # type: ignore

        x1, y1, x2, y2 = [float(value) for value in block.bbox]
        return RawTextBlock(
            xyxy=[int(x1), int(y1), int(x2), int(y2)],
            lines=[[[x1, y1], [x2, y1], [x2, y2], [x1, y2]]],
            language=block.language or "ja",
            vertical=bool(block.vertical),
            font_size=float(block.font_size or 32),
        )

    def reocr_block(
        self,
        folder: str | Path,
        page_index: int,
        block_id: str,
        translate: bool = True,
    ) -> list[Path]:
        """Re-run OCR for one block, using its current (possibly adjusted) bbox."""
        store = ProjectStore(folder)
        images = store.images
        if page_index < 0 or page_index >= len(images):
            raise RuntimeError("页码超出范围。")
        image_path = images[page_index]
        page = store.load_page(image_path)
        if page is None:
            raise RuntimeError("这一页还没有 OCR 结果，请先执行“处理本页”。")
        block = next((item for item in page.blocks if item.id == block_id), None)
        if block is None:
            raise RuntimeError(f"找不到文本框 {block_id}。")

        image = imread_bgr(image_path)
        x1, y1, x2, y2 = [int(value) for value in block.bbox]
        self._emit("stage", stage="reocr", image=image_path.name)
        detector = self._ensure_detector()
        raw_blocks, mask_refined = detector.detect(image)

        groups: dict[int, list[int]] = {}
        for raw_index, raw in enumerate(raw_blocks):
            for line_index, quad_raw in enumerate(raw.lines):
                points = np.asarray(quad_raw, dtype=np.float64).reshape(-1, 2)
                if points.size == 0:
                    continue
                cx, cy = points.mean(axis=0)
                if x1 <= cx <= x2 and y1 <= cy <= y2:
                    groups.setdefault(raw_index, []).append(line_index)
        if not groups:
            groups = self._raw_groups_for_box(raw_blocks, block.bbox)

        ocr = self._ensure_ocr()
        entries: list[dict[str, Any]] = []
        chosen_raw = None
        chosen_count = 0
        for raw_index, line_indices in groups.items():
            raw = raw_blocks[raw_index]
            texts = ocr.ocr_block_lines(image, mask_refined, raw)
            if len(line_indices) > chosen_count:
                chosen_count = len(line_indices)
                chosen_raw = raw
            for line_index in line_indices:
                if line_index >= len(texts):
                    continue
                text = texts[line_index].strip()
                if not text:
                    continue
                points = np.asarray(
                    raw.lines[line_index], dtype=np.float64
                ).reshape(-1, 2)
                if points.size == 0:
                    continue
                cx, cy = points.mean(axis=0)
                entries.append(
                    {
                        "raw_index": raw_index,
                        "line_index": line_index,
                        "points": points,
                        "text": text,
                        "cx": float(cx),
                        "cy": float(cy),
                    }
                )

        if not entries:
            synthetic = self._synthetic_block(block)
            texts = ocr.ocr_block_lines(image, mask_refined, synthetic)
            text = texts[0].strip() if texts else ""
            if text:
                points = np.array(
                    [[x1, y1], [x2, y1], [x2, y2], [x1, y2]],
                    dtype=np.float64,
                )
                entries.append(
                    {
                        "raw_index": -1,
                        "line_index": 0,
                        "points": points,
                        "text": text,
                        "cx": (x1 + x2) / 2.0,
                        "cy": (y1 + y2) / 2.0,
                    }
                )

        if not entries:
            raise RuntimeError(
                "这个框里没有识别到文字，已保留原结果。"
                "可以调整框后重试，或双击文本框手动填写。"
            )

        vertical = bool(chosen_raw.vertical) if chosen_raw is not None else bool(block.vertical)
        if len(groups) == 1:
            entries.sort(key=lambda item: item["line_index"])
        elif vertical:
            entries.sort(key=lambda item: (-item["cx"], item["cy"]))
        else:
            entries.sort(key=lambda item: (item["cy"], item["cx"]))

        new_lines: list[TextLine] = []
        for entry in entries:
            points = entry["points"]
            lx1, ly1 = points.min(axis=0)
            lx2, ly2 = points.max(axis=0)
            new_lines.append(
                TextLine(
                    bbox=[int(lx1), int(ly1), int(lx2), int(ly2)],
                    quad=[[int(px), int(py)] for px, py in points],
                    text=entry["text"],
                )
            )
        new_text = "\n".join(
            line.text for line in new_lines if line.text.strip()
        ).strip()
        if not new_text:
            raise RuntimeError(
                "这个框里没有识别到文字，已保留原结果。"
                "可以调整框后重试，或双击文本框手动填写。"
            )

        old_text = block.text
        old_translation = block.translation
        old_manual = block.manual
        block.text = new_text
        block.lines = new_lines
        block.vertical = vertical
        if chosen_raw is not None:
            block.language = str(getattr(chosen_raw, "language", "unknown") or "unknown")
            block.font_size = max(0, int(getattr(chosen_raw, "font_size", 0) or 0))

        if new_text == old_text.strip():
            block.translation = old_translation
            block.manual = old_manual and bool(old_translation.strip())
        else:
            block.translation = ""
            block.manual = False
        store.save_page(image_path, page)

        if translate and block.text.strip() and not block.translation.strip():
            try:
                translator = self._ensure_translator()
                meta = store.load_meta()
                glossary = meta.get("glossary") or []
                previous_page = (
                    store.load_page(images[page_index - 1])
                    if page_index > 0
                    else None
                )
                temporary = PageData(
                    image=page.image,
                    width=page.width,
                    height=page.height,
                    blocks=[block],
                )
                applied = translator.translate_page(
                    temporary,
                    previous_page=previous_page,
                    glossary=glossary,
                    page_no=page_index + 1,
                )
                if applied:
                    store.save_page(image_path, page)
            except Exception as exc:
                self._emit(
                    "error",
                    index=page_index,
                    image=image_path.name,
                    message=f"OCR 已更新，但翻译失败：{exc}",
                )
        return [image_path]

    @staticmethod
    def _backup_page_json(store: ProjectStore, image_path: Path) -> None:
        source = store.page_json_path(image_path)
        if not source.is_file():
            return
        backup = source.with_suffix(source.suffix + ".bak")
        shutil.copy2(source, backup)

    @staticmethod
    def _log_vision_error(
        store: ProjectStore,
        image_path: Path,
        exc: Exception,
        thinking_level: str,
    ) -> None:
        try:
            store.sidecar.mkdir(parents=True, exist_ok=True)
            path = store.sidecar / "vision_errors.log"
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(
                    f"{datetime.now(timezone.utc).isoformat(timespec='seconds')}"
                    f"\t{image_path.name}\tthinking={thinking_level}"
                    f"\t{type(exc).__name__}: {exc}\n"
                )
        except OSError:
            pass

    def _translate_changed_blocks(
        self,
        store: ProjectStore,
        images: list[Path],
        page_index: int,
        page: PageData,
        block_ids: set[str],
        glossary: list[dict[str, str]],
    ) -> int:
        blocks = [
            block
            for block in page.blocks
            if block.id in block_ids
            and block.text.strip()
            and not block.translation.strip()
            and not block.manual
        ]
        if not blocks:
            return 0

        context: list[dict[str, str]] = []
        if page_index > 0:
            previous = store.load_page(images[page_index - 1])
            if previous is not None:
                pairs = [
                    {"jp": block.text.strip(), "zh": block.translation.strip()}
                    for block in previous.blocks
                    if block.text.strip() and block.translation.strip()
                ]
                context = pairs[-24:]

        translator = self._ensure_translator()
        mapping = translator.translate_blocks(
            blocks,
            page_no=page_index + 1,
            context=context,
            glossary=glossary,
        )
        applied = 0
        for block in blocks:
            value = mapping.get(block.id, "").strip()
            if value:
                block.translation = value
                applied += 1
        if applied:
            page.translation_model = translator.model
            page.prompt_version = config.PROMPT_VERSION
            page.translated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return applied

    def vision_folder(
        self,
        folder: str | Path,
        indices: list[int],
        vision_model: str | None = None,
        thinking_level: str | None = None,
        translate: bool = True,
        force: bool = False,
        should_cancel: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """对指定页面执行视觉精翻，逐页自动应用并返回汇总。"""

        from .vision import (
            compute_vision_signature,
            dedupe_existing_blocks,
            merge_vision_result,
            vision_metadata,
        )

        store = ProjectStore(folder)
        images = store.images
        if not images:
            raise RuntimeError(f"文件夹中没有图片：{folder}")
        vision_model = vision_model or config.DEEPSEEK_VISION_MODEL
        thinking_level = thinking_level or config.VISION_THINKING_LEVEL
        unique = sorted(
            {int(index) for index in indices if 0 <= int(index) < len(images)}
        )
        if not unique:
            raise RuntimeError("没有选中有效的页面。")

        meta = store.load_meta()
        glossary = meta.get("glossary") or []
        summary: dict[str, Any] = {
            "processed": [],
            "completed": [],
            "modified": [],
            "skipped": [],
            "failed": [],
            "corrected": 0,
            "unchanged": 0,
            "added": 0,
            "skipped_blocks": 0,
            "filtered_blocks": 0,
            "uncertain_blocks": 0,
            "duplicates_removed": 0,
            "low_confidence": 0,
            "translated": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "fallback": 0,
            "elapsed": 0.0,
        }
        started_all = time.monotonic()

        for position, index in enumerate(unique, start=1):
            if should_cancel is not None and should_cancel():
                break
            image_path = images[index]
            self._emit(
                "page_start",
                index=index,
                position=position,
                total=len(unique),
                image=image_path.name,
            )
            try:
                page = store.load_page(image_path)
                created = False
                if page is None:
                    self._emit("stage", stage="detect", image=image_path.name)
                    page = self.process_image(image_path, page_index=index)
                    store.save_page(image_path, page)
                    summary["modified"].append(index)
                    created = True

                signature_before = compute_vision_signature(
                    image_path,
                    page,
                    model=vision_model,
                    prompt_version=config.VISION_PROMPT_VERSION,
                    thinking_level=thinking_level,
                )
                stored = page.vision or {}
                if (
                    not force
                    and not created
                    and stored.get("signature") == signature_before
                ):
                    summary["skipped"].append(index)
                    self._emit(
                        "page_done",
                        index=index,
                        position=position,
                        total=len(unique),
                        image=image_path.name,
                        skipped=True,
                        corrected=0,
                        added=0,
                        skipped_blocks=0,
                    )
                    continue

                self._backup_page_json(store, image_path)
                self._emit("stage", stage="vision", image=image_path.name)
                client = self._ensure_vision(vision_model, thinking_level)
                page_started = time.monotonic()
                result, usage = client.correct_page(page, image_path)
                elapsed = time.monotonic() - page_started
                fallback_used = bool(
                    getattr(client, "last_used_fallback", False)
                )
                if fallback_used:
                    summary["fallback"] += 1
                    self._emit(
                        "warning",
                        index=index,
                        image=image_path.name,
                        message=(
                            f"{thinking_level} 思考深度返回异常，已回退 off 完成本页。"
                        ),
                    )

                merge = merge_vision_result(
                    page,
                    result,
                    model=vision_model,
                    prompt_version=config.VISION_PROMPT_VERSION,
                    thinking_level=thinking_level,
                )
                dedupe = dedupe_existing_blocks(page)
                changed_ids = (
                    set(merge["changed_ids"])
                    | set(merge["added_ids"])
                    | set(dedupe["needs_translation_ids"])
                )
                translated = 0
                if translate and changed_ids:
                    try:
                        translated = self._translate_changed_blocks(
                            store,
                            images,
                            index,
                            page,
                            changed_ids,
                            glossary,
                        )
                    except Exception as exc:
                        self._emit(
                            "error",
                            index=index,
                            image=image_path.name,
                            message=f"精翻文字已更新，但翻译失败：{exc}",
                        )

                signature_after = compute_vision_signature(
                    image_path,
                    page,
                    model=vision_model,
                    prompt_version=config.VISION_PROMPT_VERSION,
                    thinking_level=thinking_level,
                )
                page.vision = vision_metadata(
                    model=vision_model,
                    thinking_level=thinking_level,
                    prompt_version=config.VISION_PROMPT_VERSION,
                    signature=signature_after,
                    input_tokens=usage.get("input_tokens", 0),
                    output_tokens=usage.get("output_tokens", 0),
                    fallback=fallback_used,
                )
                store.save_page(image_path, page)
                summary["modified"].append(index)
                summary["processed"].append(index)
                summary["completed"].append(index)
                summary["corrected"] += int(merge["corrected"])
                summary["unchanged"] += int(merge["unchanged"])
                summary["added"] += int(merge["added"])
                summary["skipped_blocks"] += int(merge["skipped"])
                summary["filtered_blocks"] += int(merge["filtered"])
                summary["uncertain_blocks"] += int(merge["uncertain"])
                summary["duplicates_removed"] += int(dedupe["removed"])
                summary["low_confidence"] += int(merge["low_confidence"])
                summary["translated"] += translated
                summary["input_tokens"] += int(usage.get("input_tokens", 0))
                summary["output_tokens"] += int(usage.get("output_tokens", 0))
                self._emit(
                    "page_done",
                    index=index,
                    position=position,
                    total=len(unique),
                    image=image_path.name,
                    corrected=int(merge["corrected"]),
                    unchanged=int(merge["unchanged"]),
                    added=int(merge["added"]),
                    skipped_blocks=int(merge["skipped"]),
                    filtered_blocks=int(merge["filtered"]),
                    uncertain_blocks=int(merge["uncertain"]),
                    duplicates_removed=int(dedupe["removed"]),
                    low_confidence=int(merge["low_confidence"]),
                    translated=translated,
                    fallback=fallback_used,
                    elapsed=round(elapsed, 2),
                )
            except Exception as exc:
                self._log_vision_error(
                    store, image_path, exc, thinking_level
                )
                summary["failed"].append(
                    {
                        "index": index,
                        "image": image_path.name,
                        "message": str(exc),
                    }
                )
                self._emit(
                    "error",
                    index=index,
                    image=image_path.name,
                    message=str(exc),
                )

        summary["elapsed"] = round(time.monotonic() - started_all, 2)
        return summary

    def translate_folder(
        self,
        folder: str | Path,
        start: int = 0,
        limit: int | None = None,
        redo: bool = False,
        should_cancel: Callable[[], bool] | None = None,
    ) -> list[Path]:
        store = ProjectStore(folder)
        images = store.images
        if not images:
            raise RuntimeError(f"文件夹中没有图片：{folder}")
        begin = max(0, start)
        end = len(images) if limit is None else min(len(images), begin + max(0, limit))
        meta = store.load_meta()
        glossary = meta.get("glossary") or []
        translated: list[Path] = []

        for index in range(begin, end):
            if should_cancel is not None and should_cancel():
                break
            image_path = images[index]
            page = store.load_page(image_path)
            if page is None:
                self._emit(
                    "error",
                    index=index,
                    image=image_path.name,
                    message="缺少 OCR 结果，请先执行识别。",
                )
                continue
            from .translator import page_needs_translation

            if not redo and not page_needs_translation(page, model=self.model):
                continue
            try:
                translator = self._ensure_translator()
                previous_page = store.load_page(images[index - 1]) if index > 0 else None
                self._emit(
                    "stage",
                    stage="translate",
                    image=image_path.name,
                )
                count = translator.translate_page(
                    page,
                    previous_page=previous_page,
                    glossary=glossary,
                    page_no=index + 1,
                )
                store.save_page(image_path, page)
                translated.append(image_path)
                self._emit(
                    "page_done",
                    index=index,
                    total=len(images),
                    image=image_path.name,
                    translated=count,
                )
            except Exception as exc:
                self._emit(
                    "error",
                    index=index,
                    image=image_path.name,
                    message=str(exc),
                )
        return translated

    def process_folder(
        self,
        folder: str | Path,
        translate: bool = True,
        start: int = 0,
        limit: int | None = None,
        redo: bool = False,
        should_cancel: Callable[[], bool] | None = None,
    ) -> list[Path]:
        store = ProjectStore(folder)
        images = store.images
        if not images:
            raise RuntimeError(f"文件夹中没有图片：{folder}")

        begin = max(0, start)
        end = len(images) if limit is None else min(len(images), begin + max(0, limit))
        processed: list[Path] = []
        meta = store.load_meta()
        glossary = meta.get("glossary") or []

        for index in range(begin, end):
            if should_cancel is not None and should_cancel():
                break
            image_path = images[index]
            self._emit(
                "page_start",
                index=index,
                position=index + 1,
                total=len(images),
                image=image_path.name,
            )
            try:
                page = None if redo else store.load_page(image_path)
                if page is None:
                    page = self.process_image(image_path, page_index=index)
                    store.save_page(image_path, page)

                if translate:
                    from .translator import page_needs_translation

                    if redo or page_needs_translation(page, model=self.model):
                        translator = self._ensure_translator()
                        previous_page = (
                            store.load_page(images[index - 1])
                            if index > 0
                            else None
                        )
                        self._emit(
                            "stage",
                            stage="translate",
                            image=image_path.name,
                        )
                        translator.translate_page(
                            page,
                            previous_page=previous_page,
                            glossary=glossary,
                            page_no=index + 1,
                        )
                        store.save_page(image_path, page)

                processed.append(image_path)
                self._emit(
                    "page_done",
                    index=index,
                    total=len(images),
                    image=image_path.name,
                    blocks=len(page.blocks),
                )
            except Exception as exc:
                self._emit(
                    "error",
                    index=index,
                    image=image_path.name,
                    message=str(exc),
                )
        return processed
