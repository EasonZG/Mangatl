from __future__ import annotations

import unittest

from core.ranges import parse_page_ranges


class RangeParseTests(unittest.TestCase):
    def test_single_and_ranges(self) -> None:
        self.assertEqual(parse_page_ranges("1-5, 8, 10-12", 20), [0, 1, 2, 3, 4, 7, 9, 10, 11])
        self.assertEqual(parse_page_ranges("3", 5), [2])
        self.assertEqual(parse_page_ranges("1-3", 3), [0, 1, 2])

    def test_full_width(self) -> None:
        self.assertEqual(parse_page_ranges("１－５，８", 10), [0, 1, 2, 3, 4, 7])
        self.assertEqual(parse_page_ranges("２、４、６", 6), [1, 3, 5])

    def test_spaces_and_separators(self) -> None:
        self.assertEqual(parse_page_ranges("1 3 5", 6), [0, 2, 4])
        self.assertEqual(parse_page_ranges(" 1 , 2 ; 4 ", 5), [0, 1, 3])

    def test_all(self) -> None:
        self.assertEqual(parse_page_ranges("全部", 4), [0, 1, 2, 3])
        self.assertEqual(parse_page_ranges("all", 3), [0, 1, 2])

    def test_reverse_range_normalized(self) -> None:
        self.assertEqual(parse_page_ranges("5-3", 10), [2, 3, 4])

    def test_deduplicate_and_sort(self) -> None:
        self.assertEqual(parse_page_ranges("3, 1, 3, 1-2", 5), [0, 1, 2])

    def test_errors(self) -> None:
        for text in ["", "0", "9", "3-9", "abc", "-1", "1--2"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_page_ranges(text, 5)
        with self.assertRaises(ValueError):
            parse_page_ranges("1", 0)


if __name__ == "__main__":
    unittest.main()
