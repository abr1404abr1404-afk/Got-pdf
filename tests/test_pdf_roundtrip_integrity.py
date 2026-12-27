import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "e2e"))
from verify_pdf_roundtrip_integrity import inspect  # noqa: E402


class PdfRoundTripIntegrityTests(unittest.TestCase):
    expected = "Edited target phrase"

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="got-pdf-roundtrip-")
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.source = self.root / "source.pdf"
        self.output = self.root / "output.pdf"
        document = pymupdf.open()
        page = document.new_page(width=612, height=792)
        page.insert_text((72, 72), "Original target text", fontname="helv", fontsize=12)
        document.save(self.source)
        document.close()
        document = pymupdf.open(self.source)
        document[0].insert_text((72, 72), self.expected, fontname="helv", fontsize=12)
        document.save(self.output)
        document.close()

    def test_accepts_searchable_edit_with_preserved_geometry_and_pixels(self):
        result = inspect(self.source, self.output, self.expected)
        self.assertEqual(result["result"], "pass")
        self.assertTrue(result["expected_text_searchable"])
        self.assertTrue(result["page_geometry_preserved"])
        self.assertEqual(result["outside_changed_pixel_ratio"], 0.0)
        self.assertGreater(result["changed_pixels_inside_edit_region"], 2)

    def test_uses_full_pdfium_phrase_if_pymupdf_extraction_order_disagrees(self):
        with patch("verify_pdf_roundtrip_integrity._pymupdf_contains_expected", return_value=False):
            result = inspect(self.source, self.output, self.expected)
        self.assertEqual(result["result"], "pass")
        self.assertEqual(result["text_search_engine"], "pdfium")
        self.assertEqual(result["edit_bounds_engine"], "pdfium")
        self.assertGreater(result["changed_pixels_inside_edit_region"], 2)

    def test_pdfium_fallback_still_rejects_rendered_changes_outside_edit_region(self):
        changed_output = self.root / "pdfium-fallback-outside.pdf"
        document = pymupdf.open(self.output)
        document[0].insert_text((72, 240), "Unintended outside text", fontname="helv", fontsize=12)
        document.save(changed_output)
        document.close()
        with patch("verify_pdf_roundtrip_integrity._pymupdf_contains_expected", return_value=False):
            with self.assertRaisesRegex(ValueError, "outside the edited paragraph"):
                inspect(self.source, changed_output, self.expected)

    def test_rejects_partial_phrase_even_when_pymupdf_search_is_unavailable(self):
        with patch("verify_pdf_roundtrip_integrity._pymupdf_contains_expected", return_value=False):
            with self.assertRaisesRegex(ValueError, "not searchable"):
                inspect(self.source, self.output, self.expected + " missing")

    def test_rejects_searchable_but_invisible_text(self):
        invisible_output = self.root / "invisible-text.pdf"
        document = pymupdf.open(self.source)
        document[0].insert_text(
            (72, 72), self.expected, fontname="helv", fontsize=12, render_mode=3
        )
        document.save(invisible_output)
        document.close()
        with self.assertRaisesRegex(ValueError, "no verified visible change"):
            inspect(self.source, invisible_output, self.expected)

    def test_rejects_rendered_content_outside_the_edited_paragraph(self):
        changed_output = self.root / "changed-outside.pdf"
        document = pymupdf.open(self.output)
        document[0].insert_text((72, 240), "Unintended outside text", fontname="helv", fontsize=12)
        document.save(changed_output)
        document.close()
        with self.assertRaisesRegex(ValueError, "outside the edited paragraph"):
            inspect(self.source, changed_output, self.expected)

    def test_rejects_changed_page_count(self):
        changed_output = self.root / "changed-page-count.pdf"
        document = pymupdf.open(self.output)
        document.new_page(width=612, height=792)
        document.save(changed_output)
        document.close()
        with self.assertRaisesRegex(ValueError, "Page count changed"):
            inspect(self.source, changed_output, self.expected)


if __name__ == "__main__":
    unittest.main()
