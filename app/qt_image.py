from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QImage, QImageReader, QPixmap
from PIL import Image


def load_pixmap(path: str | Path) -> QPixmap:
    pixmap = QPixmap(str(path))
    if not pixmap.isNull():
        return pixmap

    with Image.open(path) as image:
        rgb = image.convert("RGB")
        width, height = rgb.size
        data = rgb.tobytes("raw", "RGB")
        qimage = QImage(data, width, height, width * 3, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(qimage)


def load_thumbnail(path: str | Path, width: int = 72) -> QPixmap:
    reader = QImageReader(str(path))
    size = reader.size()
    if size.isValid() and size.width() > 0:
        height = max(1, round(size.height() * width / size.width()))
        reader.setScaledSize(QSize(width, height))
        image = reader.read()
        if not image.isNull():
            return QPixmap.fromImage(image)

    pixmap = load_pixmap(path)
    if pixmap.isNull():
        return pixmap
    return pixmap.scaledToWidth(width)
