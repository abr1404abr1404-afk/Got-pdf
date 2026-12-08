import io
import unittest

from docx import Document
from PIL import Image
import pymupdf

from pdf_to_docx import (
    analyze_pdf_docx_quality,
    count_pdf_image_placements,
    create_ocr_docx,
    extract_pdf_image_regions,
    extract_pdf_vector_artwork,
)


class OcrDocxPageGeometryTests(unittest.TestCase):
    def test_each_source_page_keeps_its_own_physical_dimensions(self):
        pages = [
            {
                "page_width_pt": 595.28,
                "page_height_pt": 841.89,
                "image_width": 1190,
                "image_height": 1684,
                "direction": "rtl",
                "lines": [{"text": "الصفحة الأولى", "bbox": [40, 60, 400, 90]}],
            },
            {
                "page_width_pt": 612,
                "page_height_pt": 792,
                "image_width": 1224,
                "image_height": 1584,
                "direction": "rtl",
                "lines": [{"text": "الصفحة الثانية", "bbox": [40, 60, 400, 90]}],
            },
        ]

        output = create_ocr_docx(pages)
        document = Document(io.BytesIO(output))

        self.assertEqual(len(document.sections), 2)
        self.assertAlmostEqual(document.sections[0].page_width.pt, 595.28, places=1)
        self.assertAlmostEqual(document.sections[0].page_height.pt, 841.89, places=1)
        self.assertAlmostEqual(document.sections[1].page_width.pt, 612, places=1)
        self.assertAlmostEqual(document.sections[1].page_height.pt, 792, places=1)
        self.assertEqual(
            [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()],
            ["الصفحة الأولى", "الصفحة الثانية"],
        )

    def test_interstitial_spanning_layout_uses_reading_order_fallback(self):
        page = {
            "page_width_pt": 595.28,
            "page_height_pt": 841.89,
            "image_width": 1190,
            "image_height": 1684,
            "direction": "rtl",
            "column_layout": True,
            "layout": {"column_count": 2, "interstitial_spanning": True},
            "lines": [
                {"text": "يسار أعلى", "bbox": [40, 70, 300, 90], "column": 2, "reading_order": 4},
                {"text": "يمين أعلى", "bbox": [700, 70, 1100, 90], "column": 1, "reading_order": 2},
                {"text": "عنوان عريض", "bbox": [40, 130, 1100, 160], "column": 0, "reading_order": 5},
                {"text": "يسار أسفل", "bbox": [40, 190, 300, 210], "column": 2, "reading_order": 7},
                {"text": "يمين أسفل", "bbox": [700, 190, 1100, 210], "column": 1, "reading_order": 6},
            ],
        }
        document = Document(io.BytesIO(create_ocr_docx([page])))
        paragraphs = [p.text for p in document.paragraphs if p.text.strip()]
        self.assertEqual(paragraphs, [
            "يمين أعلى", "يسار أعلى", "عنوان عريض", "يمين أسفل", "يسار أسفل"
        ])

    def test_explicit_column_reading_order_is_preserved_in_word(self):
        page = {
            "page_width_pt": 595.28,
            "page_height_pt": 841.89,
            "image_width": 1190,
            "image_height": 1684,
            "direction": "rtl",
            "lines": [
                {"text": "يسار أعلى", "bbox": [40, 100, 300, 130], "column": 2, "reading_order": 3},
                {"text": "يمين أعلى", "bbox": [700, 100, 1100, 130], "column": 1, "reading_order": 1},
                {"text": "يمين أسفل", "bbox": [700, 180, 1100, 210], "column": 1, "reading_order": 2},
                {"text": "يسار أسفل", "bbox": [40, 180, 300, 210], "column": 2, "reading_order": 4},
            ],
        }

        document = Document(io.BytesIO(create_ocr_docx([page])))
        paragraphs = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]

        self.assertEqual(paragraphs, ["يمين أعلى", "يمين أسفل", "يسار أعلى", "يسار أسفل"])


