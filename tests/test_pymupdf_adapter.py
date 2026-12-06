"""Integration tests for the read-only PyMuPDF document adapter."""
import unittest

import pymupdf

from pymupdf_adapter import inspect_pdf_to_snapshot


def make_pdf():
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=400)
    page.insert_text((30, 50), "Alfalqi PDF engine model", fontsize=12)
    page.insert_text((30, 90), "Second line for stable object mapping", fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


class PyMuPDFAdapterTests(unittest.TestCase):
    def test_imports_pages_and_text_without_mutating_source(self):
        source = make_pdf()
        original = bytes(source)
        snapshot = inspect_pdf_to_snapshot(source)
        self.assertEqual(bytes(source), original)
        self.assertEqual(len(snapshot.pages), 1)
        self.assertEqual(snapshot.pages[0].width, 300)
        self.assertEqual(snapshot.pages[0].height, 400)
        self.assertGreaterEqual(len(snapshot.objects), 2)
        extracted = " ".join(item.text or "" for item in snapshot.objects)
        self.assertIn("Alfalqi PDF engine model", extracted)
        self.assertTrue(all(item.kind == "text" for item in snapshot.objects))
        self.assertTrue(all(not item.editable for item in snapshot.objects))
        self.assertEqual(snapshot.metadata["import_mode"], "read_only_native_text")

    def test_identity_is_stable_for_same_source(self):
        source = make_pdf()
        first = inspect_pdf_to_snapshot(source)
        second = inspect_pdf_to_snapshot(source)
        self.assertEqual(first.document_id, second.document_id)
        self.assertEqual(
            [item.object_id for item in first.objects],
            [item.object_id for item in second.objects],
        )

    def test_rejects_non_pdf_empty_and_invalid_page_limits(self):
        for payload in (b"", b"not a PDF"):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                inspect_pdf_to_snapshot(payload)
        with self.assertRaises(ValueError):
            inspect_pdf_to_snapshot(make_pdf(), max_pages=0)

    def test_rejects_encrypted_pdf_and_page_limit(self):
        doc = pymupdf.open()
        doc.new_page()
        encrypted = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user")
        doc.close()
        with self.assertRaisesRegex(ValueError, "unlocked"):
            inspect_pdf_to_snapshot(encrypted)
        with self.assertRaisesRegex(ValueError, "inspection limit"):
            inspect_pdf_to_snapshot(make_pdf(), max_pages=1) if False else self._too_many_pages()

    def _too_many_pages(self):
        doc = pymupdf.open()
        doc.new_page()
        doc.new_page()
        data = doc.tobytes()
        doc.close()
        return inspect_pdf_to_snapshot(data, max_pages=1)


if __name__ == "__main__":
    unittest.main()
