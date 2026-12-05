"""视觉精翻思考深度试点：对比 off 与 low，不修改原页面 JSON。

用法：

    .venv\\Scripts\\python.exe scripts\\test_vision_thinking.py "漫画文件夹" \
        --pages 1-5 --levels off,low --output .mangatl/vision_pilot

对每个页码和思考深度调用 deepseek-flash，把结果合并到页面副本，输出
report.md、report.csv 和疑难文本块的裁剪图，便于人工比较后决定精翻默认值。
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from PIL import Image

from core import config
from core.ranges import parse_page_ranges
from core.store import ProjectStore
from core.types import PageData
from core.vision import DeepSeekVisionClient, merge_vision_result


def _short(text: str, limit: int = 90) -> str:
    value = (text or "").replace("\r", " ").replace("\n", " / ").strip()
    if len(value) > limit:
        value = value[: limit - 1] + "…"
    return value


def _crop_block(image_path: Path, bbox: list[int], output: Path) -> None:
    with Image.open(image_path) as source:
        image = source.convert("RGB")
    width, height = image.size
    x1, y1, x2, y2 = bbox
    pad = 8
    box = (
        max(0, x1 - pad),
        max(0, y1 - pad),
        min(width, x2 + pad),
        min(height, y2 + pad),
    )
    if box[2] <= box[0] or box[3] <= box[1]:
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    image.crop(box).save(output, quality=90)


def main() -> int:
    parser = argparse.ArgumentParser(description="视觉精翻 off/low 对比试点")
    parser.add_argument("--folder", required=True, help="已 OCR 的漫画文件夹")
    parser.add_argument("--pages", default="1-5", help="页码范围，例如 1-5, 8")
    parser.add_argument("--levels", default="off,low", help="思考深度，例如 off,low")
    parser.add_argument("--output", default=None, help="输出目录")
    parser.add_argument(
        "--vision-model",
        default=config.DEEPSEEK_VISION_MODEL,
        help="视觉模型名",
    )
    args = parser.parse_args()

    folder = Path(args.folder)
    store = ProjectStore(folder)
    images = store.images
    if not images:
        print(f"没有图片：{folder}")
        return 1
    indices = parse_page_ranges(args.pages, len(images))
    levels = [value.strip() for value in args.levels.split(",") if value.strip()]
    if not levels:
        print("没有指定思考深度。")
        return 2

    output = Path(args.output) if args.output else folder / ".mangatl" / "vision_pilot"
    crops_dir = output / "crops"
    output.mkdir(parents=True, exist_ok=True)
    crops_dir.mkdir(parents=True, exist_ok=True)

    api_key = config.load_api_key()
    clients = {
        level: DeepSeekVisionClient(
            api_key=api_key,
            model=args.vision_model,
            thinking_level=level,
        )
        for level in levels
    }

    page_results: list[dict] = []
    crop_jobs: dict[tuple[int, str], list[int]] = {}

    for index in indices:
        image_path = images[index]
        page = store.load_page(image_path)
        if page is None:
            print(f"[skip] 第 {index + 1} 页没有 OCR 结果：{image_path.name}")
            continue
        print(f"\n== 第 {index + 1} 页 {image_path.name} ({len(page.blocks)} 块)")
        for level in levels:
            key = (index, level)
            record: dict = {
                "index": index,
                "page": index + 1,
                "image": image_path.name,
                "level": level,
                "status": "ok",
                "elapsed": 0.0,
                "input_tokens": 0,
                "output_tokens": 0,
                "blocks": {},
                "summary": {},
            }
            started = time.monotonic()
            try:
                result, usage = clients[level].correct_page(page, image_path)
                record["elapsed"] = round(time.monotonic() - started, 2)
                record["input_tokens"] = int(usage.get("input_tokens", 0))
                record["output_tokens"] = int(usage.get("output_tokens", 0))
                copy_page: PageData = PageData.from_dict(page.to_dict())
                summary = merge_vision_result(
                    copy_page,
                    result,
                    model=args.vision_model,
                    prompt_version=config.VISION_PROMPT_VERSION,
                    thinking_level=level,
                )
                record["summary"] = summary
                for block in copy_page.blocks:
                    original = next(
                        (item for item in page.blocks if item.id == block.id), None
                    )
                    original_text = original.text if original is not None else ""
                    record["blocks"][block.id] = {
                        "text": block.text,
                        "original": original_text,
                        "changed": " ".join(original_text.split()) != " ".join(block.text.split()),
                        "confidence": block.confidence,
                        "kind": block.kind,
                        "bbox": list(block.bbox),
                        "added": original is None,
                    }
                    if record["blocks"][block.id]["changed"] or original is None:
                        crop_jobs.setdefault((index, block.id), list(block.bbox))
                print(
                    f"  [{level}] 修正 {summary['corrected']}，新增 {summary['added']}，"
                    f"跳过 {summary['skipped']}，耗时 {record['elapsed']}s，"
                    f"token {record['input_tokens']}→{record['output_tokens']}"
                )
            except Exception as exc:
                record["status"] = f"失败：{exc}"
                record["elapsed"] = round(time.monotonic() - started, 2)
                print(f"  [{level}] 失败：{exc}")
            page_results.append(record)

    # 输出裁剪图，便于人工判断。
    for (index, block_id), bbox in crop_jobs.items():
        name = f"p{index + 1:03d}_{block_id}.jpg"
        try:
            _crop_block(images[index], bbox, crops_dir / name)
        except Exception as exc:
            print(f"[crop] {name} 失败：{exc}")

    # report.md
    lines: list[str] = []
    lines.append("# 视觉精翻思考深度试点")
    lines.append("")
    lines.append(f"- 日期：{datetime.now().isoformat(timespec='seconds')}")
    lines.append(f"- 文件夹：{folder}")
    lines.append(f"- 页码：{args.pages}")
    lines.append(f"- 模型：{args.vision_model}")
    lines.append(f"- 思考深度：{', '.join(levels)}")
    lines.append("")
    lines.append("## 汇总")
    lines.append("")
    header = (
        "| 页 | 深度 | 状态 | 修正 | 新增 | 跳过 | 低置信 | "
        "耗时(s) | 输入 token | 输出 token |"
    )
    lines.append(header)
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for record in page_results:
        summary = record.get("summary") or {}
        lines.append(
            f"| {record['page']} | {record['level']} | {record['status']} | "
            f"{summary.get('corrected', 0)} | {summary.get('added', 0)} | "
            f"{summary.get('skipped', 0)} | {summary.get('low_confidence', 0)} | "
            f"{record['elapsed']} | {record['input_tokens']} | {record['output_tokens']} |"
        )
    lines.append("")

    by_page: dict[int, list[dict]] = {}
    for record in page_results:
        by_page.setdefault(record["index"], []).append(record)
    for index in sorted(by_page):
        records = by_page[index]
        lines.append(f"## 第 {index + 1} 页 · {images[index].name}")
        lines.append("")
        block_ids: list[str] = []
        for record in records:
            for block_id in record.get("blocks", {}):
                if block_id not in block_ids:
                    block_ids.append(block_id)
        if not block_ids:
            lines.append("（没有可用结果）")
            lines.append("")
            continue
        columns = ["原 OCR"] + [record["level"] for record in records] + ["变化"]
        lines.append("| id | " + " | ".join(columns) + " |")
        lines.append("| --- | " + " | ".join("---" for _ in columns) + " |")
        for block_id in block_ids:
            original = ""
            cells: list[str] = []
            changed = False
            for record in records:
                item = record.get("blocks", {}).get(block_id)
                if item is None:
                    cells.append("—")
                    continue
                if not original:
                    original = item.get("original", "") if not item.get("added") else "（新增）"
                cells.append(_short(item.get("text", "")))
                changed = changed or bool(item.get("changed"))
            lines.append(
                "| "
                + block_id
                + " | "
                + _short(original)
                + " | "
                + " | ".join(cells)
                + " | "
                + ("是" if changed else "")
                + " |"
            )
        lines.append("")

    report_path = output / "report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")

    # report.csv
    csv_path = output / "report.csv"
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "page",
                "image",
                "level",
                "status",
                "id",
                "added",
                "changed",
                "confidence",
                "kind",
                "original",
                "text",
            ]
        )
        for record in page_results:
            for block_id, item in record.get("blocks", {}).items():
                writer.writerow(
                    [
                        record["page"],
                        record["image"],
                        record["level"],
                        record["status"],
                        block_id,
                        item.get("added", False),
                        item.get("changed", False),
                        item.get("confidence", 0.0),
                        item.get("kind", ""),
                        item.get("original", ""),
                        item.get("text", ""),
                    ]
                )

    print()
    print(f"报告：{report_path.resolve()}")
    print(f"CSV：{csv_path.resolve()}")
    print(f"裁剪图：{crops_dir.resolve()}")
    print("原页面 JSON 未修改。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
