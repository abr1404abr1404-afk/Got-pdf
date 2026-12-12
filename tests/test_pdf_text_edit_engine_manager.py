"""Tests for the native PDF text-edit adapter capability gate."""
import unittest

from pdf_text_edit_engine_manager import (
    PdfTextEditEngineManager,
    TextEditCapabilities,
)


class FakeAdapter:
    def __init__(self, engine_id, capabilities, available=True):
        self.engine_id = engine_id
        self.capabilities = capabilities
        self.available = available

    def is_available(self):
        return self.available

    def inspect(self, source, selection):
        return {"objects": []}

    def begin_edit(self, snapshot_revision):
        return None

    def update_text(self, object_id, text, style, layout):
        return {"updated": True}

    def commit(self):
        return b"%PDF-test"

    def discard(self):
        return None


class PdfTextEditEngineManagerTests(unittest.TestCase):
    def test_arabic_native_edit_requires_all_declared_safety_capabilities(self):
        manager = PdfTextEditEngineManager()
        manager.register(FakeAdapter(
            "candidate",
            TextEditCapabilities(
                native_text_edit=True,
                arabic_rtl=False,
                mixed_direction=True,
                preserves_font_metrics=True,
                preserves_unicode_text=True,
                validates_saved_output=True,
            ),
        ))

        decision = manager.evaluate(required={
            "mixed_direction",
            "preserves_font_metrics",
            "preserves_unicode_text",
            "validates_saved_output",
        })

        self.assertIsNone(decision.selected_engine)
        self.assertEqual(decision.eligible_engines, ())
        self.assertIn("arabic_rtl", decision.rejected["candidate"])

    def test_selects_only_single_available_native_arabic_adapter(self):
        manager = PdfTextEditEngineManager()
        manager.register(FakeAdapter(
            "apryse_trial",
            TextEditCapabilities(
                native_text_edit=True,
                paragraph_reflow=True,
                arabic_rtl=True,
                mixed_direction=True,
                preserves_font_metrics=True,
                preserves_unicode_text=True,
                validates_saved_output=True,
            ),
        ))
        manager.register(FakeAdapter(
            "not_initialized",
            TextEditCapabilities(native_text_edit=True, arabic_rtl=True),
            available=False,
        ))

        decision = manager.evaluate(required={
            "paragraph_reflow",
            "mixed_direction",
            "preserves_font_metrics",
            "preserves_unicode_text",
            "validates_saved_output",
        })

        self.assertEqual(decision.selected_engine, "apryse_trial")
        self.assertEqual(decision.eligible_engines, ("apryse_trial",))
        self.assertIn(
            "runtime_unavailable_or_license_not_ready",
            decision.rejected["not_initialized"],
        )

    def test_multiple_eligible_adapters_require_explicit_caller_choice(self):
        manager = PdfTextEditEngineManager()
        caps = TextEditCapabilities(native_text_edit=True, arabic_rtl=True)
        manager.register(FakeAdapter("engine_a", caps))
        manager.register(FakeAdapter("engine_b", caps))

        decision = manager.evaluate()

        self.assertIsNone(decision.selected_engine)
        self.assertEqual(decision.eligible_engines, ("engine_a", "engine_b"))

    def test_overlay_only_adapter_cannot_claim_native_edit(self):
        manager = PdfTextEditEngineManager()
        manager.register(FakeAdapter("overlay", TextEditCapabilities(arabic_rtl=True)))

        decision = manager.evaluate()

        self.assertIsNone(decision.selected_engine)
        self.assertIn("native_text_edit", decision.rejected["overlay"])

    def test_adapter_without_real_edit_methods_cannot_register(self):
        class AvailabilityOnlyAdapter:
            engine_id = "status_only"
            capabilities = TextEditCapabilities(
                native_text_edit=True, arabic_rtl=True
            )

            def is_available(self):
                return True

        manager = PdfTextEditEngineManager()
        with self.assertRaisesRegex(TypeError, "missing required editing methods"):
            manager.register(AvailabilityOnlyAdapter())

    def test_duplicate_engine_ids_are_rejected(self):
        manager = PdfTextEditEngineManager()
        caps = TextEditCapabilities(native_text_edit=True, arabic_rtl=True)
        manager.register(FakeAdapter("same", caps))
        with self.assertRaises(ValueError):
            manager.register(FakeAdapter("same", caps))

    def test_unknown_capability_is_rejected(self):
        manager = PdfTextEditEngineManager()
        manager.register(FakeAdapter("candidate", TextEditCapabilities()))
        with self.assertRaises(ValueError):
            manager.evaluate(required={"imaginary_capability"})


if __name__ == "__main__":
    unittest.main()
