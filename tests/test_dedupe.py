from __future__ import annotations

import unittest
from unittest import mock

from core import config
from core.types import PageData, TextBlock
from core.vision import dedupe_existing_blocks


def make_page(blocks: list[TextBlock]) -> PageData:
    return PageData(image="page.jpg", width=1000, height=1000, blocks=blocks)


def make_block(
    block_id: str,
    bbox: list[int],
    text: str = "",
    translation: str = "",
    manual: bool = False,
    hidden: bool = False,
) -> TextBlock:
    return TextBlock(
        id=block_id,
        bbox=bbox,
        text=text,
        translation=translation,
        manual=manual,
        hidden=hidden,
    )


class DedupeExistingBlockTests(unittest.TestCase):
    def test_identical_text_high_iou_removed(self) -> None:
        page = make_page(
            [
                make_block("b00", [100, 100, 300, 300], "こんにちは", "你好"),
                make_block("b01", [110, 110, 305, 305], "こんにちは"),
            ]
        )
        summary = dedupe_existing_blocks(page)
        self.assertEqual(summary["removed"], 1)
        self.assertEqual(summary["removed_ids"], ["b01"])
        self.assertEqual(len(page.blocks), 1)
        self.assertEqual(page.blocks[0].id, "b00")
        self.assertEqual(page.blocks[0].translation, "你好")
        self.assertEqual(page.blocks[0].order, 0)

    def test_empty_duplicate_removed(self) -> None:
        page = make_page(
            [
                make_block("b00", [100, 100, 300, 300], "こんにちは"),
                make_block("b01", [105, 105, 295, 295], ""),
            ]
        )
        summary = dedupe_existing_blocks(page)
        self.assertEqual(summary["removed"], 1)
        self.assertEqual(page.blocks[0].id, "b00")
        self.assertEqual(page.blocks[0].text, "こんにちは")

    def test_different_text_kept(self) -> None:
        page = make_page(
            [
                make_block("b00", [100, 100, 300, 300], "こんにちは"),
                make_block("b01", [105, 105, 295, 295], "さようなら"),
            ]
        )
        summary = dedupe_existing_blocks(page)
        self.assertEqual(summary["removed"], 0)
        self.assertEqual(len(page.blocks), 2)

    def test_low_iou_kept(self) -> None:
        page = make_page(
            [
                make_block("b00", [100, 100, 200, 200], "こんにちは"),
                make_block("b01", [300, 300, 400, 400], "こんにちは"),
            ]
        )
        summary = dedupe_existing_blocks(page)
        self.assertEqual(summary["removed"], 0)
        self.assertEqual(len(page.blocks), 2)

    def test_both_manual_kept(self) -> None:
        page = make_page(
            [
                make_block(
                    "b00", [100, 100, 300, 300], "こんにちは", manual=True
                ),
                make_block(
                    "b01", [105, 105, 295, 295], "こんにちは", manual=True
                ),
            ]
        )
        summary = dedupe_existing_blocks(page)
        self.assertEqual(summary["removed"], 0)
        self.assertEqual(len(page.blocks), 2)

    def test_manual_priority_and_translation_copied(self) -> None:
        page = make_page(
            [
                make_block(
                    "b00", [100, 100, 300, 300], "こんにちは", manual=True
                ),
                make_block("b01", [105, 105, 295, 295], "こんにちは", "你好"),
            ]
        )
        summary = dedupe_existing_blocks(page)
        self.assertEqual(summary["removed"], 1)
        self.assertEqual(page.blocks[0].id, "b00")
        self.assertTrue(page.blocks[0].manual)
        self.assertEqual(page.blocks[0].translation, "你好")

    def test_empty_winner_gains_text(self) -> None:
        page = make_page(
            [
                make_block("b00", [100, 100, 300, 300], "", "已有译文"),
                make_block("b01", [105, 105, 295, 295], "こんにちは"),
            ]
        )
        summary = dedupe_existing_blocks(page)
        self.assertEqual(summary["removed"], 1)
        self.assertEqual(page.blocks[0].text, "こんにちは")
        self.assertEqual(page.blocks[0].translation, "已有译文")
        self.assertEqual(summary["merged_ids"], ["b00"])

    def test_hidden_block_untouched(self) -> None:
        page = make_page(
            [
                make_block("b00", [100, 100, 300, 300], "こんにちは"),
                make_block("b01", [105, 105, 295, 295], "こんにちは", hidden=True),
            ]
        )
        summary = dedupe_existing_blocks(page)
        self.assertEqual(summary["removed"], 0)
        self.assertEqual(len(page.blocks), 2)

    def test_disabled_by_config(self) -> None:
        page = make_page(
            [
                make_block("b00", [100, 100, 300, 300], "こんにちは"),
                make_block("b01", [105, 105, 295, 295], "こんにちは"),
            ]
        )
        with mock.patch.object(config, "VISION_DEDUPE_EXISTING_BLOCKS", False):
            summary = dedupe_existing_blocks(page)
        self.assertEqual(summary["removed"], 0)
        self.assertEqual(len(page.blocks), 2)


if __name__ == "__main__":
    unittest.main()
