"""Round-trip tests for the experimental PDF table cell writer."""
import os
from pathlib import Path
import unittest

import fitz

from pdf_table_writer import TableCellWriteError, replace_existing_table_cell_text


def arabic_font_path():
    candidates = (
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    )
    return next((path for path in candidates if os.path.isfile(path)), None)


class PdfTableWriterTests(unittest.TestCase):
    def setUp(self):
        self.font_path = arabic_font_path()
        if not self.font_path:
            self.skipTest("No local Arabic-capable test font is installed.")

    def make_pdf(self):
        document = fitz.open()
        page = document.new_page(width=400, height=240)
        for x in (40, 200, 360):
            page.draw_line((x, 40), (x, 180), color=(0, 0, 0), width=1)
        for y in (40, 110, 180):
            page.draw_line((40, y), (360, y), color=(0, 0, 0), width=1)

        font_name = "TestArabicFont"
        archive = fitz.Archive(os.path.dirname(self.font_path))
        css = (
            f"@font-face {{ font-family: {font_name}; "
            f"src: url('{Path(self.font_path).name}'); }}"
            f"p {{ font-family: {font_name}; font-size: 12pt; margin: 0; }}"
        )
        page.insert_htmlbox(
            fitz.Rect(205, 45, 355, 105),
            '<p dir="rtl">القيمة القديمة</p>',
            css=css,
            archive=archive,
        )
        page.insert_text((45, 215), "Outside stays unchanged", fontsize=10)
        payload = document.tobytes()
        document.close()
        return payload

    def test_arabic_cell_round_trip_preserves_outside_text_and_grid(self):
        source = self.make_pdf()
        before = fitz.open(stream=source, filetype="pdf")
        before_drawing_rects = [
            tuple(round(value, 2) for value in drawing["rect"])
            for drawing in before[0].get_drawings()
        ]
        before.close()

        result = replace_existing_table_cell_text(
            source,
            page_number=0,
            cell_bbox=(200, 40, 360, 110),
            replacement_text="القيمة الجديدة ١٢٣",
            font_path=self.font_path,
            confirm_layout=True,
        )
        self.assertNotEqual(result["pdf_bytes"], source)
        self.assertFalse(result["source_modified"])
        self.assertTrue(result["review_required"])

        after = fitz.open(stream=result["pdf_bytes"], filetype="pdf")
        try:
            page = after[0]
            self.assertIn("Outside stays unchanged", page.get_text())
            # HTML text insertion may itself be represented as an additional
            # vector path by PyMuPDF. Verify that every original drawing
            # (including all table rules) survives instead of requiring an
            # unchanged total drawing count.
            after_drawing_rects = [
                tuple(round(value, 2) for value in drawing["rect"])
                for drawing in page.get_drawings()
            ]
            for original_rect in before_drawing_rects:
                self.assertTrue(
                    any(
                        all(abs(a - b) <= 0.02 for a, b in zip(original_rect, candidate))
                        for candidate in after_drawing_rects
                    ),
                    f"Original vector drawing was not preserved: {original_rect}",
                )
            target_spans = [
                span
                for block in page.get_text("dict")["blocks"]
                for line in block.get("lines", [])
                for span in line.get("spans", [])
                if fitz.Rect(span["bbox"]).intersects(fitz.Rect(202, 42, 358, 108))
            ]
            self.assertTrue(target_spans)
            self.assertTrue(any(span["text"].strip() for span in target_spans))
        finally:
            after.close()

    def test_confirmation_is_required(self):
        with self.assertRaises(TableCellWriteError):
            replace_existing_table_cell_text(
                self.make_pdf(),
                page_number=0,
                cell_bbox=(200, 40, 360, 110),
                replacement_text="قيمة جديدة",
                font_path=self.font_path,
            )

    def test_unbordered_text_strategy_is_review_only(self):
        with self.assertRaises(TableCellWriteError):
            replace_existing_table_cell_text(
                self.make_pdf(),
                page_number=0,
                cell_bbox=(200, 40, 360, 110),
                replacement_text="قيمة جديدة",
                font_path=self.font_path,
                source_strategy="text",
                confirm_layout=True,
            )

    def test_mixed_arabic_latin_text_is_rejected(self):
        with self.assertRaises(TableCellWriteError):
            replace_existing_table_cell_text(
                self.make_pdf(),
                page_number=0,
                cell_bbox=(200, 40, 360, 110),
                replacement_text="قيمة Value",
                font_path=self.font_path,
                confirm_layout=True,
            )

    def test_original_input_bytes_are_not_modified(self):
        source = self.make_pdf()
        original = bytes(source)
        replace_existing_table_cell_text(
            source,
            page_number=0,
            cell_bbox=(200, 40, 360, 110),
            replacement_text="قيمة بديلة",
            font_path=self.font_path,
            confirm_layout=True,
        )
        self.assertEqual(source, original)


if __name__ == "__main__":
    unittest.main()
