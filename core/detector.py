from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from . import config


class ComicTextDetector:
    """Thin wrapper around dmMaze/comic-text-detector."""

    def __init__(
        self,
        weights: str | Path | None = None,
        device: str = "cpu",
        input_size: int = 1024,
    ) -> None:
        if not config.VENDOR_DIR.is_dir():
            raise RuntimeError(f"缺少 comic-text-detector 源码目录：{config.VENDOR_DIR}")

        from inference import TextDetector  # type: ignore

        weights_path = Path(weights or config.DETECTOR_WEIGHTS)
        if not weights_path.is_file():
            raise FileNotFoundError(f"缺少检测模型权重：{weights_path}")

        self.device = device
        self._impl = TextDetector(
            model_path=str(weights_path),
            input_size=input_size,
            device=device,
            act="leaky",
        )

    def detect(self, image_bgr: np.ndarray) -> tuple[list[Any], np.ndarray]:
        # refine_mode=1 is REFINEMASK_ANNOTATION; keep_undetected_mask mirrors mokuro.
        _mask, mask_refined, blocks = self._impl(
            image_bgr,
            refine_mode=1,
            keep_undetected_mask=True,
        )
        return list(blocks), mask_refined
