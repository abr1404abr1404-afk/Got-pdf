"""Isolated PyMuPDF Story prototype for Arabic/mixed-script PDF text.

This is an experiment only. It is not imported by production code and does not
change the browser Canvas/PNG overlay export path.
"""
import html
import json
import re
import unittest
import unicodedata
from pathlib import Path

import pymupdf


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "arabic-shaping-cases.json"
FONT_PATH = Path("/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf")
PAGE_RECT = pymupdf.Rect(36, 36, 559, 806)


def _logical_normalize(value):
    value = unicodedata.normalize("NFC", value)
    return re.sub(r"\s+", " ", value).strip()


def _build_experimental_pdf(cases):
    if not hasattr(pymupdf.Page, "insert_htmlbox"):
        raise RuntimeError("This PyMuPDF build does not expose Page.insert_htmlbox().")
    if not FONT_PATH.is_file():
        raise RuntimeError(f"Expected CI Arabic font is missing: {FONT_PATH}")

    archive = pymupdf.Archive(str(FONT_PATH.parent))
    doc = pymupdf.open()
    diagnostics = []
    try:
        for case in cases:
            page = doc.new_page(width=595, height=842)
            safe_text = html.escape(case["text"]).replace("\n", "<br/>")
            markup = (
                '<div dir="rtl" lang="ar" class="sample">'
                f"{safe_text}"
                "</div>"
            )
            css = """
                @font-face {
                    font-family: "AlFaqiNotoNaskh";
                    src: url("NotoNaskhArabic-Regular.ttf");
                }
                .sample {
                    font-family: "AlFaqiNotoNaskh";
                    font-size: 17pt;
                    line-height: 1.8;
                    direction: rtl;
                    text-align: right;
                    color: #111111;
                }
            """
            spare_height, scale = page.insert_htmlbox(
                PAGE_RECT, markup, css=css, archive=archive,
                scale_low=0.75,
            )
            if spare_height < 0:
                raise AssertionError(f"Story layout failed for fixture {case['id']}")
            diagnostics.append({
                "id": case["id"],
                "spare_height": spare_height,
                "scale": scale,
                "extracted": page.get_text("text", sort=False),
                "logical_text_matches": _logical_normalize(page.get_text("text", sort=False)) == _logical_normalize(case["expected_logical_text"]),
                "fonts": page.get_fonts(full=True),
                "rendered_area": page.get_pixmap(matrix=pymupdf.Matrix(1, 1), alpha=False).width,
            })
        return doc.tobytes(garbage=4, deflate=True), diagnostics
    finally:
        doc.close()


class ArabicShapingPrototypeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with FIXTURE_PATH.open("r", encoding="utf-8") as handle:
            cls.cases = json.load(handle)["cases"]
        cls.pdf_bytes, cls.diagnostics = _build_experimental_pdf(cls.cases)

    def test_story_prototype_builds_every_fixture_without_overflow(self):
        self.assertEqual(len(self.diagnostics), len(self.cases))
        for item in self.diagnostics:
            with self.subTest(case=item["id"]):
                self.assertGreaterEqual(item["spare_height"], 0)
                self.assertGreater(item["scale"], 0)
                self.assertGreater(item["rendered_area"], 0)

    def test_arabic_font_is_embedded_in_each_generated_page(self):
        for item in self.diagnostics:
            with self.subTest(case=item["id"]):
                font_names = " ".join(str(font) for font in item["fonts"])
                self.assertTrue(
                    "NotoNaskh" in font_names or "Noto Naskh" in font_names,
                    f"Expected embedded Noto Naskh font, got: {font_names}",
                )

    def test_known_logical_unicode_extraction_gap_remains_blocking(self):
        # PyMuPDF Story currently renders shaped glyphs, but its extracted text
        # can contain presentation forms / glyph-code artifacts rather than the
        # original logical Unicode sequence. Keep this a visible release gate.
        mismatches = [
            item["id"] for item in self.diagnostics
            if not item["logical_text_matches"]
        ]
        self.assertTrue(
            mismatches,
            "Extraction behavior changed; reassess this gate before approving vector export.",
        )

    def test_generated_pdf_reopens_and_renders_with_all_pages(self):
        with pymupdf.open(stream=self.pdf_bytes, filetype="pdf") as reopened:
            self.assertEqual(reopened.page_count, len(self.cases))
            for page in reopened:
                pix = page.get_pixmap(matrix=pymupdf.Matrix(1, 1), alpha=False)
                self.assertGreater(pix.width, 500)
                self.assertGreater(pix.height, 700)
                self.assertTrue(page.get_text("text").strip())
                self.assertTrue(any(channel < 245 for channel in pix.samples))


if __name__ == "__main__":
    unittest.main()
