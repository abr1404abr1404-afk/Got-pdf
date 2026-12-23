"""Document-level outline and metadata preservation tests."""
import unittest

import pymupdf

from pdf_integrity import inspect_pdf_structure, validate_pdf_preservation


def make_pdf(*, title="Original title", toc=None):
    document = pymupdf.open()
    page = document.new_page(width=300, height=400)
    page.insert_text((30, 60), "Stable page content")
    document.set_metadata({"title": title, "author": "Test author"})
    if toc is not None:
        document.set_toc(toc)
    payload = document.tobytes()
    document.close()
    return payload


class PdfIntegrityDocumentCatalogTests(unittest.TestCase):
    def test_inventory_hashes_document_catalogs_without_returning_values(self):
        report = inspect_pdf_structure(make_pdf(title="Private metadata title"))
        self.assertTrue(report["metadata_present"])
        self.assertEqual(len(report["metadata_sha256"]), 64)
        self.assertEqual(report["toc_entries"], 0)
        self.assertEqual(len(report["toc_sha256"]), 64)
        self.assertNotIn("Private metadata title", repr(report))
        self.assertNotIn("Test author", repr(report))

    def test_metadata_change_is_a_structural_violation(self):
        result = validate_pdf_preservation(
            make_pdf(title="Title A"), make_pdf(title="Title B")
        )
        self.assertFalse(result["valid"])
        self.assertIn("metadata", {item["category"] for item in result["violations"]})
        allowed = validate_pdf_preservation(
            make_pdf(title="Title A"), make_pdf(title="Title B"), allow={"metadata"}
        )
        self.assertTrue(allowed["valid"])

    def test_outline_change_is_a_structural_violation(self):
        before = make_pdf()
        after = make_pdf(toc=[[1, "Chapter 1", 1]])
        result = validate_pdf_preservation(before, after)
        self.assertFalse(result["valid"])
        self.assertIn("toc", {item["category"] for item in result["violations"]})
        self.assertTrue(
            validate_pdf_preservation(before, after, allow={"toc"})["valid"]
        )

    def test_unknown_document_catalog_allowance_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown preservation"):
            validate_pdf_preservation(make_pdf(), make_pdf(), allow={"bookmarks"})


if __name__ == "__main__":
    unittest.main()
