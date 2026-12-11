"""Conformance tests for the opt-in PDFium native text prototype."""
import importlib
import unittest

from pdf_text_edit_engine_manager import PdfTextEditEngineManager
from pdfium_native_text_adapter import PdfiumNativeTextAdapter


class PdfiumNativeTextAdapterTests(unittest.TestCase):
    def test_adapter_declares_native_edit_but_not_arabic_or_reflow(self):
        adapter = PdfiumNativeTextAdapter()
        self.assertTrue(adapter.capabilities.native_text_edit)
        self.assertFalse(adapter.capabilities.arabic_rtl)
        self.assertFalse(adapter.capabilities.mixed_direction)
        self.assertFalse(adapter.capabilities.paragraph_reflow)
        self.assertFalse(adapter.capabilities.preserves_font_metrics)
        self.assertFalse(adapter.capabilities.preserves_unicode_text)

    def test_adapter_implements_full_manager_contract(self):
        manager = PdfTextEditEngineManager()
        manager.register(PdfiumNativeTextAdapter())
        self.assertEqual(manager.registered_engine_ids, ("pdfium_native_text",))
        decision = manager.evaluate()
        self.assertIsNone(decision.selected_engine)
        self.assertIn("arabic_rtl", decision.rejected["pdfium_native_text"])

    def test_stale_snapshot_is_rejected_before_opening_pdfium(self):
        adapter = PdfiumNativeTextAdapter()
        with self.assertRaisesRegex(ValueError, "stale"):
            adapter.begin_edit("not-the-current-revision")

    def test_non_ascii_replacement_is_rejected(self):
        adapter = PdfiumNativeTextAdapter()
        adapter._document = object()
        adapter._inspected = {"0:0": {"text": "HELLO"}}
        with self.assertRaisesRegex(ValueError, "ASCII/LTR only"):
            adapter.update_text("0:0", "مرحبا", {}, {})

    def test_existing_ltr_text_object_is_replaced_and_survives_reopen(self):
        try:
            import pymupdf
            import pypdfium2.raw
        except ImportError:
            self.skipTest("Optional PDFium prototype dependencies are not installed.")

        source_doc = pymupdf.open()
        page = source_doc.new_page()
        page.insert_text((72, 72), "HELLO WORLD", fontname="helv", fontsize=12)
        source = source_doc.tobytes()
        source_pixmap = page.get_pixmap(alpha=False)
        source_pixels = source_pixmap.samples
        source_size = (page.rect.width, page.rect.height)
        source_doc.close()

        adapter = PdfiumNativeTextAdapter()
        snapshot = adapter.inspect(source, {"page_index": 0})
        target = next(
            item for item in snapshot["objects"]
            if "HELLO WORLD" in item["text"]
        )
        adapter.begin_edit(snapshot["snapshot_revision"])
        adapter.update_text(target["object_id"], "SAMPLE TEXT", {}, {})
        edited = adapter.commit()

        reopened = pymupdf.open(stream=edited, filetype="pdf")
        try:
            extracted = reopened[0].get_text()
            self.assertIn("SAMPLE TEXT", extracted)
            self.assertNotIn("HELLO WORLD", extracted)
            edited_page = reopened[0]
            edited_pixmap = edited_page.get_pixmap(alpha=False)
            self.assertEqual(source_size, (edited_page.rect.width, edited_page.rect.height))
            self.assertEqual(len(source_pixels), len(edited_pixmap.samples))
            self.assertNotEqual(source_pixels, edited_pixmap.samples)
        finally:
            reopened.close()

        reopened_snapshot = adapter.inspect(edited, {"page_index": 0})
        self.assertTrue(any(item["text"] == "SAMPLE TEXT" for item in reopened_snapshot["objects"]))
        self.assertEqual(len(snapshot["objects"]), len(reopened_snapshot["objects"]))

        original_check = pymupdf.open(stream=source, filetype="pdf")
        try:
            self.assertIn("HELLO WORLD", original_check[0].get_text())
            self.assertNotIn("SAMPLE TEXT", original_check[0].get_text())
        finally:
            original_check.close()

    def test_pdfium_raw_text_setter_is_exported(self):
        try:
            raw = importlib.import_module("pypdfium2.raw")
        except ImportError:
            self.skipTest("Optional pypdfium2 dependency is not installed.")
        self.assertTrue(callable(getattr(raw, "FPDFText_SetText", None)))

    def test_pdfium_experimental_charcode_and_position_setters_are_exported(self):
        try:
            raw = importlib.import_module("pypdfium2.raw")
        except ImportError:
            self.skipTest("Optional pypdfium2 dependency is not installed.")
        self.assertTrue(callable(getattr(raw, "FPDFText_SetCharcodes", None)))
        self.assertTrue(callable(getattr(raw, "FPDFText_SetPositions", None)))


if __name__ == "__main__":
    unittest.main()
