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
