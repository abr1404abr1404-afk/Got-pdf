import io
import unittest
from unittest.mock import patch

import pymupdf
from docx import Document

from pdf_to_docx import convert_pdf_to_docx, analyze_pdf_docx_quality, _apply_arabic_direction, _docx_text_parts


class PdfToDocxTests(unittest.TestCase):
    def test_converts_selectable_text_to_valid_docx(self):
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 100), "Editable PDF to Word", fontsize=16)
        source = doc.tobytes()
        doc.close()
        result = convert_pdf_to_docx(source)
        converted = Document(io.BytesIO(result))
        text = "\n".join(paragraph.text for paragraph in converted.paragraphs)
        self.assertIn("Editable PDF to Word", text)


    def test_quality_report_measures_text_and_tables(self):
        source_doc = pymupdf.open()
        page = source_doc.new_page()
        page.insert_text((72, 100), "Arabic quality report 123", fontsize=12)
        source = source_doc.tobytes()
        source_doc.close()

        output_doc = Document()
        output_doc.add_paragraph("Arabic quality report 123")
        table = output_doc.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Name"
        table.cell(0, 1).text = "Value"
        buffer = io.BytesIO()
        output_doc.save(buffer)

        report = analyze_pdf_docx_quality(source, buffer.getvalue())

        self.assertEqual(report["analysis_status"], "ok")
        self.assertTrue(report["source_extractable"])
        self.assertEqual(report["text_coverage_percent"], 100.0)
        self.assertEqual(report["output_table_count"], 1)
        self.assertEqual(report["output_paragraph_count"], 3)
        self.assertGreater(report["source_word_count"], 0)
        # The fixture adds table-only words not present in the PDF text;
        # coverage is complete, but precision correctly flags the extra content.
        self.assertEqual(report["quality_status"], "needs_review")
        self.assertLess(report["text_precision_percent"], 95)
        self.assertIn("مطابقة النص", report["quality_warning"])


    def test_quality_report_flags_source_images_missing_from_docx(self):
        from PIL import Image

        image_buffer = io.BytesIO()
        Image.new("RGB", (32, 32), "white").save(image_buffer, format="PNG")
        source_doc = pymupdf.open()
        page = source_doc.new_page()
        page.insert_text((72, 100), "image preservation check", fontsize=12)
        page.insert_image(pymupdf.Rect(72, 120, 104, 152), stream=image_buffer.getvalue())
        source = source_doc.tobytes()
        source_doc.close()

        output_doc = Document()
        output_doc.add_paragraph("image preservation check")
        buffer = io.BytesIO()
        output_doc.save(buffer)

        report = analyze_pdf_docx_quality(source, buffer.getvalue())
        self.assertEqual(report["source_image_count"], 1)
        self.assertEqual(report["output_image_count"], 0)
        self.assertEqual(report["quality_status"], "needs_review")
        self.assertIn("صور المصدر", report["quality_warning"])


    def test_quality_report_flags_missing_text_and_low_retention(self):
        source_doc = pymupdf.open()
        page = source_doc.new_page()
        page.insert_text((72, 100), "alpha beta gamma delta epsilon", fontsize=12)
        source = source_doc.tobytes()
        source_doc.close()

        output_doc = Document()
        output_doc.add_paragraph("alpha beta")
        buffer = io.BytesIO()
        output_doc.save(buffer)

        report = analyze_pdf_docx_quality(source, buffer.getvalue())
        self.assertEqual(report["quality_status"], "needs_review")
        self.assertIn("تغطية النص", report["quality_warning"])
        self.assertLess(report["text_coverage_percent"], 95)


    def test_quality_report_detects_word_order_changes(self):
        source_doc = pymupdf.open()
        page = source_doc.new_page()
        page.insert_text((72, 100), "alpha beta gamma delta", fontsize=12)
        source = source_doc.tobytes()
        source_doc.close()

        output_doc = Document()
        output_doc.add_paragraph("gamma delta alpha beta")
        buffer = io.BytesIO()
        output_doc.save(buffer)

        report = analyze_pdf_docx_quality(source, buffer.getvalue())

        self.assertEqual(report["text_coverage_percent"], 100.0)
        self.assertEqual(report["text_precision_percent"], 100.0)
        self.assertLess(report["text_order_similarity_percent"], 90.0)
        self.assertEqual(report["quality_status"], "needs_review")
        self.assertIn("ترتيب النص", report["quality_warning"])

    def test_long_document_order_similarity_avoids_sparse_sample_drift(self):
        from pdf_to_docx import _bounded_sequence_similarity

        source = ["المادة-" + str(index) for index in range(5200)]
        score, method = _bounded_sequence_similarity(source, list(source), max_tokens=10000)
        self.assertEqual(score, 100.0)
        self.assertEqual(method, "chunked")

        slightly_edited = list(source)
        slightly_edited[2400] = "تعديل"
        edited_score, edited_method = _bounded_sequence_similarity(source, slightly_edited, max_tokens=10000)
        self.assertEqual(edited_method, "chunked")
        self.assertGreater(edited_score, 99.0)

        reordered = list(reversed(source))
        reordered_score, reordered_method = _bounded_sequence_similarity(source, reordered, max_tokens=10000)
        self.assertEqual(reordered_method, "chunked")
        self.assertLess(reordered_score, 90.0)

    def test_very_long_document_order_metric_uses_contiguous_bounded_windows(self):
        from pdf_to_docx import _bounded_sequence_similarity

        source = ["word-" + str(index) for index in range(12050)]
        score, method = _bounded_sequence_similarity(source, list(source), max_tokens=10000)
        self.assertEqual(score, 100.0)
        self.assertEqual(method, "bounded_chunks")

    def test_quality_report_does_not_double_count_merged_table_cells(self):
        source_doc = pymupdf.open()
        page = source_doc.new_page()
        page.insert_text((72, 100), "Name Value", fontsize=12)
        source = source_doc.tobytes()
        source_doc.close()

        output_doc = Document()
        table = output_doc.add_table(rows=1, cols=2)
        merged = table.cell(0, 0).merge(table.cell(0, 1))
        merged.text = "Name Value"

        parts = _docx_text_parts(output_doc)
        self.assertEqual(parts, ["Name Value"])
        buffer = io.BytesIO()
        output_doc.save(buffer)
        report = analyze_pdf_docx_quality(source, buffer.getvalue())

        self.assertEqual(report["output_word_count"], 2)
        self.assertEqual(report["matched_word_count"], 2)
        self.assertEqual(report["text_precision_percent"], 100.0)


    def test_docx_text_parts_respect_explicit_ltr_table_direction(self):
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        document = Document()
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "left column"
        table.cell(0, 1).text = "right column"
        bidi = OxmlElement("w:bidiVisual")
        bidi.set(qn("w:val"), "0")
        table._tbl.tblPr.append(bidi)

        self.assertEqual(
            [part for part in _docx_text_parts(document) if part.strip()],
            ["left column", "right column"],
        )

    def test_docx_text_parts_follow_rtl_visual_table_cell_order(self):
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        document = Document()
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "العمود الأيمن"
        table.cell(0, 1).text = "العمود الأيسر"
        bidi = OxmlElement("w:bidiVisual")
        bidi.set(qn("w:val"), "1")
        table._tbl.tblPr.append(bidi)

        self.assertEqual(
            [part for part in _docx_text_parts(document) if part.strip()],
            ["العمود الأيسر", "العمود الأيمن"],
        )

    def test_docx_text_parts_preserve_paragraph_table_interleaving(self):
        document = Document()
        document.add_paragraph("before table")
        outer = document.add_table(rows=1, cols=1)
        cell = outer.cell(0, 0)
        cell.paragraphs[0].text = "inside outer table"
        nested = cell.add_table(rows=1, cols=1)
        nested.cell(0, 0).text = "inside nested table"
        cell.add_paragraph("after nested table")
        document.add_paragraph("after table")

        parts = [part for part in _docx_text_parts(document) if part.strip()]
        self.assertEqual(parts, [
            "before table",
            "inside outer table",
            "inside nested table",
            "after nested table",
            "after table",
        ])

    def test_quality_report_counts_nested_tables_and_text(self):
        source_doc = pymupdf.open()
        page = source_doc.new_page()
        page.insert_text((72, 100), "Outer Inner Arabic", fontsize=12)
        source = source_doc.tobytes()
        source_doc.close()

        output_doc = Document()
        outer = output_doc.add_table(rows=1, cols=1)
        outer.cell(0, 0).text = "Outer"
        nested = outer.cell(0, 0).add_table(rows=1, cols=1)
        nested.cell(0, 0).text = "Inner Arabic"

        parts = _docx_text_parts(output_doc)
        self.assertEqual(" ".join(parts).split(), ["Outer", "Inner", "Arabic"])
        buffer = io.BytesIO()
        output_doc.save(buffer)
        report = analyze_pdf_docx_quality(source, buffer.getvalue())

        self.assertEqual(report["output_table_count"], 2)
        self.assertEqual(report["output_paragraph_count"], 3)
        self.assertEqual(report["output_word_count"], 3)
        self.assertEqual(report["text_coverage_percent"], 100.0)
        self.assertEqual(report["text_precision_percent"], 100.0)

    def test_quality_report_marks_scanned_pdf_without_extractable_text(self):
        source_doc = pymupdf.open()
        source_doc.new_page()
        source = source_doc.tobytes()
        source_doc.close()

        output_doc = Document()
        output_doc.add_paragraph("OCR text")
        buffer = io.BytesIO()
        output_doc.save(buffer)

        report = analyze_pdf_docx_quality(source, buffer.getvalue())

        self.assertEqual(report["analysis_status"], "no_extractable_source_text")
        self.assertIsNone(report["text_coverage_percent"])
        self.assertFalse(report["source_extractable"])
        self.assertEqual(report["quality_status"], "needs_review")
        self.assertIn("ممسوحًا ضوئيًا", report["quality_warning"])


    def test_quality_report_uses_ocr_source_text_for_scanned_pdf(self):
        source_doc = pymupdf.open()
        source_doc.new_page()
        source = source_doc.tobytes()
        source_doc.close()

        output_doc = Document()
        output_doc.add_paragraph("المجلس نص قابل للتحرير")
        buffer = io.BytesIO()
        output_doc.save(buffer)

        report = analyze_pdf_docx_quality(
            source, buffer.getvalue(), source_text_override="المجلس نص قابل للتحرير"
        )

        self.assertEqual(report["analysis_status"], "ok")
        self.assertEqual(report["source_text_basis"], "ocr-reconstruction")
        self.assertTrue(report["source_extractable"])
        self.assertEqual(report["text_coverage_percent"], 100.0)
        self.assertEqual(report["text_precision_percent"], 100.0)


    def test_arabic_paragraphs_get_word_rtl_metadata(self):
        from docx.oxml.ns import qn

        source = Document()
        source.add_paragraph("هذا نص عربي للاختبار")
        source.add_paragraph("English paragraph")
        buffer = io.BytesIO()
        source.save(buffer)

        result = _apply_arabic_direction(buffer.getvalue())
        converted = Document(io.BytesIO(result))
        arabic_ppr = converted.paragraphs[0]._p.pPr
        english_ppr = converted.paragraphs[1]._p.pPr

        self.assertIsNotNone(arabic_ppr.find(qn("w:bidi")))
        self.assertTrue(
            english_ppr is None or english_ppr.find(qn("w:bidi")) is None
        )


    def test_scanned_pdf_uses_ocr_and_creates_editable_rtl_word(self):
        from PIL import Image
        import main

        image_buffer = io.BytesIO()
        Image.new("RGB", (300, 420), "white").save(image_buffer, format="PNG")
        source_doc = pymupdf.open()
        page = source_doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=image_buffer.getvalue())
        source = source_doc.tobytes()
        source_doc.close()

        fake_ocr = {
            "engine": "tesseract",
            "image_width": 1488,
            "image_height": 2105,
            "lines": [{
                "text": "هذا نص عربي تجريبي",
                "confidence": 96.0,
                "bbox": [120, 180, 720, 230],
                "engine": "tesseract",
                "region": "body",
                "column": 1,
            }],
            "layout": {"direction": "rtl"},
        }
        with patch.object(main, "_hybrid", return_value=fake_ocr), patch.object(
            main, "_detect_tables", return_value=[]
        ):
            output, engine = main._convert_pdf_to_docx_adaptive(source)

        converted = Document(io.BytesIO(output))
        text = "\\n".join(paragraph.text for paragraph in converted.paragraphs)
        self.assertEqual(engine, "ocr-layout")
        self.assertIn("هذا نص عربي تجريبي", text)
        self.assertTrue(any(paragraph._p.pPr is not None for paragraph in converted.paragraphs))

    def test_ocr_docx_uses_explicit_rtl_reading_order(self):
        from pdf_to_docx import create_ocr_docx

        pages = [{
            "direction": "rtl",
            "dpi": 180,
            "lines": [
                {"text": "يسار أعلى", "bbox": [10, 80, 140, 100], "column": 2, "reading_order": 3},
                {"text": "يمين أعلى", "bbox": [260, 80, 390, 100], "column": 1, "reading_order": 1},
                {"text": "يسار أسفل", "bbox": [10, 130, 140, 150], "column": 2, "reading_order": 4},
                {"text": "يمين أسفل", "bbox": [260, 130, 390, 150], "column": 1, "reading_order": 2},
            ],
        }]
        converted = Document(io.BytesIO(create_ocr_docx(pages)))
        self.assertEqual(
            [paragraph.text for paragraph in converted.paragraphs],
            ["يمين أعلى", "يمين أسفل", "يسار أعلى", "يسار أسفل"],
        )

    def test_single_column_ocr_uses_geometric_order_and_rtl_right_anchor(self):
        from docx.oxml.ns import qn
        from pdf_to_docx import create_ocr_docx

        converted = Document(io.BytesIO(create_ocr_docx([{
            "direction": "rtl",
            "dpi": 240,
            "page_width_pt": 420,
            "page_height_pt": 595,
            "image_width": 1400,
            "image_height": 1983,
            "layout": {"column_count": 1},
            "lines": [
                {"text": "السطر الثاني", "bbox": [500, 400, 1100, 450], "reading_order": 1},
                {"text": "السطر الأول", "bbox": [500, 180, 1100, 230], "reading_order": 2},
            ],
        }])))
        paragraphs = [p for p in converted.paragraphs if p.text.strip()]

        self.assertEqual([p.text for p in paragraphs], ["السطر الأول", "السطر الثاني"])
        first_format = paragraphs[0].paragraph_format
        self.assertAlmostEqual(first_format.left_indent.pt if first_format.left_indent else 0, 0, delta=0.1)
        self.assertGreater(first_format.right_indent.pt, 0)
        self.assertIsNotNone(paragraphs[0]._p.pPr.find(qn("w:bidi")))


    def test_native_pdf_line_merge_keeps_columns_separate(self):
        import main

        lines = [
            {"text": "كلمة", "bbox": [100, 20, 150, 40], "column": 1, "region": "body", "direction": "rtl", "reading_order": 1},
            {"text": "أولى", "bbox": [40, 20, 90, 40], "column": 1, "region": "body", "direction": "rtl", "reading_order": 2},
            {"text": "عمود", "bbox": [300, 20, 360, 40], "column": 2, "region": "body", "direction": "rtl", "reading_order": 3},
        ]
        merged = main._merge_native_pdf_lines(lines)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0]["text"], "كلمة أولى")
        self.assertEqual(merged[1]["text"], "عمود")

    def test_native_simple_route_rejects_tables_and_multiple_columns(self):
        from types import SimpleNamespace
        import main

        page = SimpleNamespace(get_images=lambda full=True: [], find_tables=lambda: SimpleNamespace(tables=[]))
        simple = {"layout": {"column_count": 1}, "lines": [{"bbox": [1, 1, 20, 10], "text": "نص"}]}
        self.assertTrue(main._native_pdf_page_is_simple(page, simple))
        self.assertEqual(main._native_pdf_page_simple_rejection_reasons(page, simple), [])

        valid_table = SimpleNamespace(
            bbox=(10, 10, 110, 80),
            extract=lambda: [
                ["الاسم", "العمر"],
                ["علي", "12"],
            ],
        )
        table_page = SimpleNamespace(
            get_images=lambda full=True: [],
            find_tables=lambda: SimpleNamespace(tables=[valid_table]),
        )
        self.assertFalse(main._native_pdf_page_is_simple(table_page, simple))
        self.assertEqual(main._native_pdf_page_simple_rejection_reasons(table_page, simple), ["detected_tables"])
        multi_column = {"layout": {"column_count": 2}, "lines": simple["lines"]}
        self.assertFalse(main._native_pdf_page_is_simple(page, multi_column))
        self.assertEqual(main._native_pdf_page_simple_rejection_reasons(page, multi_column), ["multiple_columns"])

        vector_page = SimpleNamespace(
            get_images=lambda full=True: [],
            get_drawings=lambda: [{"type": "re", "rect": (10, 10, 80, 80)}],
            find_tables=lambda: SimpleNamespace(tables=[]),
        )
        self.assertFalse(main._native_pdf_page_is_simple(vector_page, simple))
        self.assertEqual(
            main._native_pdf_page_simple_rejection_reasons(vector_page, simple),
            ["vector_drawings"],
        )

    def test_native_pdf_table_extraction_preserves_rtl_cells_and_geometry(self):
        from types import SimpleNamespace
        import main

        table = SimpleNamespace(
            bbox=(10, 20, 110, 80),
            extract=lambda: [
                ["الاسم", "العمر"],
                ["علي", "12"],
            ],
        )
        page = SimpleNamespace(
            find_tables=lambda: SimpleNamespace(tables=[table])
        )
        tables = main._native_pdf_extract_tables(page, 2.0)

        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0]["bbox"], [20, 40, 220, 160])
        self.assertEqual(tables[0]["rows"], [["العمر", "الاسم"], ["12", "علي"]])
        self.assertEqual(tables[0]["direction"], "rtl")
        self.assertEqual(tables[0]["source"], "pymupdf-native-table")

    def test_native_pdf_table_extraction_ignores_invalid_or_empty_tables(self):
        from types import SimpleNamespace
        import main

        invalid = SimpleNamespace(bbox=(10, 10, 10, 50), extract=lambda: [["x", "y"]])
        empty = SimpleNamespace(bbox=(10, 10, 50, 50), extract=lambda: [["", None]])
        page = SimpleNamespace(
            find_tables=lambda: SimpleNamespace(tables=[invalid, empty])
        )
        self.assertEqual(main._native_pdf_extract_tables(page, 2.0), [])

    def test_native_pdf_table_extraction_rejects_paragraph_like_false_positives(self):
        from types import SimpleNamespace
        import main

        # These are the kinds of sparse one-cell rows PyMuPDF can return for
        # ordinary Arabic paragraph blocks and standalone article headings.
        paragraph_like = SimpleNamespace(
            bbox=(10, 10, 500, 240),
            extract=lambda: [
                ["", "فقرة عربية طويلة تشغل عرض الصفحة بالكامل"],
                ["", "عنوان المادة (22)"],
                ["", "فقرة عربية أخرى"],
                ["", "تكملة الفقرة"],
            ],
        )
        heading_like = SimpleNamespace(
            bbox=(10, 10, 200, 40),
            extract=lambda: [["", "المادة (22)"]],
        )
        page = SimpleNamespace(
            find_tables=lambda: SimpleNamespace(tables=[paragraph_like, heading_like])
        )

        self.assertEqual(main._native_pdf_extract_tables(page, 1.0), [])

    def test_native_simple_route_rejects_pages_with_images(self):
        from types import SimpleNamespace
        import main

        page = SimpleNamespace(get_images=lambda full=True: [(1,)], find_tables=lambda: SimpleNamespace(tables=[]))
        result = {"layout": {"column_count": 1}, "lines": [{"bbox": [1, 1, 20, 10], "text": "نص"}]}
        self.assertFalse(main._native_pdf_page_is_simple(page, result))

    def test_ocr_docx_preserves_source_pdf_page_dimensions(self):
        from pdf_to_docx import create_ocr_docx
        from docx.shared import Pt

        converted = Document(io.BytesIO(create_ocr_docx([{
            "direction": "rtl",
            "dpi": 240,
            "page_width_pt": 420,
            "page_height_pt": 595,
            "lines": [{
                "text": "مستند عربي",
                "bbox": [100, 100, 500, 150],
                "column": 1,
                "reading_order": 1,
            }],
        }])))
        section = converted.sections[0]
        self.assertAlmostEqual(section.page_width.pt, 420, delta=0.1)
        self.assertAlmostEqual(section.page_height.pt, 595, delta=0.1)
        self.assertAlmostEqual(section.top_margin.pt, 0, delta=0.1)
        self.assertAlmostEqual(section.right_margin.pt, 0, delta=0.1)

    def test_ocr_docx_reconstructs_detected_table_as_editable_word_table(self):
        from pdf_to_docx import create_ocr_docx

        converted = Document(io.BytesIO(create_ocr_docx([{
            "direction": "rtl",
            "page_width_pt": 420,
            "page_height_pt": 595,
            "image_width": 420,
            "image_height": 595,
            "lines": [
                {"text": "عنوان قبل الجدول", "bbox": [20, 20, 180, 40], "reading_order": 1},
                {"text": "اسم", "bbox": [250, 100, 300, 120], "reading_order": 2},
                {"text": "القيمة", "bbox": [100, 100, 180, 120], "reading_order": 3},
                {"text": "عنوان بعد الجدول", "bbox": [20, 260, 180, 280], "reading_order": 4},
            ],
            "tables": [{
                "bbox": [80, 80, 340, 220],
                "direction": "rtl",
                "rows": [["اسم", "القيمة"], ["العمر", "١٥"]],
            }],
        }])))

        self.assertEqual(len(converted.tables), 1)
        self.assertEqual(len(converted.tables[0].rows), 2)
        self.assertEqual(len(converted.tables[0].columns), 2)
        table_text = [cell.text for row in converted.tables[0].rows for cell in row.cells]
        self.assertEqual(table_text, ["اسم", "القيمة", "العمر", "١٥"])
        from docx.oxml.ns import qn
        borders = converted.tables[0]._tbl.tblPr.find(qn("w:tblBorders"))
        self.assertIsNotNone(borders)
        self.assertEqual(borders.find(qn("w:insideH")).get(qn("w:val")), "single")
        all_text = "\n".join(_docx_text_parts(converted))
        self.assertEqual(all_text.count("اسم"), 1)
        self.assertIn("عنوان قبل الجدول", all_text)
        self.assertIn("عنوان بعد الجدول", all_text)

    def test_ocr_docx_embeds_non_background_source_images(self):
        from PIL import Image
        from pdf_to_docx import create_ocr_docx

        image_buffer = io.BytesIO()
        Image.new("RGB", (80, 40), "white").save(image_buffer, format="PNG")
        converted = Document(io.BytesIO(create_ocr_docx([{
            "direction": "rtl",
            "page_width_pt": 420,
            "page_height_pt": 595,
            "image_width": 420,
            "image_height": 595,
            "lines": [{
                "text": "نص قبل الصورة",
                "bbox": [20, 20, 180, 40],
                "reading_order": 1,
            }],
            "images": [{
                "data": image_buffer.getvalue(),
                "bbox": [40, 100, 160, 160],
            }],
        }])))

        self.assertEqual(len(converted.inline_shapes), 1)
        image_paragraph = next(p for p in converted.paragraphs if p._p.xpath(".//w:drawing"))
        self.assertGreater(image_paragraph.paragraph_format.space_before.pt, 0)
        self.assertIn("نص قبل الصورة", "\n".join(p.text for p in converted.paragraphs))

    def test_ocr_docx_preserves_horizontal_line_geometry(self):
        from pdf_to_docx import create_ocr_docx

        converted = Document(io.BytesIO(create_ocr_docx([{
            "direction": "rtl",
            "page_width_pt": 420,
            "page_height_pt": 595,
            "image_width": 420,
            "image_height": 595,
            "lines": [{
                "text": "سطر عربي",
                "bbox": [30, 100, 350, 130],
                "reading_order": 1,
            }],
        }])))
        paragraph = converted.paragraphs[0]
        # RTL text is anchored by its right edge and may expand leftward
        # instead of being forced into a narrow box that causes extra wrapping.
        self.assertAlmostEqual(
            paragraph.paragraph_format.left_indent.pt if paragraph.paragraph_format.left_indent else 0,
            0, delta=0.1
        )
        self.assertAlmostEqual(paragraph.paragraph_format.right_indent.pt, 70, delta=0.1)

    def test_rejects_more_than_twenty_pages(self):
        doc = pymupdf.open()
        for _ in range(21):
            doc.new_page()
        source = doc.tobytes()
        doc.close()
        with self.assertRaises(ValueError):
            convert_pdf_to_docx(source)


    def test_native_hybrid_route_remains_opt_in_and_preserves_pdf2docx_default(self):
        import os
        import main

        source_doc = pymupdf.open()
        page = source_doc.new_page(width=595, height=842)
        page.insert_text((72, 100), "Guarded hybrid default route quality check", fontsize=12)
        source = source_doc.tobytes()
        source_doc.close()

        # Preserve the previously validated production path unless explicitly opted in.
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PDF_DOCX_HYBRID_NATIVE_PAGES", None)
            default_output, default_engine = main._convert_pdf_to_docx_adaptive(source)
        self.assertEqual(default_engine, "pdf2docx")
        default_doc = Document(io.BytesIO(default_output))
        default_text = "\\n".join(paragraph.text for paragraph in default_doc.paragraphs)
        self.assertIn("Guarded hybrid default route quality check", default_text)

        # Keep the experimental native route available for controlled evaluation.
        with patch.dict(os.environ, {"PDF_DOCX_HYBRID_NATIVE_PAGES": "true"}, clear=False):
            experimental_output, experimental_engine = main._convert_pdf_to_docx_adaptive(source)
        self.assertEqual(experimental_engine, "native-hybrid-layout")
        experimental_doc = Document(io.BytesIO(experimental_output))
        experimental_text = "\\n".join(paragraph.text for paragraph in experimental_doc.paragraphs)
        self.assertIn("Guarded hybrid default route quality check", experimental_text)


    def test_multi_page_ocr_docx_preserves_mixed_page_geometry_and_content(self):
        from PIL import Image
        from docx.enum.section import WD_SECTION
        from pdf_to_docx import create_ocr_docx

        image_buffer = io.BytesIO()
        Image.new("RGB", (48, 24), "white").save(image_buffer, format="PNG")
        image_bytes = image_buffer.getvalue()

        converted = Document(io.BytesIO(create_ocr_docx([
            {
                "page": 1,
                "direction": "rtl",
                "dpi": 180,
                "page_width_pt": 842,
                "page_height_pt": 595,
                "image_width": 2105,
                "image_height": 1488,
                "lines": [
                    {"text": "الصفحة الأولى", "bbox": [100, 100, 500, 150], "reading_order": 1},
                    {"text": "عنوان الجدول الأول", "bbox": [100, 260, 500, 310], "reading_order": 2},
                ],
                "tables": [{
                    "bbox": [100, 350, 900, 620],
                    "direction": "rtl",
                    "rows": [["الاسم", "القيمة"], ["علي", "١٢"]],
                }],
                "images": [{"data": image_bytes, "bbox": [100, 700, 300, 820]}],
            },
            {
                "page": 2,
                "direction": "rtl",
                "dpi": 180,
                "page_width_pt": 612,
                "page_height_pt": 1008,
                "image_width": 1530,
                "image_height": 2520,
                "lines": [
                    {"text": "الصفحة الثانية", "bbox": [100, 100, 500, 150], "reading_order": 1},
                    {"text": "محتوى الصفحة الثانية", "bbox": [100, 220, 700, 270], "reading_order": 2},
                ],
                "tables": [{
                    "bbox": [100, 350, 900, 620],
                    "direction": "rtl",
                    "rows": [["البند", "الحالة"], ["مكتمل", "نعم"]],
                }],
                "images": [{"data": image_bytes, "bbox": [100, 700, 300, 820]}],
            },
        ])))

        self.assertEqual(len(converted.sections), 2)
        self.assertAlmostEqual(converted.sections[0].page_width.pt, 842, delta=0.1)
        self.assertAlmostEqual(converted.sections[0].page_height.pt, 595, delta=0.1)
        self.assertAlmostEqual(converted.sections[1].page_width.pt, 612, delta=0.1)
        self.assertAlmostEqual(converted.sections[1].page_height.pt, 1008, delta=0.1)
        self.assertEqual(converted.sections[1].start_type, WD_SECTION.NEW_PAGE)
        self.assertEqual(len(converted.tables), 2)
        self.assertEqual(len(converted.inline_shapes), 2)

        retained_text = " ".join(_docx_text_parts(converted))
        for expected in ("الصفحة الأولى", "الصفحة الثانية", "علي", "مكتمل"):
            self.assertIn(expected, retained_text)

        from docx.oxml.ns import qn
        for paragraph in converted.paragraphs:
            if any(0x0600 <= ord(char) <= 0x06ff for char in paragraph.text):
                self.assertIsNotNone(paragraph._p.pPr.find(qn("w:bidi")))



    def test_quality_metrics_normalize_arabic_tatweel_and_diacritics(self):
        source_doc = pymupdf.open()
        page = source_doc.new_page()
        page.insert_text((72, 100), "المجلس نص عربي", fontsize=12)
        source = source_doc.tobytes()
        source_doc.close()

        output_doc = Document()
        output_doc.add_paragraph("الـمَجلِسُ نَصٌّ عَرَبِيّ")
        buffer = io.BytesIO()
        output_doc.save(buffer)

        report = analyze_pdf_docx_quality(
            source,
            buffer.getvalue(),
            source_text_override="المجلس نص عربي",
        )
        self.assertEqual(report["source_text_basis"], "ocr-reconstruction")
        self.assertEqual(report["text_coverage_percent"], 100.0)
        self.assertEqual(report["text_precision_percent"], 100.0)
        self.assertEqual(report["text_order_similarity_percent"], 100.0)


if __name__ == "__main__":
    unittest.main()
