"""首次端到端验证脚本：检测 + OCR + 翻译第一页。

这个脚本会执行 vendor/comic-text-detector-master 中的第三方检测代码并加载
models/comictextdetector.pt。请由用户在本机自行运行：

    .venv\\Scripts\\python.exe scripts\\test_one_page.py "漫画文件夹路径"

运行后会打印每个文本块的 OCR 与译文，并在漫画目录的 .mangatl/debug/ 下
生成带框线的预览图和文本报告。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from cli import render_overlay, write_report
from core.pipeline import Pipeline
from core.store import ProjectStore


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: test_one_page.py <漫画文件夹>")
        return 2

    folder = Path(sys.argv[1])
    store = ProjectStore(folder)
    images = store.images
    if not images:
        print(f"没有图片：{folder}")
        return 1

    def on_event(event: str, **data) -> None:
        if event == "model":
            print(f"[model] {data.get('message')}", flush=True)
        elif event == "stage":
            print(f"[stage] {data.get('stage')} {data.get('image', '')}", flush=True)
        elif event == "page_done":
            print(f"[done] {data.get('image')}", flush=True)
        elif event == "error":
            print(f"[error] {data.get('image')}: {data.get('message')}", flush=True)

    pipeline = Pipeline(device="cpu", on_event=on_event)
    pipeline.process_folder(folder, translate=True, start=0, limit=1)

    page = store.load_page(images[0])
    if page is None:
        print("没有生成结果，请检查上面的错误。")
        return 1

    debug_dir = Path(folder) / ".mangatl" / "debug"
    render_overlay(images[0], page, debug_dir / f"{images[0].stem}.jpg")
    write_report([(images[0], page)], debug_dir / "report.txt")

    print()
    for block in page.blocks:
        print(f"{block.id} bbox={block.bbox} vertical={block.vertical}")
        print(f"  OCR: {block.text.replace(chr(10), ' / ')}")
        print(f"  译: {block.translation.replace(chr(10), ' / ')}")
    print()
    print(f"结果已保存到 {store.page_json_path(images[0])}")
    print(f"调试图已保存到 {debug_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
