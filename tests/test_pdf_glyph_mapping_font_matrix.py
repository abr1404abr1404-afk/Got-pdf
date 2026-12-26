"""Optional cross-font Arabic glyph mapping diagnostics matrix.

The test checks internal consistency and fail-closed behavior, not round-trip
correctness. It skips font cases when their local fixtures are unavailable.
"""
import unittest
from pathlib import Path


FONT_FIXTURES = [
    ("Noto Naskh Arabic", "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf"),
    ("Noto Sans Arabic", "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"),
    ("Noto Kufi Arabic", "/usr/share/fonts/truetype/noto/NotoKufiArabic-Regular.ttf"),
    ("Noto Nastaliq Urdu", "/usr/share/fonts/truetype/noto/NotoNastaliqUrdu-Regular.ttf"),
    ("Scheherazade", "/usr/share/fonts/truetype/scheherazade/Scheherazade-Regular.ttf"),
]

TEXT_CASES = [
    (
        "diacritics_and_ligatures",
        "بِسْمِ اللَّهِ الرَّحْمَٰنِ الرَّحِيمِ، لَا إِلَٰهَ إِلَّا اللَّهُ",
    ),
    (
        "mixed_bidi_and_persian",
        "السعر ١٢٣٫٤٥ ريال — PDF 2.0 (مرحبا)؛ فارسی: میخواهم",
    ),
    (
        "long_joining_stress",
        "لا" * 160 + " فيلا جميلةٌ في الشارع، مع التشكيلِ الكاملِ." * 10,
    ),
]


class ArabicFontMatrixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import pymupdf
            import uharfbuzz  # noqa: F401
        except ImportError as exc:
            raise unittest.SkipTest("Optional PyMuPDF and HarfBuzz dependencies are required.") from exc
        cls.pymupdf = pymupdf
        from pdf_arabic_shaping_lab import shape_arabic_text
        from pdf_glyph_mapping import inspect_pdf_mapping_for_shaped_glyphs
        cls.shape_arabic_text = staticmethod(shape_arabic_text)
        cls.inspect_mapping = staticmethod(inspect_pdf_mapping_for_shaped_glyphs)

    def test_arabic_fonts_fail_closed_and_report_consistent_glyph_counts(self):
        available_fonts = [(name, Path(path)) for name, path in FONT_FIXTURES if Path(path).is_file()]
        if not available_fonts:
            self.skipTest("No optional cross-font Arabic fixtures are installed.")

        executed = 0
        for font_name, font_path in available_fonts:
            for case_name, text in TEXT_CASES:
                with self.subTest(font=font_name, case=case_name):
                    font_bytes = font_path.read_bytes()
                    shaped = self.shape_arabic_text(font_bytes, text)
                    self.assertGreater(shaped["glyph_count"], 0)

                    document = self.pymupdf.open()
                    try:
                        page = document.new_page(width=900, height=800)
                        page.insert_text(
                            (850, 100), text, fontname="ArabicMatrixFixture",
                            fontfile=str(font_path), fontsize=12,
                        )
                        pdf_bytes = document.tobytes()
                        embedded_fonts = [item for item in page.get_fonts(full=True) if item[3]]
                        self.assertTrue(embedded_fonts, "Fixture PDF must contain an embedded font.")
                        report = self.inspect_mapping(
                            pdf_bytes, embedded_fonts[0][0], shaped["glyphs"], font_bytes
                        )
                    finally:
                        document.close()

                    self.assertEqual(report["glyph_count"], shaped["glyph_count"])
                    self.assertEqual(len(report["glyphs"]), shaped["glyph_count"])
                    self.assertTrue(report["glyph_id_compatibility_complete"])
                    if report["candidate_mapping_complete"]:
                        self.assertEqual(report["resolved_glyph_count"], shaped["glyph_count"])
                        self.assertTrue(all(item["status"] == "candidate_code_resolved" for item in report["glyphs"]))
                    else:
                        self.assertFalse(report["production_ready"])
                    self.assertFalse(report["logical_text_roundtrip_verified"])
                    self.assertFalse(report["production_ready"])
                    self.assertFalse(report["pdf_written"])
                    executed += 1

        self.assertGreater(executed, 0)


if __name__ == "__main__":
    unittest.main()
