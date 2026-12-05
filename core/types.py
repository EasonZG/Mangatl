from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class TextLine:
    bbox: list[int]
    quad: list[list[int]]
    text: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TextLine":
        return cls(
            bbox=[int(v) for v in data.get("bbox", [0, 0, 0, 0])],
            quad=[[int(x), int(y)] for x, y in data.get("quad", [])],
            text=str(data.get("text", "")),
        )


@dataclass
class TextBlock:
    id: str
    bbox: list[int]
    lines: list[TextLine] = field(default_factory=list)
    text: str = ""
    translation: str = ""
    vertical: bool = False
    language: str = "unknown"
    font_size: int = 0
    order: int = 0
    kind: str = "speech"
    manual: bool = False
    hidden: bool = False
    source: str = ""
    confidence: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["lines"] = [line.to_dict() for line in self.lines]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TextBlock":
        return cls(
            id=str(data.get("id", "")),
            bbox=[int(v) for v in data.get("bbox", [0, 0, 0, 0])],
            lines=[TextLine.from_dict(item) for item in data.get("lines", [])],
            text=str(data.get("text", "")),
            translation=str(data.get("translation", "")),
            vertical=bool(data.get("vertical", False)),
            language=str(data.get("language", "unknown")),
            font_size=int(data.get("font_size", 0)),
            order=int(data.get("order", 0)),
            kind=str(data.get("kind", "speech")),
            manual=bool(data.get("manual", False)),
            hidden=bool(data.get("hidden", False)),
            source=str(data.get("source", "")),
            confidence=float(data.get("confidence", 0.0) or 0.0),
        )


@dataclass
class PageData:
    image: str
    width: int
    height: int
    blocks: list[TextBlock] = field(default_factory=list)
    schema: int = 1
    image_size: int = 0
    image_mtime: float = 0.0
    engine: dict[str, str] = field(default_factory=dict)
    translation_model: str = ""
    prompt_version: int = 0
    translated_at: str = ""
    vision: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "schema": self.schema,
            "image": self.image,
            "width": self.width,
            "height": self.height,
            "image_size": self.image_size,
            "image_mtime": self.image_mtime,
            "engine": dict(self.engine),
            "translation": {
                "model": self.translation_model,
                "prompt_version": self.prompt_version,
                "at": self.translated_at,
            },
            "blocks": [block.to_dict() for block in self.blocks],
        }
        if self.vision:
            data["vision"] = dict(self.vision)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PageData":
        translation = data.get("translation") or {}
        return cls(
            schema=int(data.get("schema", 1)),
            image=str(data.get("image", "")),
            width=int(data.get("width", 0)),
            height=int(data.get("height", 0)),
            image_size=int(data.get("image_size", 0)),
            image_mtime=float(data.get("image_mtime", 0.0)),
            engine={str(k): str(v) for k, v in (data.get("engine") or {}).items()},
            translation_model=str(translation.get("model", "")),
            prompt_version=int(translation.get("prompt_version", 0)),
            translated_at=str(translation.get("at", "")),
            vision=dict(data.get("vision") or {}),
            blocks=[TextBlock.from_dict(item) for item in data.get("blocks", [])],
        )

    def matches_file(self, image_path: str | Path) -> bool:
        try:
            stat = os.stat(image_path)
        except OSError:
            return False
        return (
            self.image == Path(image_path).name
            and self.image_size == stat.st_size
            and abs(self.image_mtime - stat.st_mtime) < 0.001
        )
