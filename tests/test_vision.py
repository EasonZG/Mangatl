from __future__ import annotations

import unittest
from unittest import mock

from core import config
from core.types import PageData, TextBlock
from core.vision import (
    compute_vision_signature,
    looks_like_japanese,
    merge_vision_result,
)


def make_page() -> PageData:
    return PageData(
        image="page.jpg",
        width=1000,
        height=1000,
        blocks=[
            TextBlock(
                id="b00",
                bbox=[100, 100, 200, 300],
                text="こんにちは",
                translation="你好",
                manual=True,
            ),
            TextBlock(
                id="b01",
                bbox=[400, 100, 500, 300],
                text="おはよう",
                translation="早上好",
            ),
        ],
    )


class JapaneseCheckTests(unittest.TestCase):
    def test_accepts_japanese(self) -> None:
        for text in ["こんにちは", "ドン", "大丈夫", "立入禁止", "東京"]:
            with self.subTest(text=text):
                self.assertTrue(looks_like_japanese(text))

    def test_rejects_chinese_output(self) -> None:
        for text in ["中文新增", "你好世界", "谢谢", "我愛你", "对不起"]:
            with self.subTest(text=text):
                self.assertFalse(looks_like_japanese(text))

    def test_empty(self) -> None:
        self.assertFalse(looks_like_japanese(""))
        self.assertFalse(looks_like_japanese("   "))


