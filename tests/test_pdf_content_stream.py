import unittest

import pymupdf

from pdf_content_stream import (
    ContentStreamSyntaxError,
    UnsupportedContentStream,
    analyze_pdf_content_stream,
    inspect_pdf_content_streams,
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


    def test_double_quote_operator_accepts_hexadecimal_text_string(self):
        content = b"BT 3 4 <4142> \" ET"
        report = analyze_pdf_content_stream(content)
        operation = report["text_operations"][0]
        self.assertEqual(operation["operator"], '"')
        start, end = operation["string_spans"][0]
        self.assertEqual(content[start:end], b"<4142>")

    def test_refuses_xobject_invocations_for_recursive_text_visibility(self):
        with self.assertRaisesRegex(UnsupportedContentStream, "XObject invocation"):
            analyze_pdf_content_stream(b"q /Fm0 Do Q")

    def test_refuses_unknown_content_operators(self):
        with self.assertRaisesRegex(UnsupportedContentStream, "unknown content-stream operator"):
            analyze_pdf_content_stream(b"BT (visible) Tj ET ZZ")

    def test_reads_multiple_contents_streams_and_maps_their_ranges(self):
        doc = pymupdf.open()
        page = doc.new_page(width=240, height=140)
        first_xref = doc.get_new_xref()
        doc.update_object(first_xref, "<<>>")
        doc.update_stream(first_xref, b"BT (first) Tj ET ")
        second_xref = doc.get_new_xref()
        doc.update_object(second_xref, "<<>>")
        doc.update_stream(second_xref, b"BT (second) Tj ET")
        doc.xref_set_key(page.xref, "Contents", f"[{first_xref} 0 R {second_xref} 0 R]")
        source = doc.tobytes()
        doc.close()

        report = inspect_pdf_content_streams(source)
        page_report = report["pages"][0]
        self.assertTrue(report["read_only"])
        self.assertFalse(report["rewriting_enabled"])
        self.assertEqual(page_report["analysis_status"], "parsed")
        self.assertEqual(page_report["analysis"]["text_operation_count"], 2)
        self.assertEqual(page_report["content_xrefs"], [first_xref, second_xref])
        self.assertTrue(page_report["stream_offsets_are_mappable"])
        self.assertEqual(len(page_report["stream_segments"]), 2)
        self.assertLess(
            page_report["stream_segments"][0]["byte_range"][0],
            page_report["stream_segments"][1]["byte_range"][0],
        )

    def test_page_inspector_reports_unsupported_inline_image_without_mutation(self):
        doc = pymupdf.open()
        page = doc.new_page(width=240, height=140)
        xref = doc.get_new_xref()
        doc.update_object(xref, "<<>>")
        doc.update_stream(xref, b"BT (before) Tj ET BI /W 1 /H 1 ID \\x00 EI")
        page.set_contents(xref)
        source = doc.tobytes()
        before = __import__("hashlib").sha256(source).hexdigest()
        doc.close()

        report = inspect_pdf_content_streams(source)
        self.assertEqual(report["pages"][0]["analysis_status"], "unsupported")
        self.assertIn("inline images", report["pages"][0]["analysis_error"])
        self.assertEqual(__import__("hashlib").sha256(source).hexdigest(), before)

    def test_applies_size_and_input_type_limits(self):
        with self.assertRaises(TypeError):
            analyze_pdf_content_stream("BT ET")
        with self.assertRaises(UnsupportedContentStream):
            analyze_pdf_content_stream(b" " * (8 * 1024 * 1024 + 1))



    def test_tracks_active_font_and_reports_tounicode_coverage(self):
        from pdf_content_stream import _trace_tounicode_coverage

        content = b"BT /F1 10 Tf <4142> Tj ET"
        analysis = analyze_pdf_content_stream(content)
        showing = analysis["text_operations"][-1]
        self.assertEqual(showing["font_resource_name"], "F1")
        fonts = [{
            "resource_name": "F1",
            "to_unicode_summary": {
                "codespace_ranges": [{"low": "00", "high": "FF"}]
            },
            "_to_unicode_mappings": {"41": "A"},
        }]
        coverage = _trace_tounicode_coverage(content, analysis, fonts)
        self.assertEqual(coverage["text_showing_operation_count"], 1)
        self.assertEqual(coverage["operations_without_validated_font_map"], 0)
        self.assertEqual(coverage["fonts"][0]["distinct_source_code_count"], 2)
        self.assertEqual(coverage["fonts"][0]["mapped_source_code_count"], 1)
        self.assertEqual(coverage["fonts"][0]["missing_source_code_count"], 1)
        self.assertFalse(coverage["glyph_mapping_decoded"])

    def test_tj_array_tracks_each_string_and_decodes_escaped_font_resource(self):
        from pdf_content_stream import _trace_tounicode_coverage
        from pdf_cmap import parse_tounicode_cmap

        content = b"BT /F#31 10 Tf [(A) -120 <42 43>] TJ ET"
        analysis = analyze_pdf_content_stream(content)
        showing = analysis["text_operations"][-1]
        self.assertEqual(showing["font_resource_name"], "F1")
        self.assertEqual(len(showing["string_spans"]), 2)

        cmap = (
            b"begincmap 1 begincodespacerange <00> <FF> endcodespacerange "
            b"2 beginbfchar <41> <0041> <43> <0043> endbfchar endcmap"
        )
        parsed = parse_tounicode_cmap(cmap)
        fonts = [{
            "resource_name": "F1",
            "to_unicode_summary": {"codespace_ranges": parsed["codespace_ranges"]},
            "_to_unicode_mappings": parsed["mappings"],
        }]
        coverage = _trace_tounicode_coverage(content, analysis, fonts)
        self.assertEqual(coverage["text_showing_operation_count"], 1)
        self.assertEqual(coverage["operations_without_validated_font_map"], 0)
        self.assertEqual(coverage["fonts"][0]["distinct_source_code_count"], 3)
        self.assertEqual(coverage["fonts"][0]["mapped_source_code_count"], 2)
        self.assertEqual(coverage["fonts"][0]["missing_source_code_count"], 1)
        self.assertFalse(coverage["glyph_mapping_decoded"])

    def test_decodes_pdf_string_escapes_without_unicode_guessing(self):
        from pdf_content_stream import _decode_pdf_string_token

        self.assertEqual(
            _decode_pdf_string_token(b"(A\\050B\\051\\101\\nC)"),
            b"A(B)A\nC",
        )
        self.assertEqual(_decode_pdf_string_token(b"<41 4>"), b"A@")

    def test_segments_variable_length_codespaces_and_counts_unknown_bytes(self):
        from pdf_content_stream import _segment_tounicode_codes

        spaces = [
            {"low": "00", "high": "7F"},
            {"low": "8100", "high": "81FF"},
        ]
        codes, unknown = _segment_tounicode_codes(b"A\x81\x01\x80", spaces)
        self.assertEqual(codes, [b"A", b"\x81\x01"])
        self.assertEqual(unknown, 1)

    def test_q_and_Q_invalidate_font_attribution_until_next_tf(self):
        content = b"BT /F1 10 Tf (a) Tj q (b) Tj Q (c) Tj /F1 10 Tf (d) Tj ET"
        report = analyze_pdf_content_stream(content)
        showing = [op for op in report["text_operations"] if op["operator"] == "Tj"]
        self.assertEqual(
            [op["font_resource_name"] for op in showing],
            ["F1", None, None, "F1"],
        )

    def test_page_font_inventory_validates_indirect_tounicode_stream(self):
        from unittest.mock import Mock

        from pdf_content_stream import _inspect_page_font_resources

        cmap = (
            b"begincmap 1 begincodespacerange <00> <FF> endcodespacerange "
            b"1 beginbfchar <41> <0041> endbfchar endcmap"
        )
        document = Mock()
        document.xref_get_key.return_value = ("xref", "42 0 R")
        document.xref_length.return_value = 100
        document.xref_stream.return_value = cmap
        page = Mock()
        page.get_fonts.return_value = [
            (5, "n/a", "Type1", "Helvetica", "F1", "WinAnsiEncoding", 0)
        ]

        report = _inspect_page_font_resources(document, page)
        self.assertEqual(len(report), 1)
        self.assertEqual(report[0]["to_unicode_xref"], 42)
        self.assertEqual(report[0]["to_unicode_status"], "validated_subset")
        self.assertEqual(report[0]["to_unicode_summary"]["mapping_count"], 1)
        self.assertFalse(report[0]["glyph_mapping_decoded"])

    def test_page_font_inventory_marks_malformed_tounicode_without_failing_page(self):
        from unittest.mock import Mock

        from pdf_content_stream import _inspect_page_font_resources

        document = Mock()
        document.xref_get_key.return_value = ("xref", "42 0 R")
        document.xref_length.return_value = 100
        document.xref_stream.return_value = b"not a CMap"
        page = Mock()
        page.get_fonts.return_value = [
            (5, "n/a", "Type1", "Helvetica", "F1", "WinAnsiEncoding", 0)
        ]

        report = _inspect_page_font_resources(document, page)
        self.assertEqual(report[0]["to_unicode_status"], "invalid_or_unsupported")
        self.assertIsNone(report[0]["to_unicode_summary"])

    def test_page_inspector_inventories_fonts_and_tounicode_presence(self):
        doc = pymupdf.open()
        page = doc.new_page(width=240, height=140)
        page.insert_text((24, 48), "Font resource inventory", fontname="helv")
        source = doc.tobytes()
        doc.close()

        report = inspect_pdf_content_streams(source)
        fonts = report["pages"][0]["font_resources"]
        self.assertTrue(fonts)
        self.assertTrue(any(item["resource_name"] for item in fonts))
        self.assertTrue(any(item["base_font"] for item in fonts))
        self.assertTrue(all("to_unicode_present" in item for item in fonts))
        self.assertTrue(all(item["glyph_mapping_decoded"] is False for item in fonts))


if __name__ == "__main__":
    unittest.main()
