import unittest

import main


class OCRTextNormalizationTests(unittest.TestCase):
    def test_nfc_composes_arabic_without_dropping_diacritics(self):
        self.assertEqual(main._normalize_ocr_text("ا\\u0654لْعَرَبِيَّة"), "ألْعَرَبِيَّة")

    def test_invisible_direction_controls_are_removed_but_joiners_are_kept(self):
        self.assertEqual(
            main._normalize_ocr_text("نص\\u200e  عربي\\u200b\\u200c\\u200d"),
            "نص عربي\\u200c\\u200d",
        )

    def test_arabic_and_persian_digits_are_preserved(self):
        value = "١٢٣ ۴۵۶ 789"
        self.assertEqual(main._normalize_ocr_text(value), value)

    def test_whitespace_is_collapsed_without_reordering_logical_text(self):
        value = "العربية  English  123"
        self.assertEqual(main._normalize_ocr_text(value), "العربية English 123")


if __name__ == "__main__":
    unittest.main()
