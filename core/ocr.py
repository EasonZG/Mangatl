from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from . import config


def _gaussian_kernel(size: int, sigma: float) -> np.ndarray:
    x = np.arange(size, dtype=np.float64) - (size - 1) / 2.0
    kernel = np.exp(-(x * x) / (2.0 * sigma * sigma))
    total = kernel.sum()
    return kernel / total if total > 0 else kernel


class MangaOcrEngine:
    """Line-level Japanese OCR based on kha-white/manga-ocr.

    The crop / vertical-rotation / long-line splitting logic mirrors mokuro's
    MangaPageOcr so behavior stays close to the reference implementation.
    """

    TEXT_HEIGHT = 64
    MAX_RATIO_VERT = 16
    MAX_RATIO_HOR = 8
    ANCHOR_WINDOW = 2

    def __init__(self, model_dir: str | Path | None = None, device: str = "cpu") -> None:
        from manga_ocr import MangaOcr  # type: ignore

        target_dir = Path(model_dir or config.OCR_MODEL_DIR)
        if not (target_dir / "config.json").is_file():
            self._download_model(target_dir)

        self.model_dir = target_dir
        self.device = device
        self._model = MangaOcr(
            pretrained_model_name_or_path=str(target_dir),
            force_cpu=(device == "cpu"),
        )

    MODEL_FILES = (
        "config.json",
        "preprocessor_config.json",
        "special_tokens_map.json",
        "tokenizer_config.json",
        "vocab.txt",
        "pytorch_model.bin",
    )

    @classmethod
    def _download_model(cls, target_dir: Path) -> None:
        import requests

        target_dir.mkdir(parents=True, exist_ok=True)
        base = (
            f"{config.HF_ENDPOINT.rstrip('/')}/"
            f"{config.OCR_REPO}/resolve/main"
        )
        for name in cls.MODEL_FILES:
            destination = target_dir / name
            if destination.is_file() and destination.stat().st_size > 0:
                continue
            part = destination.with_suffix(destination.suffix + ".part")
            with requests.get(
                f"{base}/{name}",
                stream=True,
                timeout=120,
                allow_redirects=True,
            ) as response:
                response.raise_for_status()
                expected = int(response.headers.get("Content-Length", 0))
                written = 0
                with open(part, "wb") as handle:
                    for chunk in response.iter_content(chunk_size=1 << 20):
                        if not chunk:
                            continue
                        handle.write(chunk)
                        written += len(chunk)
                if expected and written != expected:
                    raise OSError(
                        f"模型文件下载不完整：{name} "
                        f"({written}/{expected} bytes)"
                    )
            part.replace(destination)

    def ocr_block_lines(self, image_bgr: np.ndarray, mask_refined: np.ndarray, block: Any) -> list[str]:
        texts: list[str] = []
        for index in range(len(block.lines)):
            try:
                crops = self._split_into_chunks(image_bgr, mask_refined, block, index)
            except Exception:
                crops = [self._fallback_crop(image_bgr, block, index)]

            line_text = ""
            for crop in crops:
                if crop is None or crop.size == 0:
                    continue
                if block.vertical:
                    crop = cv2.rotate(crop, cv2.ROTATE_90_CLOCKWISE)
                if crop.ndim == 2:
                    crop = cv2.cvtColor(crop, cv2.COLOR_GRAY2BGR)
                pil_image = Image.fromarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))
                try:
                    line_text += self._model(pil_image)
                except Exception:
                    # Keep whatever was recognized before the failure.
                    pass
            texts.append(line_text)
        return texts

    @staticmethod
    def _fallback_crop(image_bgr: np.ndarray, block: Any, line_index: int) -> np.ndarray:
        quad = np.array(block.lines[line_index], dtype=np.float64).reshape(-1, 2)
        h, w = image_bgr.shape[:2]
        x1 = max(0, int(quad[:, 0].min()) - 2)
        y1 = max(0, int(quad[:, 1].min()) - 2)
        x2 = min(w, int(quad[:, 0].max()) + 2)
        y2 = min(h, int(quad[:, 1].max()) + 2)
        return image_bgr[y1:y2, x1:x2].copy()

    def _split_into_chunks(
        self,
        image_bgr: np.ndarray,
        mask_refined: np.ndarray,
        block: Any,
        line_index: int,
    ) -> list[np.ndarray]:
        line_crop = block.get_transformed_region(image_bgr, line_index, self.TEXT_HEIGHT)
        if line_crop is None or line_crop.size == 0:
            raise ValueError("empty line crop")

        height, width = line_crop.shape[:2]
        max_ratio = self.MAX_RATIO_VERT if block.vertical else self.MAX_RATIO_HOR
        ratio = width / max(height, 1)
        if ratio <= max_ratio:
            return [line_crop]

        kernel = _gaussian_kernel(self.TEXT_HEIGHT * 2, self.TEXT_HEIGHT / 8.0)
        line_mask = block.get_transformed_region(mask_refined, line_index, self.TEXT_HEIGHT)
        if line_mask is None or line_mask.size == 0:
            return [line_crop]
        if line_mask.ndim == 3:
            line_mask = cv2.cvtColor(line_mask, cv2.COLOR_BGR2GRAY)

        num_chunks = int(np.ceil(ratio / max_ratio))
        anchors = np.linspace(0, width, num_chunks + 1)[1:-1]
        density = line_mask.sum(axis=0).astype(np.float64)
        density = np.convolve(density, kernel, "same")
        peak = density.max()
        if peak > 0:
            density /= peak

        anchor_window = self.ANCHOR_WINDOW * self.TEXT_HEIGHT
        cut_points: list[int] = []
        for anchor in anchors:
            anchor = int(anchor)
            start = int(np.clip(anchor - anchor_window // 2, 0, width))
            end = int(np.clip(anchor + anchor_window // 2, 0, width))
            if end <= start:
                cut_points.append(anchor)
                continue
            cut_points.append(start + int(density[start:end].argmin()))

        return [part for part in np.split(line_crop, cut_points, axis=1) if part.size > 0]
