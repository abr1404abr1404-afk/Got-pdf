"""Tests for the fail-closed, read-only glyph-to-PDF-code mapping spike."""
import unittest

from pdf_glyph_mapping import map_harfbuzz_glyphs_to_pdf_codes


class PdfGlyphMappingTests(unittest.TestCase):
    @staticmethod
    def cmap(text: bytes) -> bytes:
        return b"/CIDInit /ProcSet findresource begin\n" + text + b"\nend\n"

    @staticmethod
    def cid_map(values: list[int]) -> bytes:
        return b"".join(int(value).to_bytes(2, "big") for value in values)

    def test_resolves_unique_glyphs_through_encoding_cid_gid_and_tounicode(self):
        encoding = self.cmap(
            b"2 begincidchar\n<0001> 10\n<0002> 11\nendcidchar"
        )
        unicode = self.cmap(
            b"2 beginbfchar\n<0001> <0627>\n<0002> <0628>\nendbfchar"
        )
        result = map_harfbuzz_glyphs_to_pdf_codes(
            [{"glyph_id": 5, "cluster": 1}, {"glyph_id": 6, "cluster": 0}],
            encoding_cmap=encoding,
            cid_to_gid_map=self.cid_map([0] * 10 + [5, 6]),
            to_unicode_cmap=unicode,
        )
        self.assertTrue(result["candidate_mapping_complete"])
        self.assertEqual(result["resolved_glyph_count"], 2)
        self.assertEqual(result["glyphs"][0]["candidates"], [
            {"charcode": 1, "cid": 10, "unicode": "ا"}
        ])
        self.assertEqual(result["glyphs"][1]["candidates"], [
            {"charcode": 2, "cid": 11, "unicode": "ب"}
        ])
        self.assertFalse(result["pdf_written"])
        self.assertFalse(result["production_ready"])
        self.assertFalse(result["logical_text_roundtrip_verified"])

    def test_supports_explicit_identity_cid_to_gid_map(self):
        result = map_harfbuzz_glyphs_to_pdf_codes(
            [{"glyph_id": 17}],
            encoding_cmap=self.cmap(b"1 begincidchar\n<01> 17\nendcidchar"),
            cid_to_gid_identity=True,
            to_unicode_cmap=self.cmap(b"1 beginbfchar\n<01> <0645>\nendbfchar"),
        )
        self.assertTrue(result["candidate_mapping_complete"])
        self.assertEqual(result["glyphs"][0]["candidates"][0]["unicode"], "م")
        self.assertEqual(result["cid_to_gid_mapping_kind"], "identity")

    def test_supports_identity_h_encoding_using_declared_tounicode_codes(self):
        result = map_harfbuzz_glyphs_to_pdf_codes(
            [{"glyph_id": 17}],
            encoding_identity=True,
            cid_to_gid_identity=True,
            to_unicode_cmap=self.cmap(b"1 beginbfchar\n<0011> <0645>\nendbfchar"),
        )
        self.assertTrue(result["candidate_mapping_complete"])
        self.assertEqual(result["glyphs"][0]["candidates"], [
            {"charcode": 17, "cid": 17, "unicode": "م"}
        ])
        self.assertFalse(result["production_ready"])

    def test_inspects_real_embedded_arabic_identity_h_font_read_only(self):
        try:
            import pymupdf
            import uharfbuzz  # noqa: F401
        except ImportError:
            self.skipTest("Optional PyMuPDF and HarfBuzz dependencies are required.")
        from glob import glob
        from pathlib import Path

        font_paths = glob("/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf")
        if not font_paths:
            self.skipTest("The optional Noto Naskh Arabic test font is unavailable.")
        from pdf_arabic_shaping_lab import shape_arabic_text
        from pdf_glyph_mapping import inspect_pdf_font_mapping_for_glyphs

        font_path = Path(font_paths[0])
        source_text = "مرحبا بالعالم"
        document = pymupdf.open()
        page = document.new_page(width=500, height=180)
        page.insert_text((350, 100), source_text, fontname="ArabicFixture",
                         fontfile=str(font_path), fontsize=24)
        pdf_bytes = document.tobytes()
        font_xref = next(item[0] for item in page.get_fonts(full=True) if item[3])
        document.close()

        shaped = shape_arabic_text(font_path.read_bytes(), source_text)
        report = inspect_pdf_font_mapping_for_glyphs(pdf_bytes, font_xref, shaped["glyphs"])
        self.assertEqual(report["font_subtype"], "/Type0")
        self.assertTrue(report["candidate_mapping_complete"])
        self.assertEqual(report["resolved_glyph_count"], shaped["glyph_count"])
        self.assertFalse(report["logical_text_roundtrip_verified"])
        self.assertFalse(report["pdf_written"])
        self.assertFalse(report["production_ready"])

    def test_verifies_font_before_mapping_simple_arabic_glyphs(self):
        try:
            import pymupdf
            import uharfbuzz  # noqa: F401
        except ImportError:
            self.skipTest("Optional PyMuPDF and HarfBuzz dependencies are required.")
        from pathlib import Path
        font_path = Path("/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf")
        if not font_path.is_file():
            self.skipTest("The optional Noto Naskh Arabic test font is unavailable.")
        from pdf_arabic_shaping_lab import shape_arabic_text
        from pdf_glyph_mapping import inspect_pdf_mapping_for_shaped_glyphs

        font_bytes = font_path.read_bytes()
        text = "مرحبا بالعالم"
        document = pymupdf.open()
        page = document.new_page(width=500, height=180)
        page.insert_text((350, 100), text, fontname="VerifiedArabic", fontfile=str(font_path), fontsize=24)
        pdf_bytes = document.tobytes()
        font_xref = page.get_fonts(full=True)[0][0]
        document.close()

        shaped = shape_arabic_text(font_bytes, text)
        report = inspect_pdf_mapping_for_shaped_glyphs(
            pdf_bytes, font_xref, shaped["glyphs"], font_bytes
        )
        self.assertTrue(report["glyph_id_compatibility_complete"])
        self.assertTrue(report["font_compatibility"]["exact_font_bytes_match"])
        self.assertTrue(report["candidate_mapping_complete"])
        self.assertTrue(all("source_glyph_id" in item and "embedded_glyph_id" in item
                            for item in report["glyphs"]))
        self.assertFalse(report["production_ready"])
        self.assertFalse(report["logical_text_roundtrip_verified"])

    def test_matching_font_does_not_invent_absent_pdf_codes_for_complex_marks(self):
        try:
            import pymupdf
            import uharfbuzz  # noqa: F401
        except ImportError:
            self.skipTest("Optional PyMuPDF and HarfBuzz dependencies are required.")
        from pathlib import Path
        font_path = Path("/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf")
        if not font_path.is_file():
            self.skipTest("The optional Noto Naskh Arabic test font is unavailable.")
        from pdf_arabic_shaping_lab import shape_arabic_text
        from pdf_glyph_mapping import inspect_pdf_mapping_for_shaped_glyphs

        font_bytes = font_path.read_bytes()
        text = "بِسْمِ اللَّهِ الرَّحْمَٰنِ الرَّحِيمِ، لَا إِلَٰهَ إِلَّا اللَّهُ"
        document = pymupdf.open()
        page = document.new_page(width=900, height=300)
        page.insert_text((850, 100), text, fontname="VerifiedArabic", fontfile=str(font_path), fontsize=18)
        pdf_bytes = document.tobytes()
        font_xref = page.get_fonts(full=True)[0][0]
        document.close()

        shaped = shape_arabic_text(font_bytes, text)
        report = inspect_pdf_mapping_for_shaped_glyphs(
            pdf_bytes, font_xref, shaped["glyphs"], font_bytes
        )
        self.assertTrue(report["glyph_id_compatibility_complete"])
        self.assertFalse(report["candidate_mapping_complete"])
        self.assertGreater(report["unmapped_glyph_count"], 0)
        self.assertFalse(report["production_ready"])
        self.assertFalse(report["pdf_written"])

    def test_duplicate_existing_codes_for_one_glyph_are_ambiguous(self):
        result = map_harfbuzz_glyphs_to_pdf_codes(
            [{"glyph_id": 5}],
            encoding_cmap=self.cmap(
                b"2 begincidchar\n<01> 10\n<02> 11\nendcidchar"
            ),
            cid_to_gid_map=self.cid_map([0] * 10 + [5, 5]),
            to_unicode_cmap=self.cmap(
                b"2 beginbfchar\n<01> <0645>\n<02> <0646>\nendbfchar"
            ),
        )
        self.assertFalse(result["candidate_mapping_complete"])
        self.assertEqual(result["ambiguous_glyph_count"], 1)
        self.assertEqual(result["glyphs"][0]["status"], "ambiguous")
        self.assertEqual(result["glyphs"][0]["candidate_count"], 2)

    def test_missing_gid_mapping_and_missing_tounicode_fail_closed(self):
        encoding = self.cmap(b"1 begincidchar\n<01> 9\nendcidchar")
        missing_gid = map_harfbuzz_glyphs_to_pdf_codes(
            [{"glyph_id": 12}], encoding_cmap=encoding,
            cid_to_gid_map=self.cid_map([0] * 10),
            to_unicode_cmap=self.cmap(b"1 beginbfchar\n<01> <0645>\nendbfchar"),
        )
        self.assertEqual(missing_gid["glyphs"][0]["status"], "unmapped")

        missing_unicode = map_harfbuzz_glyphs_to_pdf_codes(
            [{"glyph_id": 5}], encoding_cmap=encoding,
            cid_to_gid_map=self.cid_map([0] * 9 + [5]),
        )
        self.assertEqual(missing_unicode["glyphs"][0]["status"], "missing_or_conflicting_tounicode")
        self.assertFalse(missing_unicode["candidate_mapping_complete"])

    def test_missing_cid_map_is_not_guessed_as_identity(self):
        result = map_harfbuzz_glyphs_to_pdf_codes(
            [{"glyph_id": 10}],
            encoding_cmap=self.cmap(b"1 begincidchar\n<01> 10\nendcidchar"),
            to_unicode_cmap=self.cmap(b"1 beginbfchar\n<01> <0627>\nendbfchar"),
        )
        self.assertEqual(result["cid_to_gid_mapping_kind"], "unavailable")
        self.assertEqual(result["glyphs"][0]["status"], "unmapped")

    def test_inherited_usecmap_is_reported_as_unsupported(self):
        result = map_harfbuzz_glyphs_to_pdf_codes(
            [{"glyph_id": 1}],
            encoding_cmap=b"/Identity-H usecmap",
            cid_to_gid_identity=True,
            to_unicode_cmap=self.cmap(b"1 beginbfchar\n<01> <0041>\nendbfchar"),
        )
        self.assertFalse(result["candidate_mapping_complete"])
        self.assertEqual(result["glyphs"][0]["status"], "unsupported_input")
        self.assertIn("usecmap", result["limitations"][0])

    def test_odd_cid_map_byte_and_duplicate_conflicting_encoding_are_not_accepted(self):
        odd_map = map_harfbuzz_glyphs_to_pdf_codes(
            [{"glyph_id": 5}],
            encoding_cmap=self.cmap(b"1 begincidchar\n<01> 0\nendcidchar"),
            cid_to_gid_map=self.cid_map([5]) + b"\xff",
            to_unicode_cmap=self.cmap(b"1 beginbfchar\n<01> <0627>\nendbfchar"),
        )
        self.assertTrue(odd_map["cid_to_gid_map_malformed"])
        self.assertFalse(odd_map["candidate_mapping_complete"])

        conflict = map_harfbuzz_glyphs_to_pdf_codes(
            [{"glyph_id": 5}],
            encoding_cmap=self.cmap(
                b"2 begincidchar\n<01> 0\n<01> 1\nendcidchar"
            ),
            cid_to_gid_map=self.cid_map([5, 5]),
            to_unicode_cmap=self.cmap(b"1 beginbfchar\n<01> <0627>\nendbfchar"),
        )
        self.assertFalse(conflict["candidate_mapping_complete"])
        self.assertEqual(conflict["glyphs"][0]["status"], "unmapped")

    def test_rejects_invalid_inputs_and_caps(self):
        with self.assertRaisesRegex(ValueError, "between 1 and 4096"):
            map_harfbuzz_glyphs_to_pdf_codes([], encoding_cmap=b"x")
        with self.assertRaisesRegex(ValueError, "glyph_id"):
            map_harfbuzz_glyphs_to_pdf_codes([{"glyph_id": -1}], encoding_cmap=b"x")
        with self.assertRaisesRegex(ValueError, "either an identity"):
            map_harfbuzz_glyphs_to_pdf_codes(
                [{"glyph_id": 1}], encoding_cmap=b"x", cid_to_gid_identity=True,
                cid_to_gid_map=b"\0\1",
            )
        with self.assertRaisesRegex(ValueError, "max_entries"):
            map_harfbuzz_glyphs_to_pdf_codes(
                [{"glyph_id": 1}], encoding_cmap=b"x", max_entries=0,
            )

    def test_oversized_mapping_stream_is_rejected_without_partial_resolution(self):
        result = map_harfbuzz_glyphs_to_pdf_codes(
            [{"glyph_id": 5}], encoding_cmap=b"x" * (4 * 1024 * 1024 + 1),
            cid_to_gid_identity=True,
        )
        self.assertFalse(result["candidate_mapping_complete"])
        self.assertEqual(result["glyphs"][0]["status"], "unsupported_input")
        self.assertIn("4 MiB", result["limitations"][0])


if __name__ == "__main__":
    unittest.main()
