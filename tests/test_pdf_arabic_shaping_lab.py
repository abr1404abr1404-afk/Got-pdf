"""Tests for the isolated HarfBuzz Arabic shaping diagnostics."""
import glob
import unittest
from pathlib import Path

from pdf_arabic_shaping_lab import shape_arabic_text


class ArabicShapingLabTests(unittest.TestCase):
    def test_rejects_empty_font_and_text(self):
        with self.assertRaisesRegex(ValueError, "font_bytes"):
            shape_arabic_text(b"", "مرحبا")
        with self.assertRaisesRegex(ValueError, "non-empty Unicode"):
            shape_arabic_text(b"font", "")

    def test_requires_optional_harfbuzz_dependency(self):
        try:
            import uharfbuzz  # noqa: F401
        except ImportError:
            with self.assertRaisesRegex(RuntimeError, "optional uharfbuzz"):
                shape_arabic_text(b"font", "مرحبا")

    def test_shapes_arabic_with_real_opentype_font(self):
        try:
            import uharfbuzz  # noqa: F401
        except ImportError:
            self.skipTest("Optional uharfbuzz dependency is not installed.")

        candidates = (
            glob.glob("/usr/share/fonts/**/*NotoNaskhArabic-Regular.ttf", recursive=True)
            + glob.glob("/usr/share/fonts/**/*DejaVuSans.ttf", recursive=True)
        )
        if not candidates:
            self.skipTest("No Arabic-capable test font is installed.")

        font_bytes = Path(candidates[0]).read_bytes()
        source = "مرحبا بالعالم 123"
        result = shape_arabic_text(font_bytes, source)

        self.assertEqual(result["text"], source)
        self.assertEqual(result["direction"], "rtl")
        self.assertEqual(result["script"], "Arab")
        self.assertGreater(result["font_upem"], 0)
        self.assertGreater(result["glyph_count"], 0)
        self.assertTrue(all(glyph["glyph_id"] > 0 for glyph in result["glyphs"]))
        self.assertTrue(any(glyph["x_advance"] != 0 for glyph in result["glyphs"]))
        self.assertTrue(all(0 <= glyph["cluster"] < len(source) for glyph in result["glyphs"]))
        self.assertEqual(result["pdf_font_mapping"], "not_performed")
        self.assertFalse(result["pdf_write"])
        self.assertFalse(result["production_ready"])


if __name__ == "__main__":
    unittest.main()
