from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from core.store import ProjectStore
from core.types import PageData


class StoreRenameTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.folder = Path(self.tempdir.name)
        self.image = self.folder / "001.png"
        Image.new("RGB", (120, 180), "white").save(self.image)
        stat = self.image.stat()
        self.page = PageData(
            image=self.image.name,
            width=120,
            height=180,
            image_size=stat.st_size,
            image_mtime=stat.st_mtime,
        )
        self.store = ProjectStore(self.folder)
        self.store.save_page(self.image, self.page)

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_rename_keeps_sidecar(self) -> None:
        # 用批量改名工具同时重命名图片和同名 JSON 时，JSON 内的 image 字段仍是旧名。
        source_json = self.store.page_json_path(self.image)
        renamed = self.folder / "001_renamed.png"
        self.image.rename(renamed)
        source_json.rename(self.store.page_json_path(renamed))
        loaded = self.store.load_page(renamed)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.image, renamed.name)

    def test_changed_mtime_rejects_sidecar(self) -> None:
        os.utime(self.image, (self.page.image_mtime + 30, self.page.image_mtime + 30))
        self.assertIsNone(self.store.load_page(self.image))

    def test_changed_size_rejects_sidecar(self) -> None:
        Image.new("RGB", (120, 181), "white").save(self.image)
        self.assertIsNone(self.store.load_page(self.image))


if __name__ == "__main__":
    unittest.main()
