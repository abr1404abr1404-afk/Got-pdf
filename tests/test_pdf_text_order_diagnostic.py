import unittest

import pymupdf

from pdf_text_order_diagnostic import diagnose_pdf_text_order


class PdfTextOrderDiagnosticTests(unittest.TestCase):
    @staticmethod
    def _sample_pdf(text="PDF diagnostic"):
        document = pymupdf.open()
        page = document.new_page()
        page.insert_text((72, 72), text, fontname="helv", fontsize=12)
        output = document.tobytes()
        document.close()
        return output

    def test_compares_unicode_without_changing_input(self):
        source = self._sample_pdf()
        result = diagnose_pdf_text_order(source)
        self.assertEqual(result["mode"], "read_only_text_order_diagnostic")
        self.assertFalse(result["pdf_modified"])
        self.assertFalse(result["unicode_normalization_applied"])
        self.assertEqual(result["page_count"], 1)
        page = result["pages"][0]
        self.assertIn("PDF diagnostic", page["pymupdf"]["text"])
        self.assertTrue(page["pymupdf"]["characters"])
        # PyMuPDF includes a trailing line feed here while PDFium does not;
        # keep the discrepancy visible rather than normalizing it away.
        self.assertEqual(page["comparison"]["exact_text_match"], False)
        self.assertEqual(
            page["comparison"]["first_codepoint_difference"],
            {"index": 14, "pymupdf": "U+000A", "pdfium": None},
        )
        self.assertTrue(result["engines"]["pymupdf"]["available"])
        if result["engines"]["pdfium"]["available"]:
            self.assertTrue(page["pdfium"]["characters"])

    def test_rejects_invalid_header_and_page_limit(self):
        with self.assertRaises(ValueError):
            diagnose_pdf_text_order(b"not a PDF")
        with self.assertRaises(ValueError):
            diagnose_pdf_text_order(self._sample_pdf(), max_pages=0)


if __name__ == "__main__":
    unittest.main()
