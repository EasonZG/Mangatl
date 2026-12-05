from __future__ import annotations

import base64
import difflib
import hashlib
import io
import json
import math
import os
import re
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageDraw, ImageFont

from . import config
from .types import PageData, TextBlock, TextLine

SYSTEM_PROMPT = """你是日本漫画 OCR 校对器。用户会发送一页日本漫画，图上已有彩色细框和编号，编号对应给出的文本框。

首要任务是校正已有编号框内的文字。给出的 OCR 文本只是参考，可能错得很厉害：
- 以图像为准，逐框写出框内日文原文；能清楚读出就按图像改写。
- 看不清、被遮挡、不是文字或无法判断时，text 返回空字符串，不要猜测或编造。
- 保持假名、汉字、符号原样，不要翻译成中文。
- 不要合并、拆分或遗漏已有编号；不要编造不存在的编号。
- confidence 填 0 到 1，表示你对这条转写的把握。

如果图上存在未被编号框覆盖的文字：
- 只补充清晰可读的对话气泡、旁白或较大标牌；不要报告拟声词、手写效果字、装饰字、环境文字和抽象图形化文字。
- 必须给出大致 bbox 和 confidence，kind 只能是 dialogue 或 sign；无法确定位置时不要输出。
- 没有需要补充的内容时，new 返回空数组 []。
- 不要输出解释、Markdown 或任何 JSON 之外的内容。

输出 JSON：
{
  "blocks": [
    {"id": "b00", "text": "...", "confidence": 0.9, "kind": "dialogue|sfx|sign|unknown", "vertical": true}
  ],
  "new": [
    {"text": "...", "bbox": [x1, y1, x2, y2], "confidence": 0.8, "kind": "dialogue|sign", "vertical": true}
  ]
}

bbox 使用相对发送图片的 0 到 1000 归一化坐标；x1<x2，y1<y2；confidence 为 0 到 1。"""

_KIND_ALIASES = {
    "dialogue": "dialogue",
    "speech": "dialogue",
    "bubble": "dialogue",
    "sfx": "sfx",
    "sign": "sign",
}


def _normalize_kind(value: Any) -> str:
    return _KIND_ALIASES.get(str(value or "").strip().lower(), "")

_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_CHINESE_ONLY_PUNCT = set("，；：")
# 常见简体字（日文一般不用这些字形）用于识别“模型直接输出了中文译文”。
_SIMPLIFIED_MARKERS = set(
    "这说们见对时过还没吗呢她您爱开关东车马鸟鱼书写读听语话谁买卖钱边变应"
    "发头长门问间闻从众增欢谢请让认识觉吧啦哦呀哟嗯"
)


@lru_cache(maxsize=4096)
def _is_cp932_char(ch: str) -> bool:
    try:
        ch.encode("cp932")
        return True
    except UnicodeEncodeError:
        return False


def _cjk_char(ch: str) -> bool:
    code = ord(ch)
    return 0x3400 <= code <= 0x4DBF or 0x4E00 <= code <= 0x9FFF


class VisionError(RuntimeError):
    pass


@lru_cache(maxsize=8)
def _load_font(size: int) -> ImageFont.ImageFont:
    candidates = [
        Path("C:/Windows/Fonts/arialbd.ttf"),
        Path("C:/Windows/Fonts/msyhbd.ttc"),
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
    ]
    for path in candidates:
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default()


