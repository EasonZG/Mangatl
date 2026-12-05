from __future__ import annotations

import argparse
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

from PIL import Image, ImageDraw, ImageFont

from core import config
from core.pipeline import Pipeline
from core.store import ProjectStore

FONT_CANDIDATES = [
    Path("C:/Windows/Fonts/msyh.ttc"),
    Path("C:/Windows/Fonts/msgothic.ttc"),
    Path("C:/Windows/Fonts/simhei.ttf"),
]


def _font(size: int):
    for path in FONT_CANDIDATES:
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default()


def render_overlay(image_path: Path, page, output_path: Path) -> None:
    image = Image.open(image_path).convert("RGB")
    draw = ImageDraw.Draw(image, "RGBA")
    scale = max(image.width / 1200.0, 1.0)
    block_width = max(2, int(3 * scale))
    font = _font(max(16, int(18 * scale)))
    small_font = _font(max(12, int(14 * scale)))

    for block in page.blocks:
        x1, y1, x2, y2 = block.bbox
        draw.rectangle([x1, y1, x2, y2], outline=(255, 40, 40, 230), width=block_width)
        label = block.id
        if block.translation:
            label += "  译"
        text_box = draw.textbbox((0, 0), label, font=font)
        draw.rectangle(
            [x1, max(0, y1 - (text_box[3] - text_box[1]) - 8), x1 + (text_box[2] - text_box[0]) + 8, y1],
            fill=(255, 40, 40, 190),
        )
        draw.text((x1 + 4, max(0, y1 - (text_box[3] - text_box[1]) - 6)), label, font=font, fill=(255, 255, 255, 255))
        for line in block.lines:
            lx1, ly1, lx2, ly2 = line.bbox
            draw.rectangle([lx1, ly1, lx2, ly2], outline=(40, 120, 255, 160), width=max(1, block_width - 1))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path, quality=90)


def write_report(pages: list[tuple[Path, object]], output_path: Path) -> None:
    lines: list[str] = []
    for image_path, page in pages:
        lines.append(f"## {image_path.name}  {page.width}x{page.height}  blocks={len(page.blocks)}")
        for block in page.blocks:
            text = block.text.replace("\n", " / ")
            translation = block.translation.replace("\n", " / ")
            lines.append(f"- {block.id} {block.bbox} vertical={block.vertical} lang={block.language}")
            lines.append(f"  OCR: {text}")
            if translation:
                lines.append(f"  译: {translation}")
        lines.append("")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Mangatl 命令行处理工具")
    sub = parser.add_subparsers(dest="command", required=True)

    process = sub.add_parser("process", help="检测 + OCR（可选翻译）")
    process.add_argument("--folder", required=True)
    process.add_argument("--start", type=int, default=0)
    process.add_argument("--limit", type=int, default=None)
    process.add_argument("--no-translate", action="store_true")
    process.add_argument("--redo", action="store_true")
    process.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"])
    process.add_argument("--debug-dir", default=None)

    translate = sub.add_parser("translate", help="只翻译已有 OCR 结果")
    translate.add_argument("--folder", required=True)
    translate.add_argument("--start", type=int, default=0)
    translate.add_argument("--limit", type=int, default=None)
    translate.add_argument("--redo", action="store_true")

    info = sub.add_parser("info", help="查看文件夹与处理状态")
    info.add_argument("--folder", required=True)

    args = parser.parse_args()

    if args.command == "info":
        store = ProjectStore(args.folder)
        images = store.images
        print(f"folder: {store.folder.resolve()}")
        print(f"images: {len(images)}")
        ready = 0
        translated = 0
        for image in images:
            page = store.load_page(image)
            if page is not None:
                ready += 1
                if page.blocks and all(
                    block.translation.strip()
                    for block in page.blocks
                    if block.text.strip() and not block.manual
                ):
                    translated += 1
        print(f"ocr_ready: {ready}")
        print(f"translated: {translated}")
        return 0

    def on_event(event: str, **data) -> None:
        if event == "model":
            print(f"[model] {data.get('message')}")
        elif event == "page_start":
            print(f"[page {data['index'] + 1}/{data['total']}] {data['image']}")
        elif event == "stage":
            stage = data.get("stage")
            if stage in {"detect", "translate"}:
                print(f"  {stage} ...")
        elif event == "page_done":
            print(f"  done: blocks={data.get('blocks', data.get('translated'))}")
        elif event == "error":
            print(f"  [error] {data.get('image')}: {data.get('message')}")

    device = getattr(args, "device", "auto")
    pipeline = Pipeline(device=None if device == "auto" else device, on_event=on_event)

    if args.command == "process":
        folder = Path(args.folder)
        pipeline.process_folder(
            folder,
            translate=not args.no_translate,
            start=args.start,
            limit=args.limit,
            redo=args.redo,
        )
        store = ProjectStore(folder)
        debug_dir = Path(args.debug_dir) if args.debug_dir else folder / config.SIDECAR_DIR / "debug"
        collected = []
        for image in store.images:
            page = store.load_page(image)
            if page is None:
                continue
            collected.append((image, page))
            render_overlay(image, page, debug_dir / f"{image.stem}.jpg")
        if collected:
            write_report(collected, debug_dir / "report.txt")
            print(f"debug: {debug_dir.resolve()}")
        return 0

    if args.command == "translate":
        pipeline.translate_folder(
            args.folder,
            start=args.start,
            limit=args.limit,
            redo=args.redo,
        )
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
