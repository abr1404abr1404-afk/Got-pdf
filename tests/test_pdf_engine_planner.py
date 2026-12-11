"""Tests for the read-only multi-engine PDF operation planner."""
import unittest

from pdf_engine_planner import build_operation_plan, build_engine_inventory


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

    def test_only_free_open_source_native_edit_candidate_is_listed(self):
        from pdf_engine_planner import ENGINE_CANDIDATES, NATIVE_TEXT_EDIT_CANDIDATES
        plan = build_operation_plan(["edit_paragraph"])
        candidates = {item["engine"]: item for item in plan["candidate_adapters"]}
        self.assertEqual(NATIVE_TEXT_EDIT_CANDIDATES, ("pdfium_native_text",))
        self.assertEqual(set(candidates), {"pdfium_native_text"})
        self.assertEqual(ENGINE_CANDIDATES["pdfium_native_text"]["license"], "bsd_style_with_third_party_notices")
        self.assertFalse(ENGINE_CANDIDATES["pdfium_native_text"]["production_enabled"])

    def test_mupdf_js_is_not_misclassified_as_native_text_editor(self):
        from pdf_engine_planner import ENGINE_CANDIDATES
        self.assertEqual(
            ENGINE_CANDIDATES["mupdf_js"]["native_text_edit"],
            "not_documented_in_public_api_review",
        )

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


    def test_inventory_maps_engines_to_operations_without_claiming_runtime(self):
        inventory = build_engine_inventory()
        self.assertEqual(inventory["mode"], "read_only_capability_inventory")
        self.assertIn("edit_paragraph", {item["operation"] for item in inventory["engines"]["harfbuzz"]["routed_operations"]})
        self.assertFalse(inventory["engines"]["harfbuzz"]["runtime_available"])
        self.assertFalse(inventory["engines"]["harfbuzz"]["availability_confirmed"])
        self.assertFalse(inventory["source_modified"])
        self.assertFalse(inventory["pdf_written"])

    def test_inventory_uses_explicit_runtime_probe_results(self):
        inventory = build_engine_inventory(availability={"pdfjs": True, "pymupdf": False})
        self.assertTrue(inventory["engines"]["pdfjs"]["runtime_available"])
        self.assertFalse(inventory["engines"]["pymupdf"]["runtime_available"])
        self.assertTrue(inventory["engines"]["pymupdf"]["availability_confirmed"])

    def test_plan_separates_planned_engines_from_runtime_ready_engines(self):
        unprobed = build_operation_plan(["add_overlay"])
        self.assertEqual(unprobed["planned_engines"], ["pdf_lib", "pymupdf"])
        self.assertEqual(unprobed["runtime_ready_engines"], [])
        self.assertFalse(unprobed["execution_ready"])
        probed = build_operation_plan(["add_overlay"], availability={"pdf_lib": True, "pymupdf": True})
        self.assertEqual(probed["runtime_ready_engines"], ["pdf_lib", "pymupdf"])
        self.assertTrue(probed["execution_ready"])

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
