"""Tests for the read-only multi-engine PDF operation planner."""
import unittest

from pdf_engine_planner import build_operation_plan


class PdfEnginePlannerTests(unittest.TestCase):
    def test_plan_is_read_only_and_deterministic(self):
        first = build_operation_plan(["inspect_objects", "compress"])
        second = build_operation_plan(["inspect_objects", "compress"])
        self.assertEqual(first, second)
        self.assertEqual(first["mode"], "read_only")
        self.assertFalse(first["source_modified"])
        self.assertFalse(first["pdf_written"])

    def test_plan_routes_one_operation_through_multiple_engines(self):
        plan = build_operation_plan(["add_overlay"])
        self.assertEqual(plan["selected_engines"], ["pdf_lib", "pymupdf"])
        self.assertEqual([step["id"] for step in plan["steps"]], ["1.compose", "1.validate"])
        self.assertEqual(plan["steps"][1]["depends_on"], ["1.compose"])

    def test_native_paragraph_edit_is_blocked_until_required_engines_exist(self):
        plan = build_operation_plan(["edit_paragraph"])
        self.assertEqual(plan["status"], "blocked")
        missing = {item["engine"] for item in plan["unavailable_capabilities"]}
        self.assertIn("harfbuzz", missing)
        self.assertIn("fontkit", missing)
        self.assertTrue(any("not implemented" in warning for warning in plan["warnings"]))

    def test_isolated_arabic_replacement_is_marked_partial(self):
        plan = build_operation_plan(["edit_isolated_text"])
        self.assertEqual(plan["status"], "needs_runtime_probe")
        self.assertTrue(any("raster artwork" in warning for warning in plan["warnings"]))

    def test_explicit_runtime_availability_overrides_catalog_state(self):
        plan = build_operation_plan(
            ["ocr_searchable_pdf"],
            availability={"tesseract": True, "pymupdf": True, "pdfjs": True},
        )
        self.assertNotIn("tesseract", {item["engine"] for item in plan["unavailable_capabilities"]})
        self.assertIn("tesseract", plan["selected_engines"])

    def test_missing_adapter_is_reported_not_silently_skipped(self):
        plan = build_operation_plan(
            ["compress"],
            availability={"pymupdf": False, "pdfjs": True},
        )
        self.assertEqual(plan["status"], "blocked")
        self.assertEqual(plan["unavailable_capabilities"][0]["engine"], "pymupdf")


    def test_unified_edit_workflow_prefers_native_edit_then_conditional_fallbacks(self):
        plan = build_operation_plan(["edit_document"])
        self.assertEqual(plan["status"], "needs_runtime_probe")
        self.assertFalse(plan["source_modified"])
        self.assertFalse(plan["pdf_written"])
        steps = {step["id"].split(".", 1)[1]: step for step in plan["steps"]}
        self.assertEqual(steps["native_replace"]["when"], "when_native_span_is_supported")
        self.assertEqual(steps["ocr"]["when"], "when_text_layer_is_missing_or_incomplete")
        self.assertEqual(steps["overlay_fallback"]["when"], "when_native_edit_is_unsupported_or_rejected")
        self.assertTrue(steps["roundtrip_validate"]["when"] == "always")
        self.assertTrue(steps["native_replace"]["modifies_pdf_bytes"])
        self.assertTrue(steps["overlay_fallback"]["modifies_pdf_bytes"])
        self.assertEqual(plan["fallback_policy"]["preferred"], "native_source_edit")
        self.assertTrue(plan["fallback_policy"]["requires_roundtrip_validation"])

    def test_unified_workflow_reports_specialist_workers_without_claiming_availability(self):
        plan = build_operation_plan(["edit_document"], context={
            "handwriting_candidate": True,
            "decorative_text_candidate": True,
        })
        specialists = plan["specialist_candidates"]
        self.assertEqual(specialists["muharaf"]["engine_state"], "optional_opt_in")
        self.assertFalse(specialists["muharaf"]["runtime_available"])
        self.assertTrue(any("Handwriting mode is experimental" in warning for warning in plan["warnings"]))
        self.assertTrue(any("Decorative lettering" in warning for warning in plan["warnings"]))

    def test_unified_workflow_uses_only_explicitly_available_specialist_workers(self):
        plan = build_operation_plan(["edit_document"], availability={
            "pymupdf": True, "pdfjs": True, "pdf_lib": True, "tesseract": True,
            "paddleocr": True, "muharaf": True,
        })
        self.assertTrue(plan["specialist_candidates"]["paddleocr"]["runtime_available"])
        self.assertTrue(plan["specialist_candidates"]["muharaf"]["runtime_available"])
        self.assertFalse(plan["specialist_candidates"]["surya"]["runtime_available"])

    def test_invalid_and_empty_operations_are_rejected(self):
        with self.assertRaises(ValueError):
            build_operation_plan([])
        with self.assertRaises(ValueError):
            build_operation_plan(["invented_operation"])

    def test_plan_limits_operation_count(self):
        with self.assertRaises(ValueError):
            build_operation_plan(["compress"] * 21)


if __name__ == "__main__":
    unittest.main()
