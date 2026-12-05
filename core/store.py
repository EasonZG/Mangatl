from __future__ import annotations

import ctypes
import json
import os
import re
from pathlib import Path
from typing import Any

from . import config
from .types import PageData

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}


def natural_key(path: Path) -> tuple[tuple[int, Any], ...]:
    parts = re.split(r"(\d+)", path.name.lower())
    return tuple((0, int(part)) if part.isdigit() else (1, part) for part in parts)


def scan_images(folder: str | Path) -> list[Path]:
    root = Path(folder)
    if not root.is_dir():
        return []
    return sorted(
        (
            path
            for path in root.iterdir()
            if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
        ),
        key=natural_key,
    )


def _hide_on_windows(path: Path) -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x02)
    except Exception:
        pass


class ProjectStore:
    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder)
        self.sidecar = self.folder / config.SIDECAR_DIR
        self.pages_dir = self.sidecar / "pages"
        self.meta_path = self.sidecar / "project.json"

    def ensure_dirs(self) -> None:
        self.pages_dir.mkdir(parents=True, exist_ok=True)
        _hide_on_windows(self.sidecar)

    @property
    def images(self) -> list[Path]:
        return scan_images(self.folder)

    def page_json_path(self, image_path: str | Path) -> Path:
        image_path = Path(image_path)
        return self.pages_dir / f"{image_path.stem}.json"

    def load_meta(self) -> dict[str, Any]:
        defaults: dict[str, Any] = {
            "schema": config.SCHEMA_VERSION,
            "title": self.folder.name,
            "glossary": [],
            "reading_direction": "rtl",
            "translation_model": config.DEEPSEEK_MODEL,
            "prompt_version": config.PROMPT_VERSION,
        }
        try:
            data = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return defaults
        if isinstance(data, dict):
            defaults.update(data)
        return defaults

    def save_meta(self, meta: dict[str, Any]) -> None:
        self.ensure_dirs()
        self._atomic_write_json(self.meta_path, meta)

    def load_page(self, image_path: str | Path, check_stale: bool = True) -> PageData | None:
        json_path = self.page_json_path(image_path)
        try:
            raw = json.loads(json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        try:
            page = PageData.from_dict(raw)
        except (TypeError, ValueError):
            return None
        if check_stale and not page.matches_file(image_path):
            # 兼容整理/重命名：文件名变了但大小和 mtime 一致时视为同一张图。
            try:
                stat = os.stat(image_path)
            except OSError:
                return None
            same_content = (
                page.image_size == stat.st_size
                and abs(page.image_mtime - stat.st_mtime) < 0.001
            )
            if not same_content:
                return None
            page.image = Path(image_path).name
        return page

    def save_page(self, image_path: str | Path, page: PageData) -> None:
        self.ensure_dirs()
        self._atomic_write_json(self.page_json_path(image_path), page.to_dict())

    def save_page_dict(self, image_path: str | Path, data: dict[str, Any]) -> None:
        self.ensure_dirs()
        self._atomic_write_json(self.page_json_path(image_path), data)

    def delete_page(self, image_path: str | Path) -> None:
        try:
            self.page_json_path(image_path).unlink()
        except FileNotFoundError:
            pass

    @staticmethod
    def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temp, path)
