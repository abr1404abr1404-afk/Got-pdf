"""Synthetic PDF tests for vector table structure extraction."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import pymupdf

from pdf_table_detection import extract_page_tables


class PdfTableDetectionTests(unittest.TestCase):
    def test_extracts_bordered_table_grid_and_cell_geometry(self):
        doc = pymupdf.open()
        page = doc.new_page(width=420, height=300)
        xs = [40, 180, 320]
        ys = [50, 95, 140, 185]
        for x in xs:
            page.draw_line((x, ys[0]), (x, ys[-1]), color=(0, 0, 0), width=0.8)
        for y in ys:
            page.draw_line((xs[0], y), (xs[-1], y), color=(0, 0, 0), width=0.8)
        for row_index, row in enumerate((("Name", "Value"), ("Ahmed", "123"), ("Sara", "456"))):
            for col_index, value in enumerate(row):
                page.insert_text((xs[col_index] + 8, ys[row_index] + 28), value, fontsize=11)
        try:
            tables = extract_page_tables(page)
        finally:
            doc.close()
        self.assertEqual(len(tables), 1)
        table = tables[0]
        self.assertEqual((table["row_count"], table["column_count"]), (3, 2))
        self.assertEqual(len(table["rows"]), 3)
        self.assertEqual(len(table["rows"][0]), 2)
        self.assertTrue(all(cell["bbox"] is not None for row in table["rows"] for cell in row))
        self.assertTrue(table["review_required"])
        self.assertFalse(table["editable"])

    def test_preserves_arabic_cell_text_and_marks_missing_cell_geometry(self):
        table = SimpleNamespace(
            row_count=2,
            col_count=2,
            bbox=(10, 20, 210, 120),
            cells=[(10, 20, 110, 70), None, (10, 70, 110, 120), (110, 70, 210, 120)],
            extract=lambda: [["الاسم", "القيمة"], ["أحمد", "١٢٣"]],
        )
        page = SimpleNamespace(find_tables=Mock(return_value=SimpleNamespace(tables=[table])))
        result = extract_page_tables(page)
        self.assertEqual(result[0]["rows"][0][0]["text"], "الاسم")
        self.assertEqual(result[0]["rows"][1][1]["text"], "١٢٣")
        self.assertIsNone(result[0]["rows"][0][1]["bbox"])
        self.assertTrue(result[0]["review_required"])
        page.find_tables.assert_called_once_with(strategy="lines")

    def test_invalid_strategy_is_rejected(self):
        doc = pymupdf.open()
        try:
            page = doc.new_page()
            with self.assertRaisesRegex(ValueError, "strategy"):
                extract_page_tables(page, strategy="magic")
        finally:
            doc.close()

    def test_page_without_table_returns_empty_list(self):
        doc = pymupdf.open()
        try:
            page = doc.new_page()
            page.insert_text((40, 50), "This is ordinary paragraph text.")
            self.assertEqual(extract_page_tables(page), [])
        finally:
            doc.close()

    def test_rejects_oversized_and_malformed_table_grids(self):
        oversized = SimpleNamespace(
            row_count=101, col_count=100, bbox=(0, 0, 200, 200),
            cells=[], extract=lambda: [],
        )
        malformed = SimpleNamespace(
            row_count=2, col_count=2, bbox=(0, 0, 200, 100),
            cells=[(0, 0, 100, 50)] * 4,
            extract=lambda: [["one"], ["two", "three"]],
        )
        page = SimpleNamespace(find_tables=Mock(return_value=SimpleNamespace(tables=[oversized, malformed])))
        self.assertEqual(extract_page_tables(page), [])


    def test_text_strategy_uses_alignment_inference_and_marks_review(self):
        table = SimpleNamespace(
            row_count=2,
            col_count=2,
            bbox=(10, 20, 210, 120),
            cells=[(10, 20, 110, 70), (110, 20, 210, 70),
                   (10, 70, 110, 120), (110, 70, 210, 120)],
            extract=lambda: [["العنصر", "القيمة"], ["أ", "١٢٣"]],
        )
        page = SimpleNamespace(find_tables=Mock(return_value=SimpleNamespace(tables=[table])))

        result = extract_page_tables(page, strategy="text")

        page.find_tables.assert_called_once_with(strategy="text")
        self.assertEqual(result[0]["strategy"], "text")
        self.assertEqual(result[0]["rows"][1][1]["text"], "١٢٣")
        self.assertTrue(result[0]["review_required"])
        self.assertFalse(result[0]["editable"])


if __name__ == "__main__":
    unittest.main()
