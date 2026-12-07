import io
import unittest

from docx import Document

from pdf_to_docx import create_ocr_docx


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


if __name__ == "__main__":
    unittest.main()
