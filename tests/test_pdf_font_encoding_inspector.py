"""Tests for read-only PDF font encoding diagnostics."""
import glob
import unittest
from pathlib import Path

import pymupdf

from pdf_font_encoding_inspector import _cid_to_gid_mapping_sample, _cmap_cid_mapping_sample, _cmap_summary, _cmap_unicode_mapping_sample, _xref_references, inspect_pdf_font_encodings


class PdfFontEncodingInspectorTests(unittest.TestCase):
    def _pdf(self, text="Hello PDF"):
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, 72), text, fontname="helv", fontsize=12)
        data = doc.tobytes()
        doc.close()
        return data

    def test_extracts_indirect_references_from_pdf_arrays(self):
        self.assertEqual(_xref_references("[ 12 0 R 34 2 R ]"), [12, 34])
        self.assertEqual(_xref_references("null"), [])

    def test_cmap_summary_counts_declared_blocks_not_mapping_entries(self):
        cmap = (
            b"2 begincodespacerange\n<00> <ff>\n<0000> <ffff>\n"
            b"1 beginbfchar\n<01> <0627>\n"
            b"1 beginbfrange\n<10> <12> <0644>\n"
        )
        result = _cmap_summary(cmap)
        self.assertEqual(result["codespace_range_block_count"], 1)
        self.assertEqual(result["codespace_range_entry_count"], 2)
        self.assertEqual(result["bfchar_block_count"], 1)
        self.assertEqual(result["bfchar_entry_count"], 1)
        self.assertEqual(result["bfrange_block_count"], 1)
        self.assertEqual(result["bfrange_entry_count"], 1)
        self.assertFalse(result["sample_truncated"])

    def test_reads_encoding_cmap_charcode_to_cid_mappings(self):
        cmap = (
            b"2 begincidchar\n<0001> 7\n<0002> 9\nendcidchar\n"
            b"1 begincidrange\n<0010> <0012> 20\nendcidrange\n"
        )
        summary = _cmap_summary(cmap)
        self.assertEqual(summary["cidchar_block_count"], 1)
        self.assertEqual(summary["cidchar_entry_count"], 2)
        self.assertEqual(summary["cidrange_block_count"], 1)
        self.assertEqual(summary["cidrange_entry_count"], 1)
        self.assertEqual(
            _cmap_cid_mapping_sample(cmap),
            [
                {"charcode": 1, "cid": 7},
                {"charcode": 2, "cid": 9},
                {"charcode": 16, "cid": 20},
                {"charcode": 17, "cid": 21},
                {"charcode": 18, "cid": 22},
            ],
        )

    def test_reads_bounded_cid_to_gid_stream_samples(self):
        mapping = bytes.fromhex("0001 0007 01F4 FFFF")
        self.assertEqual(
            _cid_to_gid_mapping_sample(mapping),
            [
                {"cid": 0, "glyph_id": 1},
                {"cid": 1, "glyph_id": 7},
                {"cid": 2, "glyph_id": 500},
                {"cid": 3, "glyph_id": 65535},
            ],
        )
        self.assertEqual(
            _cid_to_gid_mapping_sample(mapping, limit=2),
            [{"cid": 0, "glyph_id": 1}, {"cid": 1, "glyph_id": 7}],
        )
        self.assertEqual(_cid_to_gid_mapping_sample(bytes([0]), limit=4), [])

    def test_reads_tounicode_bfchar_and_bfrange_samples(self):
        cmap = (
            b"2 beginbfchar\n<0001> <0627>\n<0002> <FEFB>\nendbfchar\n"
            b"1 beginbfrange\n<0010> <0012> <0644>\nendbfrange\n"
            b"1 beginbfrange\n<0020> <0021> [<0628> <062A>]\nendbfrange\n"
        )
        self.assertEqual(
            _cmap_unicode_mapping_sample(cmap),
            [
                {"charcode": 1, "unicode": "ا"},
                {"charcode": 2, "unicode": "ﻻ"},
                {"charcode": 16, "unicode": "ل"},
                {"charcode": 17, "unicode": "م"},
                {"charcode": 18, "unicode": "ن"},
                {"charcode": 32, "unicode": "ب"},
                {"charcode": 33, "unicode": "ت"},
            ],
        )

    def test_tounicode_decodes_supplementary_unicode_destinations(self):
        cmap = (
            b"1 beginbfchar\n<0001> <D83DDE00>\nendbfchar\n"
            b"1 beginbfrange\n<0010> <0011> <D83DDE00>\nendbfrange"
        )
        self.assertEqual(
            _cmap_unicode_mapping_sample(cmap),
            [
                {"charcode": 1, "unicode": "😀"},
                {"charcode": 16, "unicode": "😀"},
                {"charcode": 17, "unicode": "😁"},
            ],
        )

    def test_tounicode_ignores_malformed_or_overflowing_scalar_destinations(self):
        cmap = (
            b"2 beginbfrange\n<0001> <0001> <062>\n"
            b"<0002> <0003> <FFFF>\nendbfrange"
        )
        self.assertEqual(
            _cmap_unicode_mapping_sample(cmap),
            [{"charcode": 2, "unicode": "￿"}],
        )

    def test_tounicode_sample_limit_is_enforced(self):
        cmap = b"3 beginbfchar\n<01> <0041>\n<02> <0042>\n<03> <0043>\nendbfchar"
        self.assertEqual(
            _cmap_unicode_mapping_sample(cmap, limit=2),
            [{"charcode": 1, "unicode": "A"}, {"charcode": 2, "unicode": "B"}],
        )

    def test_inspects_embedded_type0_cid_font_metadata(self):
        candidates = (
            glob.glob("/usr/share/fonts/**/*NotoNaskhArabic-Regular.ttf", recursive=True)
            + glob.glob("/usr/share/fonts/**/*DejaVuSans.ttf", recursive=True)
        )
        if not candidates:
            self.skipTest("No Arabic-capable test font is installed.")
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text(
            (72, 72),
            "مرحبا بالعالم",
            fontname="ArabicFixture",
            fontfile=str(Path(candidates[0])),
        )
        data = doc.tobytes()
        doc.close()

        result = inspect_pdf_font_encodings(data)
        self.assertGreaterEqual(result["font_count"], 1)
        font = next(item for item in result["fonts"] if item["font_subtype"] == "/Type0")
        self.assertTrue(font["descendant_font_details"])
        descendant = font["descendant_font_details"][0]
        self.assertTrue(descendant["subtype"])
        self.assertTrue(descendant["cid_system_info"])
        self.assertIn(
            descendant["cid_to_gid_map_kind"],
            {"identity", "stream_reference", "other", "absent_or_default"},
        )
        self.assertIn("default_width_dw", descendant)
        self.assertIn("widths_w", descendant)
        self.assertFalse(descendant["glyph_mapping_resolved"])
        self.assertIn("cid_to_gid_mapping_sample", descendant)
        self.assertIn("cid_to_gid_mapping_sample_truncated", descendant)
        self.assertIn("cid_to_gid_map_odd_byte_count", descendant)
        self.assertIn("cid_to_gid_map_malformed", descendant)
        if descendant["subtype"] == "/CIDFontType2":
            self.assertNotEqual(descendant["cid_to_gid_map_kind"], "not_applicable")
        else:
            self.assertEqual(descendant["cid_to_gid_map_kind"], "not_applicable")
            self.assertEqual(descendant["cid_to_gid_mapping_sample"], [])
        self.assertTrue(font["font_descriptor_xref"])
        self.assertTrue(font["embedded_font_streams"])
        self.assertFalse(result["arabic_editing_ready"])

    def test_reports_fonts_without_claiming_arabic_edit_readiness(self):
        result = inspect_pdf_font_encodings(self._pdf())
        self.assertEqual(result["mode"], "read_only_pdf_font_encoding_diagnostic")
        self.assertEqual(result["page_count"], 1)
        self.assertGreaterEqual(result["font_count"], 1)
        self.assertFalse(result["arabic_editing_ready"])
        self.assertFalse(result["glyph_to_cid_mapping_performed"])
        self.assertFalse(result["glyph_mapping_resolved"])
        self.assertFalse(result["pdf_modified"])
        self.assertFalse(result["pdf_written"])
        self.assertTrue(all("pages" in font for font in result["fonts"]))

    def test_reports_empty_document_font_inventory(self):
        doc = pymupdf.open()
        doc.new_page()
        data = doc.tobytes()
        doc.close()
        result = inspect_pdf_font_encodings(data)
        self.assertEqual(result["font_count"], 0)

    def test_rejects_invalid_or_empty_input(self):
        for data in (b"", b"not a pdf"):
            with self.subTest(data=data):
                with self.assertRaises(ValueError):
                    inspect_pdf_font_encodings(data)

    def test_rejects_malformed_pdf_with_header(self):
        with self.assertRaisesRegex(ValueError, "valid PDF"):
            inspect_pdf_font_encodings(b"%PDF-1.7\nthis is not a valid PDF structure")

    def test_enforces_configured_page_limit(self):
        doc = pymupdf.open()
        doc.new_page()
        doc.new_page()
        data = doc.tobytes()
        doc.close()
        with self.assertRaisesRegex(ValueError, "1 page"):
            inspect_pdf_font_encodings(data, max_pages=1)

    def test_rejects_invalid_page_limit(self):
        with self.assertRaisesRegex(ValueError, "positive integer"):
            inspect_pdf_font_encodings(self._pdf(), max_pages=0)

    def test_rejects_oversized_input(self):
        with self.assertRaisesRegex(ValueError, "50 MB"):
            inspect_pdf_font_encodings(b"%PDF-" + b"x" * (50 * 1024 * 1024))


if __name__ == "__main__":
    unittest.main()
