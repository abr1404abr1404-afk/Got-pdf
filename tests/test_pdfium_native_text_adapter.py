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

    def test_pdfium_raw_text_setter_is_exported(self):
        try:
            raw = importlib.import_module("pypdfium2.raw")
        except ImportError:
            self.skipTest("Optional pypdfium2 dependency is not installed.")
        self.assertTrue(callable(getattr(raw, "FPDFText_SetText", None)))


if __name__ == "__main__":
    unittest.main()
