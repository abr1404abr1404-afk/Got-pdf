"""PyMuPDF-backed checks for HarfBuzz source vs embedded PDF font identity."""
import tempfile
import unittest
from pathlib import Path


FONT_PATH = Path("/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf")
OTHER_FONT_PATH = Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf")


class PdfFontFaceCompatibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import pymupdf
            import fontTools  # noqa: F401
        except ImportError as exc:
            raise unittest.SkipTest("Optional PyMuPDF and fontTools are required.") from exc
        cls.pymupdf = pymupdf
        from pdf_font_face_compatibility import inspect_pdf_font_face_compatibility
        cls.inspect = staticmethod(inspect_pdf_font_face_compatibility)

    def make_pdf(self, font_path: Path, text: str = "مرحبا بالعالم"):
        document = self.pymupdf.open()
        page = document.new_page(width=500, height=180)
        page.insert_text((400, 100), text, fontname="FaceFixture", fontfile=str(font_path), fontsize=20)
        font_xref = next(item[0] for item in page.get_fonts(full=True) if item[3])
        data = document.tobytes()
        document.close()
        return data, font_xref

    def test_exact_embedded_font_bytes_and_requested_gids_match(self):
        if not FONT_PATH.is_file():
            self.skipTest("Noto Naskh Arabic fixture font is unavailable.")
        source = FONT_PATH.read_bytes()
        pdf_bytes, font_xref = self.make_pdf(FONT_PATH)
        report = self.inspect(pdf_bytes, font_xref, source, [0, 4, 37, 483])
        self.assertTrue(report["exact_font_bytes_match"])
        self.assertTrue(report["family_name_overlap"])
        self.assertTrue(report["units_per_em_match"])
        self.assertTrue(report["glyph_id_compatibility_complete"])
        self.assertEqual([item["status"] for item in report["glyph_ids"]], [
            "exact_gid_and_font_bytes"
        ] * 4)
        self.assertFalse(report["pdf_modified"])
        self.assertFalse(report["production_ready"])

    def test_different_source_font_is_not_misclassified_by_name_or_gid_count(self):
        if not FONT_PATH.is_file() or not OTHER_FONT_PATH.is_file():
            self.skipTest("Noto Arabic fixture fonts are unavailable.")
        pdf_bytes, font_xref = self.make_pdf(FONT_PATH)
        report = self.inspect(pdf_bytes, font_xref, OTHER_FONT_PATH.read_bytes(), [0, 4, 37, 483])
        self.assertFalse(report["exact_font_bytes_match"])
        self.assertFalse(report["glyph_id_compatibility_complete"])
        self.assertEqual(report["source_family_names"], ["Noto Sans Arabic"])
        self.assertEqual(report["embedded_family_names"], ["Noto Naskh Arabic"])
        self.assertFalse(report["production_ready"])

    def test_maps_original_harfbuzz_gids_to_embedded_subset_by_outline(self):
        if not FONT_PATH.is_file():
            self.skipTest("Noto Naskh Arabic fixture font is unavailable.")
        try:
            from fontTools import subset
            from fontTools.ttLib import TTFont
        except ImportError:
            self.skipTest("fontTools subset support is unavailable.")
        from pdf_arabic_shaping_lab import shape_arabic_text

        source_bytes = FONT_PATH.read_bytes()
        text = "مرحبا بالعالم"
        shaped = shape_arabic_text(source_bytes, text)
        requested_gids = list(dict.fromkeys(item["glyph_id"] for item in shaped["glyphs"]))
        subset_font = TTFont(FONT_PATH)
        options = subset.Options()
        options.retain_gids = False
        subsetter = subset.Subsetter(options=options)
        subsetter.populate(unicodes=[ord(char) for char in text])
        subsetter.subset(subset_font)
        with tempfile.TemporaryDirectory() as temp_dir:
            subset_path = Path(temp_dir) / "NotoNaskhArabic-subset.ttf"
            subset_font.save(subset_path)
            subset_font.close()
            pdf_bytes, font_xref = self.make_pdf(subset_path, text)
        report = self.inspect(pdf_bytes, font_xref, source_bytes, requested_gids)
        self.assertFalse(report["exact_font_bytes_match"])
        self.assertTrue(report["family_name_overlap"])
        self.assertLess(report["embedded_glyph_count"], report["source_glyph_count"])
        self.assertTrue(report["glyph_id_compatibility_complete"])
        self.assertTrue(all(item["candidate_count"] == 1 for item in report["glyph_ids"]))
        self.assertTrue(all(item["status"] == "unique_outline_and_advance_match" for item in report["glyph_ids"]))

    def test_rejects_bad_glyph_ids_and_font_object_references(self):
        if not FONT_PATH.is_file():
            self.skipTest("Noto Naskh Arabic fixture font is unavailable.")
        pdf_bytes, font_xref = self.make_pdf(FONT_PATH)
        source = FONT_PATH.read_bytes()
        with self.assertRaisesRegex(ValueError, "outside the HarfBuzz source font"):
            self.inspect(pdf_bytes, font_xref, source, [999999])
        with self.assertRaisesRegex(ValueError, "positive integer"):
            self.inspect(pdf_bytes, 0, source)


if __name__ == "__main__":
    unittest.main()
