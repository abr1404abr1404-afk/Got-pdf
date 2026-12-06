"""Validate the stable logical-text corpus used by future Arabic shaping tests."""
import json
import unittest
from pathlib import Path


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "arabic-shaping-cases.json"


class ArabicShapingFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with FIXTURE_PATH.open("r", encoding="utf-8") as handle:
            cls.data = json.load(handle)

    def test_fixture_manifest_has_supported_schema(self):
        self.assertEqual(self.data["schema_version"], 1)
        self.assertIn("do not claim", self.data["purpose"])

    def test_fixture_ids_are_unique_and_text_is_preserved_exactly(self):
        cases = self.data["cases"]
        ids = [case["id"] for case in cases]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(cases), 8)
        for case in cases:
            with self.subTest(case=case["id"]):
                self.assertEqual(case["direction"], "auto")
                self.assertIsInstance(case["text"], str)
                self.assertTrue(case["text"])
                self.assertEqual(case["text"], case["expected_logical_text"])
                self.assertTrue(case["features"])
                self.assertTrue(all(isinstance(feature, str) for feature in case["features"]))

    def test_corpus_covers_required_shaping_and_layout_dimensions(self):
        features = {
            feature
            for case in self.data["cases"]
            for feature in case["features"]
        }
        for required in (
            "joining", "combining_marks", "bidi_runs", "line_breaks",
            "line_wrapping", "font_fallback", "lam_alef_ligatures",
        ):
            with self.subTest(feature=required):
                self.assertIn(required, features)

    def test_multiline_fixture_contains_a_real_line_break(self):
        case = next(item for item in self.data["cases"] if item["id"] == "multiline-mixed-script")
        self.assertEqual(case["text"].count("\n"), 1)
        self.assertEqual(case["expected_logical_text"].count("\n"), 1)


if __name__ == "__main__":
    unittest.main()
