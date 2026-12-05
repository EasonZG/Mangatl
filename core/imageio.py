from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image


def imread_bgr(path: str | Path) -> np.ndarray:
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        raise OSError(f"图片为空或无法读取：{path}")
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if image is None:
        raise OSError(f"无法解码图片：{path}")
    return image


def image_size(path: str | Path) -> tuple[int, int]:
    with Image.open(path) as image:
        return image.size