class PdfImageTransferTests(unittest.TestCase):
    @staticmethod
    def _sample_png():
        image = Image.new("RGB", (40, 30), (25, 140, 95))
        output = io.BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()

    def test_repeated_visible_image_occurrences_transfer_to_word(self):
        source = pymupdf.open()
        page = source.new_page(width=400, height=500)
        page.insert_text(
            (20, 220),
            "Visible image occurrences should remain independently represented in the editable Word output.",
            fontsize=12,
        )
        image_bytes = self._sample_png()
        image_xref = page.insert_image(
            pymupdf.Rect(25, 40, 105, 100), stream=image_bytes
        )
        page.insert_image(
            pymupdf.Rect(270, 40, 350, 100), xref=image_xref
        )

        self.assertEqual(count_pdf_image_placements(page), 2)
        extracted = extract_pdf_image_regions(page, scale=1.0)
        self.assertEqual(extracted["detected_count"], 2)
        self.assertEqual(extracted["exported_count"], 2)
        self.assertEqual(extracted["skipped_count"], 0)

        source_bytes = source.tobytes()
        output = create_ocr_docx([{
            "page_width_pt": 400,
            "page_height_pt": 500,
            "image_width": 400,
            "image_height": 500,
            "direction": "ltr",
            "lines": [{
                "text": "Visible image occurrences should remain independently represented in the editable Word output.",
                "bbox": [20, 200, 380, 230],
            }],
            "images": extracted["images"],
        }])
        document = Document(io.BytesIO(output))
        self.assertEqual(len(document.inline_shapes), 2)

        quality = analyze_pdf_docx_quality(source_bytes, output)
        self.assertEqual(quality["source_image_count"], 2)
        self.assertEqual(quality["source_image_resource_count"], 1)
        self.assertEqual(quality["output_image_count"], 2)
        self.assertNotIn("صور المصدر", quality["quality_warning"])
        source.close()

    def test_full_page_scan_background_is_not_counted_as_lost_illustration(self):
        source = pymupdf.open()
        page = source.new_page(width=400, height=500)
        # Match image and page aspect ratios so the PDF image occurrence covers
        # the entire page, rather than a centered letterboxed rectangle.
        scan = Image.new("RGB", (400, 500), (245, 245, 245))
        scan_bytes = io.BytesIO()
        scan.save(scan_bytes, format="PNG")
        page.insert_image(pymupdf.Rect(0, 0, 400, 500), stream=scan_bytes.getvalue())

        self.assertEqual(count_pdf_image_placements(page), 0)
        extracted = extract_pdf_image_regions(page, scale=1.0)
        self.assertEqual(extracted["detected_count"], 0)
        self.assertEqual(extracted["exported_count"], 0)
        source.close()

    def test_positioned_image_occurrences_do_not_consume_text_flow_space(self):
        source = pymupdf.open()
        page = source.new_page(width=400, height=500)
        page.insert_text((20, 220), "Two positioned PDF images should remain separate pictures.", fontsize=12)
        image_bytes = self._sample_png()
        image_xref = page.insert_image(
            pymupdf.Rect(25, 40, 105, 100), stream=image_bytes
        )
        page.insert_image(
            pymupdf.Rect(270, 140, 350, 200), xref=image_xref
        )
        extracted = extract_pdf_image_regions(page, scale=1.0)
        self.assertEqual(extracted["exported_count"], 2)
        output = create_ocr_docx([{
            "page_width_pt": 400,
            "page_height_pt": 500,
            "image_width": 400,
            "image_height": 500,
            "direction": "ltr",
            "lines": [{"text": "Two positioned PDF images should remain separate pictures.",
                       "bbox": [20, 200, 380, 230]}],
            "images": extracted["images"],
            "positioned_images": True,
        }])
        document = Document(io.BytesIO(output))
        from docx.oxml.ns import qn
        anchors = [
            node for node in document.element.body.iter(qn("wp:anchor"))
            if any(True for _ in node.iter(qn("a:blip")))
        ]
        self.assertEqual(len(anchors), 2)
        self.assertEqual(len(document.inline_shapes), 0)
        quality = analyze_pdf_docx_quality(source.tobytes(), output)
        self.assertEqual(quality["output_image_count"], 2)
        source.close()

    def test_vector_overlay_reports_unsupported_drawing_without_exporting_partial_artwork(self):
        from types import SimpleNamespace

        page = SimpleNamespace(
            rect=pymupdf.Rect(0, 0, 100, 100),
            get_drawings=lambda: [{
                "items": [("unsupported-path-operator",)],
                "color": (0, 0, 0),
                "fill": None,
            }],
        )

        report = extract_pdf_vector_artwork(page, scale=1.0)

        self.assertFalse(report["complete"])
        self.assertIsNone(report["data"])
        self.assertEqual(report["exported_count"], 0)
        self.assertEqual(report["skipped_count"], 1)
        self.assertEqual(report["failure_reason"], "unsupported_or_invalid_drawing")


    def test_vector_drawing_artwork_is_transparent_and_positioned_behind_text(self):
        source = pymupdf.open()
        page = source.new_page(width=400, height=500)
        shape = page.new_shape()
        shape.draw_rect(pymupdf.Rect(20, 30, 180, 130))
        shape.finish(color=(0.0, 0.4, 0.2), fill=(0.0, 0.7, 0.4), width=2)
        shape.commit()
        shape = page.new_shape()
        shape.draw_bezier(
            pymupdf.Point(30, 180), pymupdf.Point(80, 140),
            pymupdf.Point(150, 230), pymupdf.Point(210, 180),
        )
        shape.finish(color=(0.1, 0.2, 0.8), width=2)
        shape.commit()

        vector_report = extract_pdf_vector_artwork(page, scale=1.0)
        self.assertTrue(vector_report["complete"])
        self.assertEqual(vector_report["detected_count"], 2)
        self.assertEqual(vector_report["exported_count"], 2)
        self.assertEqual(vector_report["skipped_count"], 0)
        self.assertIsInstance(vector_report["data"], bytes)

        overlay = Image.open(io.BytesIO(vector_report["data"])).convert("RGBA")
        self.assertEqual(overlay.getpixel((0, 0))[3], 0)
        self.assertGreater(overlay.getpixel((40, 50))[3], 0)

        output = create_ocr_docx([{
            "page_width_pt": 400,
            "page_height_pt": 500,
            "image_width": 400,
            "image_height": 500,
            "direction": "ltr",
            "lines": [{"text": "Editable text remains separate from vector artwork.",
                       "bbox": [20, 200, 360, 230]}],
            "images": [],
            "vector_artwork": vector_report["data"],
            "positioned_images": True,
        }])
        document = Document(io.BytesIO(output))
        from docx.oxml.ns import qn
        overlays = []
        for anchor in document.element.body.iter(qn("wp:anchor")):
            doc_properties = anchor.find(qn("wp:docPr"))
            if (doc_properties is not None
                    and doc_properties.get("descr") == "PDF vector artwork overlay"):
                overlays.append(anchor)
        self.assertEqual(len(overlays), 1)
        self.assertEqual(len(document.inline_shapes), 0)
        self.assertTrue(any(
            paragraph.text == "Editable text remains separate from vector artwork."
            for paragraph in document.paragraphs
        ))
        quality = analyze_pdf_docx_quality(source.tobytes(), output)
        self.assertEqual(quality["source_vector_drawing_count"], 2)
        self.assertEqual(quality["source_vector_drawing_page_count"], 1)
        self.assertEqual(quality["output_vector_artwork_count"], 1)
        self.assertEqual(quality["output_image_count"], 0)
        source.close()


if __name__ == "__main__":
    unittest.main()
