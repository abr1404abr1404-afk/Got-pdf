import unittest

import pymupdf

from pdf_content_stream import (
    ContentStreamSyntaxError,
    UnsupportedContentStream,
    analyze_pdf_content_stream,
)


class PdfContentStreamAnalyzerTests(unittest.TestCase):
    def test_records_text_operators_and_exact_byte_spans(self):
        content = (
            b"% a comment containing fake Tj and BT tokens\n"
            b"q BT /F1 12 Tf 1 0 0 1 20 30 Tm "
            b"(Hi \\(there\\) \\\\ world) Tj "
            b"[(one) -120 <0042> 3.5] TJ ET Q"
        )
        report = analyze_pdf_content_stream(content)

        self.assertEqual(report["text_object_count"], 1)
        self.assertEqual(report["text_operation_count"], 4)
        self.assertEqual(
            [item["operator"] for item in report["text_operations"]],
            ["Tf", "Tm", "Tj", "TJ"],
        )
        literal = report["text_operations"][2]["string_spans"][0]
        self.assertEqual(content[literal[0]:literal[1]], b"(Hi \\(there\\) \\\\ world)")
        tj_strings = report["text_operations"][3]["string_spans"]
        self.assertEqual([content[a:b] for a, b in tj_strings], [b"(one)", b"<0042>"])
        self.assertEqual(
            content[slice(*report["text_operations"][3]["operator_span"])],
            b"TJ",
        )

    def test_handles_quote_operators_and_multiple_text_objects(self):
        content = b"BT 2 Tc 1.5 Tw (first) ' 0.25 0.5 (second) \" ET BT 0 Tr T* ET"
        report = analyze_pdf_content_stream(content)

        self.assertEqual(report["text_object_count"], 2)
        self.assertEqual(
            [item["operator"] for item in report["text_operations"]],
            ["Tc", "Tw", "'", '"', "Tr", "T*"],
        )
        self.assertEqual(
            report["text_operations"][3]["string_spans"],
            [report["text_operations"][3]["operand_spans"][2]],
        )

    def test_handles_nested_arrays_dictionaries_and_comments(self):
        content = (
            b"/Span << /ActualText (logical \\(text\\)) /Flags [1 2 3] >> BDC\n"
            b"BT /F0 9 Tf (visible bytes) Tj ET EMC"
        )
        report = analyze_pdf_content_stream(content)
        self.assertEqual(report["text_operation_count"], 2)
        self.assertEqual(report["text_operations"][-1]["operator"], "Tj")

    def test_analyzes_a_real_pymupdf_page_content_stream(self):
        doc = pymupdf.open()
        page = doc.new_page(width=240, height=140)
        page.insert_text((30, 60), "Content stream check", fontsize=12)
        content = page.read_contents()
        doc.close()

        report = analyze_pdf_content_stream(content)
        self.assertGreater(report["text_object_count"], 0)
        self.assertTrue(
            any(item["operator"] in {"Tj", "TJ"} for item in report["text_operations"])
        )

    def test_rejects_text_showing_outside_text_object(self):
        with self.assertRaisesRegex(ContentStreamSyntaxError, "outside BT/ET"):
            analyze_pdf_content_stream(b"(orphan) Tj")

    def test_rejects_unbalanced_and_nested_text_objects(self):
        for content in (b"BT (text) Tj", b"BT BT ET ET"):
            with self.subTest(content=content):
                with self.assertRaises(ContentStreamSyntaxError):
                    analyze_pdf_content_stream(content)

    def test_rejects_invalid_text_operator_operands(self):
        invalid_streams = (
            b"BT /F1 Tf ET",
            b"BT [(text) /Name] TJ ET",
            b"BT (text) 10 20 \" ET",
            b"BT 1 2 Tm ET",
            b"BT (text) Tj 7",
        )
        for content in invalid_streams:
            with self.subTest(content=content):
                with self.assertRaises(ContentStreamSyntaxError):
                    analyze_pdf_content_stream(content)

    def test_refuses_inline_images_instead_of_scanning_binary_payload(self):
        with self.assertRaises(UnsupportedContentStream):
            analyze_pdf_content_stream(b"q BI /W 1 /H 1 /BPC 8 /CS /G ID \\x00 EI Q")

    def test_rejects_truncated_literal_hex_and_composite_objects(self):
        invalid_streams = (
            b"BT (not closed Tj ET",
            b"BT <0G> Tj ET",
            b"BT [(not closed] TJ ET",
            b"/Span << /ActualText (x) BDC",
        )
        for content in invalid_streams:
            with self.subTest(content=content):
                with self.assertRaises(ContentStreamSyntaxError):
                    analyze_pdf_content_stream(content)

    def test_applies_size_and_input_type_limits(self):
        with self.assertRaises(TypeError):
            analyze_pdf_content_stream("BT ET")
        with self.assertRaises(UnsupportedContentStream):
            analyze_pdf_content_stream(b" " * (8 * 1024 * 1024 + 1))


if __name__ == "__main__":
    unittest.main()
