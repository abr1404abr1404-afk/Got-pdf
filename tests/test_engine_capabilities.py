"""Tests for the declarative, fail-closed PDF engine capability registry."""
import unittest

from engine_capabilities import (
    engines_for_operation, get_engine_capabilities, get_engine_capability,
    validate_engine_steps,
)


class EngineCapabilityRegistryTests(unittest.TestCase):
    def test_registry_is_deterministic_and_excludes_experimental_by_default(self):
        stable = get_engine_capabilities(include_experimental=False)
        self.assertEqual([item.engine for item in stable],
                         ["pdfjs", "pdf_lib", "pymupdf", "tesseract"])
        self.assertNotIn("paddleocr", [item.engine for item in stable])
        self.assertIn("paddleocr", [item.engine for item in get_engine_capabilities()])

    def test_unknown_engines_are_not_invented(self):
        self.assertIsNone(get_engine_capability("pdfium"))
        self.assertIsNone(get_engine_capability("imaginary-engine"))

    def test_candidates_respect_operation_and_locality(self):
        self.assertEqual([item.engine for item in engines_for_operation(
            "inspect_browser_snapshot", locality="browser_local")], ["pdfjs"])
        self.assertEqual([item.engine for item in engines_for_operation(
            "compress_pdf", locality="server_local")], ["pymupdf"])
        self.assertEqual(engines_for_operation("compress_pdf", locality="browser_local"), ())

    def test_experimental_candidate_requires_explicit_opt_in(self):
        self.assertEqual([item.engine for item in engines_for_operation("ocr_page")], ["tesseract"])
        self.assertEqual([item.engine for item in engines_for_operation(
            "ocr_page", include_experimental=True)], ["tesseract", "paddleocr"])

    def test_valid_plan_is_read_only_and_does_not_claim_runtime_readiness(self):
        result = validate_engine_steps([
            {"engine": "pdfjs", "operation": "inspect_browser_snapshot"},
            {"engine": "tesseract", "operation": "ocr_page"},
        ], allowed_localities={"browser_local", "browser_and_server_local"})
        self.assertTrue(result["ready"])
        self.assertFalse(result["executes_work"])
        self.assertFalse(result["mutates_document"])
        self.assertFalse(result["checks_runtime_readiness"])

    def test_plan_rejects_unsupported_engine_operation_pair(self):
        result = validate_engine_steps([{"engine": "pdfjs", "operation": "compress_pdf"}])
        self.assertFalse(result["ready"])
        self.assertTrue(any("does not declare" in item for item in result["blockers"]))

    def test_plan_rejects_server_engine_in_browser_local_flow(self):
        result = validate_engine_steps(
            [{"engine": "pymupdf", "operation": "inspect_pdf_objects"}],
            allowed_localities={"browser_local"})
        self.assertFalse(result["ready"])
        self.assertTrue(any("locality" in item for item in result["blockers"]))

    def test_plan_rejects_experimental_engine_without_opt_in(self):
        result = validate_engine_steps([{"engine": "paddleocr", "operation": "ocr_page"}])
        self.assertFalse(result["ready"])
        self.assertTrue(any("experimental" in item for item in result["blockers"]))

    def test_plan_rejects_unknown_engine_and_operation(self):
        unknown_engine = validate_engine_steps([{"engine": "pdfium", "operation": "rewrite_paragraph"}])
        self.assertFalse(unknown_engine["ready"])
        self.assertTrue(any("not registered" in item for item in unknown_engine["blockers"]))
        unknown_operation = validate_engine_steps([{"engine": "pdfjs", "operation": "invented_operation"}])
        self.assertFalse(unknown_operation["ready"])

    def test_plan_validates_shape_and_limits(self):
        with self.assertRaisesRegex(ValueError, "At least one"):
            validate_engine_steps([])
        with self.assertRaisesRegex(ValueError, "exactly"):
            validate_engine_steps([{"engine": "pdfjs"}])
        with self.assertRaisesRegex(ValueError, "not a string"):
            validate_engine_steps([{"engine": "pdfjs", "operation": "inspect_browser_snapshot"}], allowed_localities="browser_local")


if __name__ == "__main__":
    unittest.main()
