"""Isolated, test-only PDFium Arabic charcode writer probe.

This test intentionally does not register or enable an Arabic production path.
It exercises PDFium's experimental charcode and position APIs on a synthetic
Noto Naskh PDF, then checks page integrity and independent text extraction.
"""
import ctypes
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

FONT_PATH = Path("/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf")
SOURCE_TEXT = "مرحبا بالعالم"


class PdfiumArabicCharcodeSpikeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import numpy
            import pymupdf
            import pypdfium2
            import uharfbuzz  # noqa: F401
        except ImportError as exc:
            raise unittest.SkipTest("Optional NumPy, PyMuPDF, PDFium, and HarfBuzz are required.") from exc
        cls.numpy = numpy
        cls.pymupdf = pymupdf
        cls.pypdfium2 = pypdfium2
        from pdf_arabic_shaping_lab import shape_arabic_text
        from pdf_glyph_mapping import inspect_pdf_mapping_for_shaped_glyphs
        cls.shape = staticmethod(shape_arabic_text)
        cls.inspect_mapping = staticmethod(inspect_pdf_mapping_for_shaped_glyphs)

    def test_charcodes_and_harfbuzz_positions_reopen_but_unicode_gate_stays_blocked(self):
        if not FONT_PATH.is_file():
            self.skipTest("Noto Naskh Arabic fixture font is unavailable.")
        raw = self.pypdfium2.raw
        if not callable(getattr(raw, "FPDFText_SetCharcodes", None)):
            self.skipTest("This PDFium build does not expose experimental SetCharcodes.")
        if not callable(getattr(raw, "FPDFText_SetPositions", None)):
            self.skipTest("This PDFium build does not expose experimental SetPositions.")

        font_bytes = FONT_PATH.read_bytes()
        source_document = self.pymupdf.open()
        source_page = source_document.new_page(width=500, height=180)
        source_page.insert_text(
            (350, 100), SOURCE_TEXT, fontname="ArabicSpike",
            fontfile=str(FONT_PATH), fontsize=24,
        )
        source_pdf = source_document.tobytes()
        font_xref = next(item[0] for item in source_page.get_fonts(full=True) if item[3])
        source_pixmap = source_page.get_pixmap(alpha=False)
        source_pixels = self.numpy.frombuffer(source_pixmap.samples, dtype=self.numpy.uint8).copy()
        page_size = (source_page.rect.width, source_page.rect.height)
        source_document.close()

        shaped = self.shape(font_bytes, SOURCE_TEXT)
        mapping = self.inspect_mapping(source_pdf, font_xref, shaped["glyphs"], font_bytes)
        self.assertTrue(mapping["glyph_id_compatibility_complete"])
        self.assertTrue(mapping["candidate_mapping_complete"])
        charcodes = [item["candidates"][0]["charcode"] for item in mapping["glyphs"]]
        self.assertEqual(len(charcodes), shaped["glyph_count"])
        self.assertTrue(all(item["x_offset"] == 0 and item["y_offset"] == 0
                            and item["y_advance"] == 0 for item in shaped["glyphs"]))
        font_size = 24.0
        positions = []
        pen_x = 0.0
        for glyph in shaped["glyphs"][:-1]:
            pen_x -= glyph["x_advance"] * font_size / shaped["font_upem"]
            positions.append(pen_x)
        total_advance = sum(item["x_advance"] for item in shaped["glyphs"])
        total_advance = total_advance * font_size / shaped["font_upem"]

        pdfium_document = self.pypdfium2.PdfDocument(source_pdf)
        try:
            page = pdfium_document[0]
            textpage = page.get_textpage()
            objects = list(page.get_objects(
                filter=[raw.FPDF_PAGEOBJ_TEXT], max_depth=0, textpage=textpage
            ))
            self.assertEqual(len(objects), 1)
            bounds = objects[0].get_bounds()
            matrix = objects[0].get_matrix()
            objects[0].set_matrix(self.pypdfium2.PdfMatrix(
                matrix.a, matrix.b, matrix.c, matrix.d,
                matrix.e + total_advance, matrix.f,
            ))
            code_array = (ctypes.c_uint32 * len(charcodes))(*charcodes)
            position_array = (ctypes.c_float * len(positions))(*positions)
            changed = raw.FPDFText_SetCharcodes(objects[0].raw, code_array, len(charcodes))
            self.assertTrue(changed)
            positioned = raw.FPDFText_SetPositions(objects[0].raw, position_array, len(positions))
            self.assertTrue(positioned)
            page.gen_content()
            textpage.close()
            output = io.BytesIO()
            pdfium_document.save(output)
            edited_pdf = output.getvalue()
        finally:
            pdfium_document.close()

        self.assertTrue(edited_pdf.startswith(b"%PDF-"))
        self.assertNotEqual(edited_pdf, source_pdf)
        reopened = self.pymupdf.open(stream=edited_pdf, filetype="pdf")
        try:
            edited_page = reopened[0]
            self.assertEqual(page_size, (edited_page.rect.width, edited_page.rect.height))
            pymupdf_text = edited_page.get_text()
            edited_pixmap = edited_page.get_pixmap(alpha=False)
            edited_pixels = self.numpy.frombuffer(edited_pixmap.samples, dtype=self.numpy.uint8).copy()
            self.assertEqual(source_pixels.shape, edited_pixels.shape)
            channels = edited_pixmap.n
            before = source_pixels.reshape(edited_pixmap.height, edited_pixmap.width, channels)
            after = edited_pixels.reshape(edited_pixmap.height, edited_pixmap.width, channels)
            changed_pixels = self.numpy.any(before != after, axis=2)
            x0, y0, x1, y1 = bounds
            margin = 5
            allowed = (
                max(0, int(x0) - margin),
                max(0, int(edited_page.rect.height - y1) - margin),
                min(edited_pixmap.width, int(x1) + margin),
                min(edited_pixmap.height, int(edited_page.rect.height - y0) + margin),
            )
            mask = self.numpy.zeros(changed_pixels.shape, dtype=bool)
            mask[allowed[1]:allowed[3], allowed[0]:allowed[2]] = True
            outside_changes = int(self.numpy.count_nonzero(changed_pixels & ~mask))
            total_changed = int(self.numpy.count_nonzero(changed_pixels))
            page_count = reopened.page_count
        finally:
            reopened.close()

        pdfium_reopened = self.pypdfium2.PdfDocument(edited_pdf)
        try:
            page = pdfium_reopened[0]
            textpage = page.get_textpage()
            pdfium_text = textpage.get_text_range()
            textpage.close()
            page.close()
        finally:
            pdfium_reopened.close()

        poppler_text = None
        if shutil.which("pdftotext"):
            with tempfile.NamedTemporaryFile(suffix=".pdf") as pdf_file:
                pdf_file.write(edited_pdf)
                pdf_file.flush()
                completed = subprocess.run(
                    ["pdftotext", "-enc", "UTF-8", "-nopgbrk", pdf_file.name, "-"],
                    check=True, capture_output=True, text=True, timeout=20,
                )
                poppler_text = completed.stdout

        # Preserve the measurements in the unittest result for reproducibility.
        print({
            "glyph_count": len(charcodes),
            "positions_count": len(positions),
            "page_count": page_count,
            "changed_pixels": total_changed,
            "changed_pixels_outside_text_bounds": outside_changes,
            "pymupdf_text": pymupdf_text,
            "pdfium_text": pdfium_text,
            "poppler_text": poppler_text,
        })
        self.assertEqual(page_count, 1)
        self.assertEqual(outside_changes, 0, "PDFium changed rendered pixels outside the selected object bounds.")
        # Extraction engines currently disagree on this shaped-GID serialization.
        # Keep the experiment blocked until all independent outputs pass Unicode checks.
        normalize = lambda value: " ".join(value.replace("\xa0", " ").split())
        outputs = [normalize(pymupdf_text), normalize(pdfium_text)]
        if poppler_text is not None:
            outputs.append(normalize(poppler_text))
        roundtrip_flags = [value == SOURCE_TEXT for value in outputs]
        self.assertFalse(all(roundtrip_flags), "If all extractors now pass, review and tighten the release gate.")


if __name__ == "__main__":
    unittest.main()