def render_annotated_page(
    image_path: str | Path,
    page: PageData,
    long_side: int | None = None,
) -> tuple[bytes, int, int]:
    """在原图上画细框和 b00 编号，返回 JPEG 字节和发送图尺寸。"""

    with Image.open(image_path) as source:
        image = source.convert("RGB")
    original_w, original_h = image.size
    limit = int(long_side or config.VISION_IMAGE_LONG_SIDE)
    scale = min(1.0, limit / max(original_w, original_h, 1))
    if scale < 1.0:
        image = image.resize(
            (max(1, round(original_w * scale)), max(1, round(original_h * scale))),
            Image.Resampling.LANCZOS,
        )
    width, height = image.size
    sx = width / max(page.width or original_w, 1)
    sy = height / max(page.height or original_h, 1)

    draw = ImageDraw.Draw(image, "RGB")
    font_size = max(15, round(min(width, height) * 0.02))
    font = _load_font(font_size)
    line_width = max(2, round(min(width, height) / 480))

    for block in page.blocks:
        x1, y1, x2, y2 = block.bbox
        px1 = max(0, min(width - 1, round(x1 * sx)))
        py1 = max(0, min(height - 1, round(y1 * sy)))
        px2 = max(0, min(width - 1, round(x2 * sx)))
        py2 = max(0, min(height - 1, round(y2 * sy)))
        if px2 <= px1 or py2 <= py1:
            continue
        draw.rectangle([px1, py1, px2, py2], outline=(235, 40, 40), width=line_width)

        label = block.id
        bbox = draw.textbbox((0, 0), label, font=font)
        text_w = bbox[2] - bbox[0]
        text_h = bbox[3] - bbox[1]
        pad = max(2, font_size // 6)
        label_w = text_w + 2 * pad
        label_h = text_h + 2 * pad
        lx = min(max(0, px1), max(0, width - label_w))
        ly = py1 - label_h - 2
        if ly < 0:
            ly = py2 + 2
        if ly + label_h > height:
            ly = max(0, py1 + 2)
        draw.rectangle([lx, ly, lx + label_w, ly + label_h], fill=(235, 40, 40))
        draw.text((lx + pad, ly + pad - bbox[1]), label, font=font, fill=(255, 255, 255))

    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=config.VISION_JPEG_QUALITY)
    return buffer.getvalue(), width, height


def build_messages(page: PageData, image_bytes: bytes) -> list[dict[str, Any]]:
    items = [
        {
            "id": block.id,
            "bbox": [int(v) for v in block.bbox],
            "text": block.text,
            "vertical": bool(block.vertical),
            "kind": block.kind,
        }
        for block in page.blocks
    ]
    payload = {
        "page": {"width": page.width, "height": page.height},
        "blocks": items,
    }
    data_url = "data:image/jpeg;base64," + base64.b64encode(image_bytes).decode("ascii")
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": (
                        "已有文本框如下（bbox 是原图像素坐标）：\n"
                        + json.dumps(payload, ensure_ascii=False)
                    ),
                },
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        },
    ]


def _strip_code_fence(text: str) -> str:
    value = text.strip()
    if value.startswith("```"):
        value = value.strip("`")
        if value.lower().startswith("json"):
            value = value[4:]
        value = value.strip()
    if not value.startswith("{"):
        start = value.find("{")
        end = value.rfind("}")
        if start >= 0 and end > start:
            value = value[start : end + 1]
    return value


def parse_vision_response(content: str) -> dict[str, Any]:
    text = _strip_code_fence(content or "")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise VisionError(
            f"返回内容不是合法 JSON：{exc}；内容开头：{text[:300]!r}"
        ) from exc
    if not isinstance(data, dict):
        raise VisionError("返回的 JSON 不是对象")
    blocks = data.get("blocks")
    new_items = data.get("new", [])
    if blocks is None and not new_items:
        raise VisionError("JSON 中缺少 blocks 数组")
    if blocks is not None and not isinstance(blocks, list):
        raise VisionError("blocks 不是数组")
    if new_items is not None and not isinstance(new_items, list):
        raise VisionError("new 不是数组")
    return data


def looks_like_japanese(text: str) -> bool:
    """粗筛模型是否把中文译文当作日文原文返回。"""

    value = (text or "").strip()
    if not value:
        return False
    if _KANA_RE.search(value):
        return True
    if any(ch in _SIMPLIFIED_MARKERS for ch in value):
        return False
    if any(ch in _CHINESE_ONLY_PUNCT for ch in value):
        return False
    # 简体中文专用字形通常不在 CP932 中；日文汉字和符号一般可编码。
    if any(_cjk_char(ch) and not _is_cp932_char(ch) for ch in value):
        return False
    return True


