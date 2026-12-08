import unittest

from tools.exactdoc_candidate_benchmark import normalize, cer


class ExactdocCandidateBenchmarkTests(unittest.TestCase):
    def test_normalize_removes_arabic_diacritics_tatweel_and_spaces(self):
        self.assertEqual(normalize("  مُحَمَّد ـ PDF  "), "محمدPDF")

    def test_cer_is_zero_for_equivalent_normalized_text(self):
        self.assertEqual(cer("نصٌ عربي", "نص عربي"), 0.0)

    def test_cer_reports_character_changes(self):
        value = cer("المستند", "المستقبل")
        self.assertIsNotNone(value)
        self.assertGreater(value, 0.0)

    def test_empty_reference_has_no_defined_cer(self):
        self.assertIsNone(cer("", "نص"))


if __name__ == "__main__":
    unittest.main()
