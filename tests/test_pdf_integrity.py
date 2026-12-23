"""Tests for read-only PDF structural preservation validation."""
import unittest
import pymupdf
from pdf_integrity import inspect_pdf_structure, validate_pdf_preservation

def make_pdf(text="Original", rotation=0, size=(595, 842), with_link=False, pages=1):
    doc = pymupdf.open()
    page = doc.new_page(width=size[0], height=size[1])
    page.insert_text((72, 90), text)
    if with_link:
        page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 100, 180, 120),
                          "uri": "https://example.com"})
    if rotation:
        page.set_rotation(rotation)
    for _ in range(pages - 1):
        doc.new_page(width=size[0], height=size[1])
    data = doc.tobytes()
    doc.close()
    return data

class PdfIntegrityTests(unittest.TestCase):
    def test_inventory_does_not_expose_extracted_text(self):
        report = inspect_pdf_structure(make_pdf("Secret sample text"))
        self.assertEqual(report["page_count"], 1)
        self.assertGreater(report["pages"][0]["text_chars"], 0)
        self.assertNotIn("Secret sample text", repr(report))

    def test_text_change_is_informational_not_a_structural_violation(self):
        result = validate_pdf_preservation(make_pdf("Before"), make_pdf("After"))
        self.assertTrue(result["valid"])
        self.assertEqual(len(result["text_changes"]), 1)
        self.assertEqual(result["violations"], [])

    def test_geometry_change_fails_closed_unless_allowed(self):
        result = validate_pdf_preservation(make_pdf(size=(595, 842)), make_pdf(size=(612, 792)))
        self.assertFalse(result["valid"])
        self.assertIn("geometry", {x["category"] for x in result["violations"]})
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
        one, two = make_pdf(), make_pdf(pages=2)
        result = validate_pdf_preservation(one, two)
        self.assertFalse(result["valid"])
        self.assertIn("page_count", {x["category"] for x in result["violations"]})
        self.assertTrue(validate_pdf_preservation(one, two, allow={"page_count"})["valid"])

    def test_page_scoped_allowance_does_not_hide_changes_on_other_pages(self):
        def image_pdf(remove_second=False):
            doc = pymupdf.open()
            for index in range(2):
                page = doc.new_page(width=200, height=200)
                pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), 0)
                pix.clear_with(0xCC3333)
                page.insert_image(pymupdf.Rect(20, 20, 80, 80), pixmap=pix)
                if remove_second and index == 1:
                    page.add_redact_annot(pymupdf.Rect(10, 10, 90, 90), fill=False)
                    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE)
            payload = doc.tobytes()
            doc.close()
            return payload

        before = image_pdf()
        after = image_pdf(remove_second=True)
        result = validate_pdf_preservation(before, after, allow_pages={"images": {2}})
        self.assertTrue(result["valid"], result["violations"])
        self.assertIn(2, result["allowed_pages"]["images"])

    def test_page_scoped_allowance_rejects_changes_on_unlisted_page(self):
        def image_pdf(remove_first=False, remove_second=False):
            doc = pymupdf.open()
            for index in range(2):
                page = doc.new_page(width=200, height=200)
                pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), 0)
                pix.clear_with(0xCC3333)
                page.insert_image(pymupdf.Rect(20, 20, 80, 80), pixmap=pix)
                if (index == 0 and remove_first) or (index == 1 and remove_second):
                    page.add_redact_annot(pymupdf.Rect(10, 10, 90, 90), fill=False)
                    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE)
            payload = doc.tobytes()
            doc.close()
            return payload

        result = validate_pdf_preservation(
            image_pdf(), image_pdf(remove_first=True, remove_second=True),
            allow_pages={"images": {2}},
        )
        self.assertFalse(result["valid"])
        self.assertIn(("images", 1), {
            (item["category"], item["page"]) for item in result["violations"]
        })

    def test_inventory_hashes_sensitive_links_and_annotation_contents(self):
        document = pymupdf.open()
        page = document.new_page(width=300, height=400)
        page.insert_link({
            "kind": pymupdf.LINK_URI,
            "from": pymupdf.Rect(20, 70, 180, 95),
            "uri": "https://private.example/account/reference",
        })
        page.add_text_annot((40, 120), "Private annotation content")
        payload = document.tobytes()
        document.close()

        report = inspect_pdf_structure(payload)
        serialized = repr(report)
        self.assertNotIn("private.example", serialized)
        self.assertNotIn("Private annotation content", serialized)
        self.assertEqual(report["pages"][0]["links"]["count"], 1)
        self.assertEqual(report["pages"][0]["annotations"]["count"], 1)
        self.assertEqual(len(report["pages"][0]["links"]["sha256"]), 64)
        self.assertEqual(len(report["pages"][0]["annotations"]["sha256"]), 64)

    def test_invalid_page_allowance_is_rejected(self):
        for invalid_page in (0, True, -1):
            with self.subTest(page=invalid_page):
                with self.assertRaisesRegex(ValueError, "positive 1-based"):
                    validate_pdf_preservation(
                        make_pdf(), make_pdf(), allow_pages={"images": {invalid_page}}
                    )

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
