from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from core.types import PageData
from core.vision import DeepSeekVisionClient, VisionError


class VisionFallbackTests(unittest.TestCase):
    def test_low_failure_falls_back_to_off(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            image_path = Path(tempdir) / "page.png"
            Image.new("RGB", (100, 100), "white").save(image_path)
            page = PageData(image=image_path.name, width=100, height=100)

            calls: list[str] = []

            def fake_chat(self, messages, max_tokens):
                calls.append(self.thinking_level)
                if self.thinking_level != "off":
                    raise VisionError("视觉模型返回了空内容（finish_reason=stop）")
                return '{"blocks":[],"new":[]}', {
                    "prompt_tokens": 3,
                    "completion_tokens": 2,
                }

            client = DeepSeekVisionClient(
                api_key="test-key",
                model="deepseek-flash",
                thinking_level="low",
            )
            with mock.patch.object(DeepSeekVisionClient, "_chat", fake_chat):
                result, usage = client.correct_page(page, image_path)

            self.assertEqual(result, {"blocks": [], "new": []})
            self.assertEqual(usage, {"input_tokens": 3, "output_tokens": 2})
            self.assertTrue(client.last_used_fallback)
            self.assertIn("low", calls)
            self.assertIn("off", calls)

    def test_off_failure_does_not_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            image_path = Path(tempdir) / "page.png"
            Image.new("RGB", (100, 100), "white").save(image_path)
            page = PageData(image=image_path.name, width=100, height=100)

            def fake_chat(self, messages, max_tokens):
                raise VisionError("network down")

            client = DeepSeekVisionClient(
                api_key="test-key",
                model="deepseek-flash",
                thinking_level="off",
            )
            with mock.patch.object(DeepSeekVisionClient, "_chat", fake_chat):
                with self.assertRaises(VisionError):
                    client.correct_page(page, image_path)
            self.assertFalse(client.last_used_fallback)


if __name__ == "__main__":
    unittest.main()
