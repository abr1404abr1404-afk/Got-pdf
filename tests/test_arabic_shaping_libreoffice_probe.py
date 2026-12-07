"""Test-only LibreOffice/PDF export probe for Arabic Unicode mapping.

This is a comparison experiment, not a production dependency or export path.
"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
import unicodedata
from pathlib import Path

import pymupdf
from docx import Document
from docx.enum.text import WD_BREAK
from docx.shared import Inches, Pt
from docx.oxml import OxmlElement
from docx.oxml.ns import qn


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "arabic-shaping-cases.json"
FONT_NAME = "Noto Naskh Arabic"


def _normalize(value):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", value)).strip()


def _set_rtl(paragraph, run):
    p_pr = paragraph._p.get_or_add_pPr()
    bidi = OxmlElement("w:bidi")
    p_pr.append(bidi)
    r_pr = run._r.get_or_add_rPr()
    rtl = OxmlElement("w:rtl")
    r_pr.append(rtl)
    lang = OxmlElement("w:lang")
    lang.set(qn("w:val"), "ar-SA")
    lang.set(qn("w:bidi"), "ar-SA")
    r_pr.append(lang)
    r_fonts = r_pr.rFonts
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    for attr in ("ascii", "hAnsi", "cs", "eastAsia"):
        r_fonts.set(qn(f"w:{attr}"), FONT_NAME)


class LibreOfficeArabicPdfProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("soffice"):
            raise unittest.SkipTest("LibreOffice is not installed in this test environment")
        if not shutil.which("fc-match"):
            raise unittest.SkipTest("fontconfig is unavailable")
        if "Noto Naskh Arabic" not in subprocess.run(
            ["fc-match", FONT_NAME], check=True, capture_output=True, text=True
        ).stdout:
            raise unittest.SkipTest("Noto Naskh Arabic font is unavailable")
        cls.cases = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))["cases"]
        cls.temp = tempfile.TemporaryDirectory(prefix="alf-al-libreoffice-arabic-")
        root = Path(cls.temp.name)
        source = root / "arabic-probe.docx"
        out = root / "out"
        out.mkdir()
        doc = Document()
        section = doc.sections[0]
        section.top_margin = Inches(0.6)
        section.bottom_margin = Inches(0.6)
        section.left_margin = Inches(0.65)
        section.right_margin = Inches(0.65)

        for index, case in enumerate(cls.cases):
            if index:
                paragraph = doc.add_paragraph()
                paragraph.paragraph_format.page_break_before = True
            else:
                paragraph = doc.add_paragraph()
            paragraph.paragraph_format.space_after = Pt(8)
            paragraph.paragraph_format.line_spacing = 1.2
            run = paragraph.add_run()
            run.font.name = FONT_NAME
            run.font.size = Pt(14)
            _set_rtl(paragraph, run)
            pieces = case["text"].split("\n")
            for part_index, piece in enumerate(pieces):
                if part_index:
                    run.add_break(WD_BREAK.LINE)
                run.add_text(piece)

        doc.save(source)
        subprocess.run(
            ["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(out), str(source)],
            check=True, capture_output=True, text=True, timeout=90,
        )
        pdf_path = out / "arabic-probe.pdf"
        if not pdf_path.is_file():
            raise AssertionError("LibreOffice did not produce the expected PDF")
        cls.pdf = pymupdf.open(pdf_path)
        cls.extracted = [page.get_text("text", sort=False) for page in cls.pdf]
        cls.poppler_extracted = []
        if shutil.which("pdftotext"):
            for page_number in range(1, len(cls.pdf) + 1):
                result = subprocess.run(
                    ["pdftotext", "-enc", "UTF-8", "-f", str(page_number),
                     "-l", str(page_number), str(pdf_path), "-"],
                    check=True, capture_output=True, text=True, timeout=30,
                )
                cls.poppler_extracted.append(result.stdout)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "pdf"):
            cls.pdf.close()
        if hasattr(cls, "temp"):
            cls.temp.cleanup()

    def test_pdf_contains_one_page_per_logical_fixture(self):
        self.assertEqual(len(self.pdf), len(self.cases))

    def test_pdf_pages_render_and_embed_arabic_font(self):
        for page in self.pdf:
            pix = page.get_pixmap(matrix=pymupdf.Matrix(1, 1), alpha=False)
            self.assertGreater(pix.width, 100)
            self.assertGreater(pix.height, 100)
            self.assertTrue(page.get_fonts(full=True), "PDF page should reference embedded/used fonts")

    def test_poppler_extraction_is_recorded_independently(self):
        if not shutil.which("pdftotext"):
            self.skipTest("Poppler pdftotext is not installed")
        self.assertEqual(len(self.poppler_extracted), len(self.cases))
        diagnostics = []
        for index, (case, poppler_text) in enumerate(zip(self.cases, self.poppler_extracted)):
            pymupdf_text = self.extracted[index]
            expected = case["expected_logical_text"]
            diagnostics.append({
                "fixture": case["id"],
                "pymupdf_matches_logical_text": _normalize(pymupdf_text) == _normalize(expected),
                "poppler_matches_logical_text": _normalize(poppler_text) == _normalize(expected),
                "expected": expected,
                "pymupdf_extracted": pymupdf_text,
                "poppler_extracted": poppler_text,
            })
        print(
            "LibreOffice PDF independent text extraction diagnostics:",
            json.dumps(diagnostics, ensure_ascii=False, sort_keys=True),
        )

    def test_known_extraction_gaps_are_characterized(self):
        mismatches = {}
        for case, extracted in zip(self.cases, self.extracted):
            if _normalize(extracted) != _normalize(case["expected_logical_text"]):
                mismatches[case["id"]] = {
                    "expected": case["expected_logical_text"],
                    "extracted": extracted,
                }

        # LibreOffice renders the cases and produces a PDF, but PyMuPDF's
        # extraction order/text still diverges on complex RTL and mixed runs.
        # Keep this as an explicit research finding, not a false pass criterion.
        required_gaps = {
            "arabic-diacritics",
            "mixed-arabic-latin",
            "mixed-digit-systems",
            "multiline-mixed-script",
            "latin-and-symbol-fallback",
        }
        self.assertTrue(required_gaps.issubset(mismatches), json.dumps(
            mismatches, ensure_ascii=False, indent=2
        ))

