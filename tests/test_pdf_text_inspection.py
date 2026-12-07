"""Integration tests for the high-level read-only PDF text inspection API."""
import unittest
from hashlib import sha256

import pymupdf

from pdf_text_inspection import inspect_pdf_text


def make_text_pdf():
    document = pymupdf.open()
    page = document.new_page(width=320, height=420)
    page.insert_text((24, 48), "Alfalqi native text inspection", fontsize=12)
    page.insert_text((24, 65), "A second line in the same paragraph", fontsize=12)
    page.insert_text((220, 48), "Separate column", fontsize=12)
    source = document.tobytes()
    document.close()
    return source


class PDFTextInspectionTests(unittest.TestCase):
    def test_composes_snapshot_and_paragraph_model_without_mutating_source(self):
        source = make_text_pdf()
        original = bytes(source)

        result = inspect_pdf_text(source)

        self.assertEqual(bytes(source), original)
        self.assertEqual(result.snapshot.source_sha256, sha256(original).hexdigest())
        self.assertEqual(len(result.snapshot.pages), 1)
        self.assertEqual(len(result.paragraphs), 2)
        all_text = "\\n".join(item.text for item in result.paragraphs)
        self.assertIn("Alfalqi native text inspection", all_text)
        self.assertIn("Separate column", all_text)
        self.assertTrue(all(not item.editable for item in result.paragraphs))
        self.assertTrue(all(item.read_only_reason for item in result.paragraphs))

    def test_page_filter_returns_only_requested_page_paragraphs(self):
        result = inspect_pdf_text(make_text_pdf())
        page_id = result.snapshot.pages[0].page_id
        self.assertEqual(result.paragraphs_on_page(page_id), result.paragraphs)

    def test_unknown_page_is_rejected(self):
        result = inspect_pdf_text(make_text_pdf())
        with self.assertRaises(KeyError):
            result.paragraphs_on_page("00000000-0000-0000-0000-000000000000")

    def test_invalid_paragraph_tolerance_is_rejected(self):
        with self.assertRaises(ValueError):
            inspect_pdf_text(make_text_pdf(), paragraph_gap_em=-1)


if __name__ == "__main__":
    unittest.main()
