"""Tests for read-only PDF structural preservation validation."""
import unittest
import pymupdf
from pdf_integrity import inspect_pdf_structure, validate_pdf_preservation

def make_pdf(text="Original", rotation=0, size=(595, 842), with_link=False):
    doc = pymupdf.open()
    page = doc.new_page(width=size[0], height=size[1])
    page.insert_text((72, 90), text)
    if with_link:
        page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 100, 180, 120),
                          "uri": "https://example.com"})
    if rotation:
        page.set_rotation(rotation)
    data = doc.tobytes()
    doc.close()
    return data

class PdfIntegrityTests(unittest.TestCase):
    def test_inventory_does_not_expose_extracted_text(self):
        report = inspect_pdf_structure(make_pdf("Secret sample text"))
        self.assertEqual(report["page_count"], 1)
        self.assertEqual(report["pages"][0]["text_chars"], len("Secret sample text\n"))
        self.assertNotIn("Secret sample text", repr(report))

    def test_text_change_is_informational_not_a_structural_violation(self):
        result = validate_pdf_preservation(make_pdf("Before"), make_pdf("After"))
        self.assertTrue(result["valid"])
        self.assertEqual(len(result["text_changes"]), 1)
        self.assertEqual(result["violations"], [])

    def test_geometry_change_fails_closed_unless_allowed(self):
        result = validate_pdf_preservation(make_pdf(size=(595, 842)), make_pdf(size=(612, 792)))
        self.assertFalse(result["valid"])
        self.assertEqual(result["violations"][0]["category"], "geometry")
        self.assertTrue(validate_pdf_preservation(
            make_pdf(size=(595, 842)), make_pdf(size=(612, 792)), allow={"geometry"})["valid"])

    def test_rotation_change_is_detected(self):
        result = validate_pdf_preservation(make_pdf(), make_pdf(rotation=90))
        self.assertFalse(result["valid"])
        self.assertIn("rotation", {x["category"] for x in result["violations"]})

    def test_link_removal_is_detected(self):
        result = validate_pdf_preservation(make_pdf(with_link=True), make_pdf())
        self.assertFalse(result["valid"])
        self.assertIn("links", {x["category"] for x in result["violations"]})

    def test_page_count_change_requires_explicit_allowance(self):
        one = make_pdf()
        doc = pymupdf.open()
        doc.new_page()
        two = doc.tobytes()
        doc.close()
        result = validate_pdf_preservation(one, two)
        self.assertFalse(result["valid"])
        self.assertIn("page_count", {x["category"] for x in result["violations"]})
        self.assertTrue(validate_pdf_preservation(one, two, allow={"page_count"})["valid"])

    def test_unknown_allow_category_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown preservation"):
            validate_pdf_preservation(make_pdf(), make_pdf(), allow={"text"})

    def test_invalid_and_oversized_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            inspect_pdf_structure(b"")
        with self.assertRaises(ValueError):
            inspect_pdf_structure(b"not a pdf")
        with self.assertRaises(ValueError):
            inspect_pdf_structure(b"x" * (50 * 1024 * 1024 + 1))

if __name__ == "__main__":
    unittest.main()