def _normalize_text(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
    return "\n".join(line for line in lines if line).strip()


def _compare_key(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _coerce_confidence(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return min(1.0, max(0.0, number))


def _map_bbox(raw: Any, width: int, height: int) -> list[int] | None:
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    try:
        values = [float(v) for v in raw]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in values):
        return None
    x1, x2 = sorted((values[0], values[2]))
    y1, y2 = sorted((values[1], values[3]))
    if x2 <= 0 or x1 >= 1000 or y2 <= 0 or y1 >= 1000:
        return None
    x1 = min(1000.0, max(0.0, x1))
    x2 = min(1000.0, max(0.0, x2))
    y1 = min(1000.0, max(0.0, y1))
    y2 = min(1000.0, max(0.0, y2))
    px1 = round(x1 / 1000.0 * width)
    px2 = round(x2 / 1000.0 * width)
    py1 = round(y1 / 1000.0 * height)
    py2 = round(y2 / 1000.0 * height)
    min_size = 12
    px2 = min(width, px2)
    py2 = min(height, py2)
    if px2 - px1 < min_size:
        px2 = min(width, px1 + min_size)
        if px2 - px1 < min_size:
            px1 = max(0, px2 - min_size)
    if py2 - py1 < min_size:
        py2 = min(height, py1 + min_size)
        if py2 - py1 < min_size:
            py1 = max(0, py2 - min_size)
    if px2 <= px1 or py2 <= py1:
        return None
    return [int(px1), int(py1), int(px2), int(py2)]


def _iou(a: list[int], b: list[int]) -> float:
    left = max(a[0], b[0])
    top = max(a[1], b[1])
    right = min(a[2], b[2])
    bottom = min(a[3], b[3])
    if right <= left or bottom <= top:
        return 0.0
    inter = (right - left) * (bottom - top)
    area_a = max(1, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / max(1, area_a + area_b - inter)


def _next_new_id(blocks: list[TextBlock]) -> str:
    used = {block.id for block in blocks}
    index = 0
    while f"v{index:02d}" in used:
        index += 1
    return f"v{index:02d}"


def _reorder_blocks(blocks: list[TextBlock], page_height: int) -> None:
    band_height = max(24.0, (page_height or 1) / 14.0)

    def key(block: TextBlock):
        x1, y1, x2, y2 = block.bbox
        cx = (x1 + x2) / 2.0
        cy = (y1 + y2) / 2.0
        band = int(cy / band_height)
        return (band, -cx if block.vertical else cx)

    for order, block in enumerate(sorted(blocks, key=key)):
        block.order = order


def _dedupe_priority(block: TextBlock) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = block.bbox
    area = max(1, (x2 - x1) * (y2 - y1))
    return (
        1 if block.manual else 0,
        1 if block.translation.strip() else 0,
        1 if block.text.strip() else 0,
        area,
    )


def _texts_duplicate(first: str, second: str) -> bool:
    key_a = _compare_key(first)
    key_b = _compare_key(second)
    if not key_a or not key_b:
        return config.VISION_DEDUPE_ALLOW_EMPTY_TEXT
    if key_a == key_b:
        return True
    if len(key_a) <= 2 or len(key_b) <= 2:
        return False
    return (
        difflib.SequenceMatcher(None, key_a, key_b).ratio()
        >= config.VISION_DEDUPE_TEXT_SIMILARITY
    )


def _merge_duplicate_fields(winner: TextBlock, loser: TextBlock) -> bool:
    """把 loser 独有的文字/译文合并到 winner，返回 winner 是否获得了新文字。"""

    gained_text = False
    if not winner.text.strip() and loser.text.strip():
        winner.text = loser.text
        winner.lines = list(loser.lines)
        winner.vertical = loser.vertical
        winner.language = loser.language
        winner.font_size = loser.font_size
        winner.kind = loser.kind or winner.kind
        winner.source = loser.source or winner.source
        if loser.confidence:
            winner.confidence = loser.confidence
        gained_text = True
    texts_match = _compare_key(winner.text) == _compare_key(loser.text)
    if (
        not winner.translation.strip()
        and loser.translation.strip()
        and (texts_match or not winner.text.strip())
    ):
        winner.translation = loser.translation
    winner.manual = winner.manual or loser.manual
    return gained_text


def dedupe_existing_blocks(page: PageData) -> dict[str, Any]:
    """清理高重叠且文字重复的已有文本框，保留优先级更高的一个。

    优先级：manual > 有译文 > 有文字 > 面积更大。两个都是 manual 时跳过，
    避免删除用户手工编辑过的框。空文字框只有开启 VISION_DEDUPE_ALLOW_EMPTY_TEXT
    时才会参与去重。清理后的页面仍需调用方保存，并可被撤销快照恢复。
    """

    summary: dict[str, Any] = {
        "removed": 0,
        "removed_ids": [],
        "merged_ids": [],
        "needs_translation_ids": [],
    }
    if not config.VISION_DEDUPE_EXISTING_BLOCKS:
        return summary
    blocks = list(page.blocks)
    if len(blocks) < 2:
        return summary

    priority = sorted(
        range(len(blocks)),
        key=lambda index: _dedupe_priority(blocks[index]),
        reverse=True,
    )
    removed: set[int] = set()
    for position, winner_index in enumerate(priority):
        if winner_index in removed:
            continue
        winner = blocks[winner_index]
        if winner.hidden:
            continue
        for loser_index in priority[position + 1 :]:
            if loser_index in removed:
                continue
            loser = blocks[loser_index]
            if loser.hidden:
                continue
            if winner.manual and loser.manual:
                continue
            if _iou(winner.bbox, loser.bbox) < config.VISION_DEDUPE_MIN_IOU:
                continue
            if not _texts_duplicate(winner.text, loser.text):
                continue

            gained_text = _merge_duplicate_fields(winner, loser)
            removed.add(loser_index)
            summary["removed"] += 1
            summary["removed_ids"].append(loser.id)
            if winner.id not in summary["merged_ids"]:
                summary["merged_ids"].append(winner.id)
            if (
                gained_text
                and winner.text.strip()
                and not winner.translation.strip()
                and not winner.manual
                and winner.id not in summary["needs_translation_ids"]
            ):
                summary["needs_translation_ids"].append(winner.id)

    if removed:
        page.blocks = [
            block for index, block in enumerate(blocks) if index not in removed
        ]
        _reorder_blocks(page.blocks, int(page.height or 1))
    return summary


def merge_vision_result(
    page: PageData,
    result: dict[str, Any],
    *,
    model: str,
    prompt_version: int,
    thinking_level: str,
) -> dict[str, Any]:
    """把视觉模型结果合并进 page，返回统计信息。"""

    width = int(page.width or 1)
    height = int(page.height or 1)
    summary: dict[str, Any] = {
        "corrected": 0,
        "unchanged": 0,
        "added": 0,
        "skipped": 0,
        "low_confidence": 0,
        "invalid": 0,
        "duplicate": 0,
        "empty": 0,
        "filtered": 0,
        "uncertain": 0,
        "changed_ids": [],
        "added_ids": [],
        "skipped_ids": [],
    }
    existing = {block.id: block for block in page.blocks}
    seen_result_ids: set[str] = set()

    for item in result.get("blocks") or []:
        if not isinstance(item, dict):
            summary["invalid"] += 1
            continue
        block_id = str(item.get("id", "")).strip()
        if block_id in seen_result_ids:
            summary["invalid"] += 1
            continue
        seen_result_ids.add(block_id)
        block = existing.get(block_id)
        if block is None:
            summary["invalid"] += 1
            continue
        text = _normalize_text(item.get("text"))
        if not text:
            summary["empty"] += 1
            summary["skipped_ids"].append(block_id)
            continue
        if not looks_like_japanese(text):
            summary["invalid"] += 1
            summary["skipped_ids"].append(block_id)
            continue
        original_length = len(_compare_key(block.text))
        if original_length and len(_compare_key(text)) > max(200, original_length * 4):
            # 防止模型把整页文字塞进一个框。
            summary["invalid"] += 1
            summary["skipped_ids"].append(block_id)
            continue
        confidence = _coerce_confidence(item.get("confidence"))
        kind = _normalize_kind(item.get("kind"))
        vertical = item.get("vertical")
        changed = _compare_key(text) != _compare_key(block.text)
        if (
            changed
            and confidence is not None
            and confidence < config.VISION_EXISTING_MIN_CONFIDENCE
        ):
            # 模型自己也没把握时保留原 OCR，避免把猜测写进页面。
            summary["uncertain"] += 1
            summary["skipped_ids"].append(block_id)
            continue
        if not changed:
            summary["unchanged"] += 1
            block.source = "vlm"
            if confidence is not None:
                block.confidence = confidence
            if kind:
                block.kind = kind
            continue
        block.text = text
        block.translation = ""
        block.manual = False
        block.source = "vlm"
        if confidence is not None:
            block.confidence = confidence
        if kind:
            block.kind = kind
        if isinstance(vertical, bool):
            block.vertical = vertical
        summary["corrected"] += 1
        summary["changed_ids"].append(block_id)
        if confidence is not None and confidence < 0.5:
            summary["low_confidence"] += 1

    seen_new_text: set[str] = set()
    for item in result.get("new") or []:
        if not isinstance(item, dict):
            summary["invalid"] += 1
            continue
        text = _normalize_text(item.get("text"))
        if not text:
            summary["empty"] += 1
            continue
        if not looks_like_japanese(text):
            summary["invalid"] += 1
            continue
        bbox = _map_bbox(item.get("bbox"), width, height)
        if bbox is None:
            summary["invalid"] += 1
            continue
        if any(_iou(bbox, other.bbox) > 0.5 for other in page.blocks):
            summary["duplicate"] += 1
            continue
        confidence = _coerce_confidence(item.get("confidence"))
        kind = _normalize_kind(item.get("kind"))
        mode = (
            config.VISION_NEW_BLOCK_MODE
            if config.VISION_ALLOW_NEW_BLOCKS
            else "off"
        )
        if mode not in {"conservative", "balanced"}:
            summary["filtered"] += 1
            continue
        if kind == "dialogue":
            if mode == "balanced":
                min_area = config.VISION_BALANCED_DIALOGUE_MIN_AREA_RATIO
                min_side = config.VISION_BALANCED_DIALOGUE_MIN_SIDE_PX
                min_confidence = config.VISION_BALANCED_DIALOGUE_MIN_CONFIDENCE
            else:
                min_area = config.VISION_NEW_DIALOGUE_MIN_AREA_RATIO
                min_side = config.VISION_NEW_DIALOGUE_MIN_SIDE_PX
                min_confidence = config.VISION_NEW_DIALOGUE_MIN_CONFIDENCE
        elif kind == "sign":
            if mode == "balanced":
                min_area = config.VISION_BALANCED_SIGN_MIN_AREA_RATIO
                min_side = config.VISION_BALANCED_SIGN_MIN_SIDE_PX
                min_confidence = config.VISION_BALANCED_SIGN_MIN_CONFIDENCE
            else:
                min_area = config.VISION_NEW_SIGN_MIN_AREA_RATIO
                min_side = config.VISION_NEW_SIGN_MIN_SIDE_PX
                min_confidence = config.VISION_NEW_SIGN_MIN_CONFIDENCE
        else:
            # 不新增拟声词、未知类型和装饰字，只修正已有框。
            summary["filtered"] += 1
            continue
        block_width = max(1, bbox[2] - bbox[0])
        block_height = max(1, bbox[3] - bbox[1])
        area_ratio = (block_width * block_height) / max(1, width * height)
        if area_ratio < min_area or min(block_width, block_height) < min_side:
            summary["filtered"] += 1
            continue
        if confidence is None or confidence < min_confidence:
            summary["filtered"] += 1
            continue
        text_key = _compare_key(text)
        if config.VISION_NEW_DEDUPE_TEXT and text_key in seen_new_text:
            summary["duplicate"] += 1
            continue
        seen_new_text.add(text_key)
        new_id = _next_new_id(page.blocks)
        x1, y1, x2, y2 = bbox
        page.blocks.append(
            TextBlock(
                id=new_id,
                bbox=bbox,
                lines=[
                    TextLine(
                        bbox=list(bbox),
                        quad=[[x1, y1], [x2, y1], [x2, y2], [x1, y2]],
                        text=text,
                    )
                ],
                text=text,
                vertical=bool(item.get("vertical", False)),
                kind=kind or "sfx",
                source="vlm",
                confidence=confidence if confidence is not None else 0.0,
                manual=False,
                order=len(page.blocks),
            )
        )
        summary["added"] += 1
        summary["added_ids"].append(new_id)
        if confidence is not None and confidence < 0.5:
            summary["low_confidence"] += 1

    summary["skipped"] = (
        summary["invalid"]
        + summary["duplicate"]
        + summary["empty"]
        + summary["filtered"]
        + summary["uncertain"]
    )
    _reorder_blocks(page.blocks, height)
    return summary


def compute_vision_signature(
    image_path: str | Path,
    page: PageData,
    *,
    model: str,
    prompt_version: int,
    thinking_level: str,
) -> str:
    digest = hashlib.sha256()
    try:
        stat = os.stat(image_path)
        digest.update(f"{stat.st_size}:{stat.st_mtime_ns}".encode("ascii"))
    except OSError:
        digest.update(b"missing")
    payload = [
        {
            "id": block.id,
            "bbox": [int(v) for v in block.bbox],
            "text": block.text,
        }
        for block in sorted(page.blocks, key=lambda item: item.id)
    ]
    digest.update(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    )
    digest.update(
        f"|{model}|{prompt_version}|{thinking_level}".encode("utf-8")
    )
    return digest.hexdigest()


def _normalize_usage(usage: Any) -> dict[str, int]:
    if not isinstance(usage, dict):
        return {"input_tokens": 0, "output_tokens": 0}
    return {
        "input_tokens": int(
            usage.get("prompt_tokens", usage.get("input_tokens", 0)) or 0
        ),
        "output_tokens": int(
            usage.get("completion_tokens", usage.get("output_tokens", 0)) or 0
        ),
    }


class DeepSeekVisionClient:
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout: float | None = None,
        thinking_level: str | None = None,
    ) -> None:
        self.api_key = api_key or config.load_api_key()
        self.model = model or config.DEEPSEEK_VISION_MODEL
        self.base_url = (base_url or config.DEEPSEEK_BASE_URL).rstrip("/")
        self.timeout = timeout or config.VISION_TIMEOUT
        self.thinking_level = thinking_level or config.VISION_THINKING_LEVEL
        self.last_used_fallback = False
        self.session = requests.Session()

    def correct_page(
        self,
        page: PageData,
        image_path: str | Path,
    ) -> tuple[dict[str, Any], dict[str, int]]:
        self.last_used_fallback = False
        image_bytes, _width, _height = render_annotated_page(image_path, page)
        messages = build_messages(page, image_bytes)
        try:
            return self._request_and_parse(messages)
        except VisionError as exc:
            if self.thinking_level.lower() in {"off", "none"}:
                raise
            # 低/高思考深度偶发空内容或坏 JSON 时，自动用 off 再试一次。
            fallback = DeepSeekVisionClient(
                api_key=self.api_key,
                model=self.model,
                base_url=self.base_url,
                timeout=self.timeout,
                thinking_level="off",
            )
            try:
                result = fallback._request_and_parse(messages)
            except VisionError as fallback_exc:
                raise VisionError(
                    f"视觉精翻失败（回退 off 仍失败）：{fallback_exc}"
                ) from fallback_exc
            self.last_used_fallback = True
            return result

    def _request_and_parse(
        self,
        messages: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, int]]:
        last_error: Exception | None = None
        for attempt in range(3):
            content, usage = self._chat(messages, max_tokens=config.VISION_MAX_TOKENS)
            try:
                return parse_vision_response(content), _normalize_usage(usage)
            except VisionError as exc:
                last_error = exc
                if attempt < 2:
                    messages = messages + [
                        {"role": "assistant", "content": content},
                        {
                            "role": "user",
                            "content": (
                                f"上一次输出不合格：{exc}。"
                                "请只输出规定的 JSON 对象，不要 Markdown、解释或中文译文。"
                            ),
                        },
                    ]
                    time.sleep(0.5 * (attempt + 1))
        raise VisionError(f"视觉模型没有返回合格的 JSON：{last_error}")

    def _chat(
        self,
        messages: list[dict[str, Any]],
        max_tokens: int,
    ) -> tuple[str, dict[str, Any]]:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.1,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
            "reasoning_effort": config.reasoning_effort(self.thinking_level),
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        url = f"{self.base_url}/chat/completions"

        last_error: Exception | None = None
        for attempt in range(3):
            try:
                response = self.session.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=self.timeout,
                )
                if response.status_code == 401:
                    raise VisionError("DeepSeek 鉴权失败，请检查 API key 是否正确。")
                if 400 <= response.status_code < 500:
                    detail = response.text.strip()[:500]
                    raise VisionError(
                        f"视觉请求被拒绝（HTTP {response.status_code}）：{detail}"
                    )
                response.raise_for_status()
                data = response.json()
                choice = data["choices"][0]
                content = choice["message"].get("content")
                if not isinstance(content, str) or not content.strip():
                    finish = choice.get("finish_reason", "unknown")
                    last_error = VisionError(
                        f"视觉模型返回了空内容（finish_reason={finish}）"
                    )
                    if attempt < 2:
                        time.sleep(2 ** attempt)
                        continue
                    raise last_error
                return content, data.get("usage") or {}
            except VisionError:
                raise
            except (requests.RequestException, KeyError, IndexError, ValueError) as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(2 ** attempt)
        raise VisionError(f"调用视觉模型失败：{last_error}")


def vision_metadata(
    *,
    model: str,
    thinking_level: str,
    prompt_version: int,
    signature: str,
    input_tokens: int,
    output_tokens: int,
    fallback: bool = False,
) -> dict[str, Any]:
    data = {
        "model": model,
        "thinking_level": thinking_level,
        "prompt_version": prompt_version,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "signature": signature,
        "input_tokens": int(input_tokens),
        "output_tokens": int(output_tokens),
    }
    if fallback:
        data["fallback"] = True
    return data
