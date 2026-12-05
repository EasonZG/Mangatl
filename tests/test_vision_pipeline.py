from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from core.pipeline import Pipeline
from core.store import ProjectStore
from core.types import PageData, TextBlock


class FakeVisionClient:
    last_used_fallback = False

    def __init__(self) -> None:
        self.calls = 0

    def correct_page(self, page, image_path):
        self.calls += 1
        return {"blocks": [], "new": []}, {
            "input_tokens": 5,
            "output_tokens": 2,
        }


class VisionPipelineDedupeTests(unittest.TestCase):
    def test_vision_folder_removes_duplicate_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            folder = Path(tempdir)
            image_path = folder / "page.png"
            Image.new("RGB", (600, 900), "white").save(image_path)
            stat = image_path.stat()
            page = PageData(
                image=image_path.name,
                width=600,
                height=900,
                image_size=stat.st_size,
                image_mtime=stat.st_mtime,
                blocks=[
                    TextBlock(
                        id="b00",
                        bbox=[100, 100, 300, 300],
                        text="こんにちは",
                        translation="你好",
                    ),
                    TextBlock(
                        id="b01",
                        bbox=[110, 110, 305, 305],
                        text="こんにちは",
                    ),
                ],
            )
            store = ProjectStore(folder)
            store.save_page(image_path, page)

            fake = FakeVisionClient()
            pipeline = Pipeline(device="cpu", api_key="test-key")
            with mock.patch.object(
                Pipeline, "_ensure_vision", return_value=fake
            ):
                summary = pipeline.vision_folder(folder, [0], force=True)

            loaded = store.load_page(image_path)
            self.assertIsNotNone(loaded)
            self.assertEqual(len(loaded.blocks), 1)
            self.assertEqual(loaded.blocks[0].id, "b00")
            self.assertEqual(loaded.blocks[0].translation, "你好")
            self.assertEqual(summary["duplicates_removed"], 1)
            self.assertEqual(summary["completed"], [0])
            self.assertEqual(fake.calls, 1)
            self.assertTrue(
                store.page_json_path(image_path)
                .with_suffix(".json.bak")
                .is_file()
            )


if __name__ == "__main__":
    unittest.main()