class MergeTests(unittest.TestCase):
    def test_corrected_block_clears_translation_and_manual(self) -> None:
        page = make_page()
        result = {
            "blocks": [
                {
                    "id": "b00",
                    "text": "こんばんは",
                    "confidence": 0.9,
                    "kind": "dialogue",
                    "vertical": True,
                }
            ]
        }
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        block = page.blocks[0]
        self.assertEqual(block.text, "こんばんは")
        self.assertEqual(block.translation, "")
        self.assertFalse(block.manual)
        self.assertEqual(block.source, "vlm")
        self.assertEqual(block.confidence, 0.9)
        self.assertTrue(block.vertical)
        self.assertEqual(block.kind, "dialogue")
        self.assertEqual(summary["corrected"], 1)
        self.assertEqual(summary["changed_ids"], ["b00"])

    def test_existing_low_confidence_change_skipped(self) -> None:
        page = make_page()
        result = {
            "blocks": [
                {"id": "b00", "text": "こんばんは", "confidence": 0.2}
            ]
        }
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        block = page.blocks[0]
        self.assertEqual(block.text, "こんにちは")
        self.assertEqual(block.translation, "你好")
        self.assertTrue(block.manual)
        self.assertEqual(summary["uncertain"], 1)
        self.assertEqual(summary["corrected"], 0)
        self.assertEqual(summary["skipped"], 1)

    def test_unchanged_keeps_translation(self) -> None:
        page = make_page()
        result = {"blocks": [{"id": "b01", "text": "おはよう", "confidence": 0.8}]}
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        block = page.blocks[1]
        self.assertEqual(block.translation, "早上好")
        self.assertEqual(summary["unchanged"], 1)
        self.assertEqual(summary["corrected"], 0)

    def test_whitespace_only_change_keeps_translation(self) -> None:
        page = make_page()
        result = {"blocks": [{"id": "b01", "text": "おはよう\n", "confidence": 0.8}]}
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(page.blocks[1].translation, "早上好")
        self.assertEqual(summary["unchanged"], 1)

    def test_chinese_or_empty_keeps_original(self) -> None:
        page = make_page()
        result = {
            "blocks": [
                {"id": "b00", "text": "你好世界", "confidence": 0.9},
                {"id": "b01", "text": "", "confidence": 0.1},
            ]
        }
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(page.blocks[0].text, "こんにちは")
        self.assertEqual(page.blocks[1].text, "おはよう")
        self.assertEqual(summary["invalid"], 1)
        self.assertEqual(summary["empty"], 1)
        self.assertEqual(summary["corrected"], 0)

    def test_unknown_id_ignored(self) -> None:
        page = make_page()
        result = {"blocks": [{"id": "b99", "text": "ドン", "confidence": 0.9}]}
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(summary["invalid"], 1)
        self.assertEqual(len(page.blocks), 2)

    def test_large_new_block_mapping(self) -> None:
        page = make_page()
        result = {
            "new": [
                {
                    "text": "ドン",
                    "bbox": [600, 600, 800, 660],
                    "confidence": 0.8,
                    "kind": "sign",
                    "vertical": False,
                }
            ]
        }
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(summary["added"], 1)
        self.assertEqual(page.blocks[2].id, "v00")
        self.assertEqual(page.blocks[2].bbox, [600, 600, 800, 660])
        self.assertEqual(page.blocks[2].kind, "sign")

    def test_small_dialogue_filtered(self) -> None:
        page = make_page()
        result = {
            "new": [
                {
                    "text": "はい",
                    "bbox": [500, 500, 520, 520],
                    "confidence": 0.9,
                    "kind": "dialogue",
                }
            ]
        }
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(summary["added"], 0)
        self.assertEqual(summary["filtered"], 1)
        self.assertEqual(summary["skipped"], 1)

    def test_sfx_new_block_filtered(self) -> None:
        page = make_page()
        result = {
            "new": [
                {
                    "text": "ドン",
                    "bbox": [600, 600, 700, 700],
                    "confidence": 0.95,
                    "kind": "sfx",
                }
            ]
        }
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(summary["added"], 0)
        self.assertEqual(summary["filtered"], 1)

    def test_unknown_new_block_filtered(self) -> None:
        page = make_page()
        result = {
            "new": [
                {
                    "text": "ドン",
                    "bbox": [600, 600, 700, 700],
                    "confidence": 0.95,
                    "kind": "unknown",
                }
            ]
        }
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(summary["added"], 0)
        self.assertEqual(summary["filtered"], 1)

    def test_small_sign_filtered(self) -> None:
        page = make_page()
        result = {
            "new": [
                {
                    "text": "看板",
                    "bbox": [500, 500, 600, 540],
                    "confidence": 0.9,
                    "kind": "sign",
                }
            ]
        }
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(summary["added"], 0)
        self.assertEqual(summary["filtered"], 1)

    def test_new_blocks_disabled_by_config(self) -> None:
        page = make_page()
        result = {
            "new": [
                {
                    "text": "おはよう",
                    "bbox": [500, 500, 540, 540],
                    "confidence": 0.9,
                    "kind": "dialogue",
                }
            ]
        }
        with mock.patch.object(config, "VISION_ALLOW_NEW_BLOCKS", False):
            summary = merge_vision_result(
                page,
                result,
                model="deepseek-flash",
                prompt_version=1,
                thinking_level="off",
            )
        self.assertEqual(summary["added"], 0)
        self.assertEqual(summary["filtered"], 1)

    def test_new_block_mode_off(self) -> None:
        page = make_page()
        result = {
            "new": [
                {
                    "text": "おはよう",
                    "bbox": [500, 500, 540, 540],
                    "confidence": 0.9,
                    "kind": "dialogue",
                }
            ]
        }
        with mock.patch.object(config, "VISION_NEW_BLOCK_MODE", "off"):
            summary = merge_vision_result(
                page,
                result,
                model="deepseek-flash",
                prompt_version=1,
                thinking_level="off",
            )
        self.assertEqual(summary["added"], 0)
        self.assertEqual(summary["filtered"], 1)

    def test_balanced_mode_accepts_smaller_dialogue(self) -> None:
        page = make_page()
        result = {
            "new": [
                {
                    "text": "はい",
                    "bbox": [500, 500, 525, 525],
                    "confidence": 0.55,
                    "kind": "dialogue",
                }
            ]
        }
        conservative = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(conservative["added"], 0)
        self.assertEqual(conservative["filtered"], 1)

        with mock.patch.object(config, "VISION_NEW_BLOCK_MODE", "balanced"):
            balanced = merge_vision_result(
                page,
                result,
                model="deepseek-flash",
                prompt_version=1,
                thinking_level="off",
            )
        self.assertEqual(balanced["added"], 1)

    def test_balanced_mode_accepts_medium_sign(self) -> None:
        page = make_page()
        result = {
            "new": [
                {
                    "text": "看板",
                    "bbox": [500, 500, 600, 560],
                    "confidence": 0.65,
                    "kind": "sign",
                }
            ]
        }
        conservative = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(conservative["added"], 0)

        with mock.patch.object(config, "VISION_NEW_BLOCK_MODE", "balanced"):
            balanced = merge_vision_result(
                page,
                result,
                model="deepseek-flash",
                prompt_version=1,
                thinking_level="off",
            )
        self.assertEqual(balanced["added"], 1)

    def test_new_dialogue_accepted(self) -> None:
        page = make_page()
        result = {
            "new": [
                {
                    "text": "おはよう",
                    "bbox": [500, 500, 540, 540],
                    "confidence": 0.8,
                    "kind": "speech",
                }
            ]
        }
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(summary["added"], 1)
        self.assertEqual(page.blocks[2].kind, "dialogue")

    def test_tiny_dialogue_min_size_clamped(self) -> None:
        page = PageData(image="small.jpg", width=100, height=100)
        result = {
            "new": [
                {
                    "text": "はい",
                    "bbox": [500, 500, 500.5, 500.5],
                    "confidence": 0.9,
                    "kind": "dialogue",
                }
            ]
        }
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(summary["added"], 1)
        block = page.blocks[0]
        width = block.bbox[2] - block.bbox[0]
        height = block.bbox[3] - block.bbox[1]
        self.assertGreaterEqual(width, 12)
        self.assertGreaterEqual(height, 12)

    def test_new_low_confidence_filtered(self) -> None:
        page = make_page()
        result = {
            "new": [
                {
                    "text": "おはよう",
                    "bbox": [600, 600, 700, 700],
                    "confidence": 0.3,
                    "kind": "dialogue",
                }
            ]
        }
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(summary["added"], 0)
        self.assertEqual(summary["filtered"], 1)

    def test_duplicate_new_text_kept_once(self) -> None:
        page = make_page()
        result = {
            "new": [
                {
                    "text": "ぷちゅ",
                    "bbox": [600, 600, 660, 740],
                    "confidence": 0.8,
                    "kind": "dialogue",
                },
                {
                    "text": "ぷちゅ",
                    "bbox": [100, 600, 160, 740],
                    "confidence": 0.8,
                    "kind": "dialogue",
                },
            ]
        }
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(summary["added"], 1)
        self.assertEqual(summary["duplicate"], 1)

    def test_duplicate_new_block_skipped(self) -> None:
        page = make_page()
        result = {
            "new": [
                {"text": "ドン", "bbox": [110, 110, 190, 290], "confidence": 0.9},
            ]
        }
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(summary["duplicate"], 1)
        self.assertEqual(len(page.blocks), 2)

    def test_invalid_bbox_skipped(self) -> None:
        page = make_page()
        result = {
            "new": [
                {"text": "ドン", "bbox": [2000, -100, 2100, 0], "confidence": 0.9},
                {"text": "ドン", "bbox": ["a", 1, 2, 3], "confidence": 0.9},
            ]
        }
        summary = merge_vision_result(
            page,
            result,
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(summary["added"], 0)
        self.assertEqual(summary["invalid"], 2)

    def test_order_recomputed(self) -> None:
        page = make_page()
        for index, block in enumerate(page.blocks):
            block.order = 99 - index
        merge_vision_result(
            page,
            {"blocks": []},
            model="deepseek-flash",
            prompt_version=1,
            thinking_level="off",
        )
        self.assertEqual(sorted(block.order for block in page.blocks), [0, 1])


class SignatureTests(unittest.TestCase):
    def test_signature_stable_and_sensitive(self) -> None:
        page = make_page()
        kwargs = dict(model="deepseek-flash", prompt_version=1, thinking_level="off")
        first = compute_vision_signature("missing.jpg", page, **kwargs)
        second = compute_vision_signature("missing.jpg", page, **kwargs)
        self.assertEqual(first, second)

        page.blocks[0].text = " changed"
        changed_text = compute_vision_signature("missing.jpg", page, **kwargs)
        self.assertNotEqual(first, changed_text)

        page = make_page()
        page.blocks[0].bbox = [1, 2, 3, 4]
        changed_bbox = compute_vision_signature("missing.jpg", page, **kwargs)
        self.assertNotEqual(first, changed_bbox)

        page = make_page()
        self.assertNotEqual(
            first,
            compute_vision_signature(
                "missing.jpg", page, model="other", prompt_version=1, thinking_level="off"
            ),
        )
        self.assertNotEqual(
            first,
            compute_vision_signature(
                "missing.jpg", page, model="deepseek-flash", prompt_version=2, thinking_level="off"
            ),
        )
        self.assertNotEqual(
            first,
            compute_vision_signature(
                "missing.jpg", page, model="deepseek-flash", prompt_version=1, thinking_level="low"
            ),
        )


if __name__ == "__main__":
    unittest.main()
