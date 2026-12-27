"""Round-trip tests for the experimental PDF table cell writer."""
import os
from pathlib import Path
import unittest

import fitz

from pdf_table_writer import (\n    TableCellWriteError,\n    _verify_pixels_outside_cell,\n    replace_existing_table_cell_text,\n)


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

    def make_pdf(self, painted_cell=False):
        document = fitz.open()
        page = document.new_page(width=400, height=240)
        for x in (40, 200, 360):
            page.draw_line((x, 40), (x, 180), color=(0, 0, 0), width=1)
        for y in (40, 110, 180):
            page.draw_line((40, y), (360, y), color=(0, 0, 0), width=1)
        if painted_cell:
            page.draw_rect(
                fitz.Rect(205, 45, 355, 105),
                color=None,
                fill=(0.96, 0.94, 0.82),
            )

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
            # Compare rendered pixels outside the selected cell, not only
            # extracted text and vector geometry. The replacement must not
            # cause any visible change elsewhere on the page.
            before_doc = fitz.open(stream=source, filetype="pdf")
            try:
                before_pix = before_doc[0].get_pixmap(
                    matrix=fitz.Matrix(1, 1), alpha=False
                )
                after_pix = page.get_pixmap(matrix=fitz.Matrix(1, 1), alpha=False)
                self.assertEqual(
                    (before_pix.width, before_pix.height, before_pix.n),
                    (after_pix.width, after_pix.height, after_pix.n),
                )
                channels = before_pix.n
                x0, y0, x1, y1 = 202, 42, 358, 108
                row_bytes = before_pix.width * channels
                for y in range(before_pix.height):
                    start = y * row_bytes
                    if y < y0 or y >= y1:
                        self.assertEqual(
                            before_pix.samples[start:start + row_bytes],
                            after_pix.samples[start:start + row_bytes],
                            f"Visible pixels changed outside cell on row {y}",
                        )
                    else:
                        left_end = start + x0 * channels
                        right_start = start + x1 * channels
                        self.assertEqual(
                            before_pix.samples[start:left_end],
                            after_pix.samples[start:left_end],
                            f"Visible pixels changed left of cell on row {y}",
                        )
                        self.assertEqual(
                            before_pix.samples[right_start:start + row_bytes],
                            after_pix.samples[right_start:start + row_bytes],
                            f"Visible pixels changed right of cell on row {y}",
                        )
            finally:
                before_doc.close()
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

    def test_pixel_verification_checks_untouched_pages_too(self):
        source_doc = fitz.open()
        first = source_doc.new_page(width=400, height=240)
        first.insert_text((40, 80), "Target page", fontsize=12)
        second = source_doc.new_page(width=400, height=240)
        second.insert_text((40, 80), "Must remain unchanged", fontsize=12)
        source = source_doc.tobytes()
        source_doc.close()

        changed_doc = fitz.open(stream=source, filetype="pdf")
        changed_doc[1].insert_text((40, 120), "Unexpected change", fontsize=12)
        changed = changed_doc.tobytes()
        changed_doc.close()

        with self.assertRaisesRegex(TableCellWriteError, "outside the selected cell"):
            _verify_pixels_outside_cell(
                source, changed, 0, fitz.Rect(20, 20, 180, 100)
            )

    def test_rejects_cell_with_painted_background(self):
        with self.assertRaisesRegex(TableCellWriteError, "Vector artwork"):
            replace_existing_table_cell_text(
                self.make_pdf(painted_cell=True),
                page_number=0,
                cell_bbox=(200, 40, 360, 110),
                replacement_text="قيمة جديدة",
                font_path=self.font_path,
                confirm_layout=True,
            )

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
