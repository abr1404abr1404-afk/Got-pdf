"""Tests for the conservative native-text paragraph model."""
import unittest
from uuid import uuid4

from document_model import DocumentObject, DocumentPage, DocumentSnapshot, EngineObjectRef, Rect, stable_object_id
from pdf_paragraph_model import build_text_paragraphs, paragraph_native_editability_evidence


def make_snapshot():
    document_id, page_id = str(uuid4()), str(uuid4())
    page = DocumentPage(page_id, 0, 400, 500)
    rows = [
        ("First ", Rect(20, 20, 65, 32), 0),
        ("line", Rect(65, 20, 92, 32), 1),
        ("Second line", Rect(20, 36, 100, 48), 2),
        ("New column", Rect(230, 20, 310, 32), 3),
    ]
    objects = []
    for text, bounds, index in rows:
        ref = EngineObjectRef("pymupdf", f"span:{index}", f"{index + 1:064x}")
        objects.append(DocumentObject(
            object_id=stable_object_id(document_id, page_id, ref),
            page_id=page_id, kind="text", bounds=bounds, source_refs=(ref,),
            text=text, z_order=index, editable=False,
            metadata={"font": "NotoSans", "font_size": 12, "text_direction": [1, 0]},
        ))
    return DocumentSnapshot(document_id, 0, (page,), tuple(objects))


class ParagraphModelTests(unittest.TestCase):
    def test_groups_spans_into_lines_and_lines_into_paragraphs(self):
        paragraphs = build_text_paragraphs(make_snapshot())
        self.assertEqual(len(paragraphs), 2)
        first = next(item for item in paragraphs if "First" in item.text)
        self.assertEqual(first.text, "First line\nSecond line")
        self.assertEqual(len(first.span_ids), 3)

    def test_keeps_imported_paragraphs_read_only(self):
        paragraphs = build_text_paragraphs(make_snapshot())
        self.assertTrue(all(item.editable is False for item in paragraphs))
        self.assertTrue(all("no validated source-content writer" in item.read_only_reason for item in paragraphs))

    def test_stable_paragraph_ids(self):
        first = build_text_paragraphs(make_snapshot())
        second_snapshot = make_snapshot()
        # Different source document IDs intentionally produce different identities.
        second = build_text_paragraphs(second_snapshot)
        self.assertNotEqual(first[0].paragraph_id, second[0].paragraph_id)

    def test_rejects_invalid_grouping_tolerances(self):
        for kwargs in (
            {"line_tolerance_points": -1},
            {"paragraph_gap_em": float("nan")},
            {"paragraph_gap_em": True},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                build_text_paragraphs(make_snapshot(), **kwargs)


    def test_single_isolated_latin_span_requires_matching_geometry_and_font_evidence(self):
        paragraph = next(
            item for item in build_text_paragraphs(make_snapshot())
            if item.text == "New column"
        )
        evidence = paragraph_native_editability_evidence(
            paragraph,
            [{
                "id": "p1-text-4",
                "type": "text",
                "page": 1,
                "text": "New column",
                "text_hash": "a" * 64,
                "rect": [0.575, 0.04, 0.775, 0.064],
                "editability": {
                    "candidate": True,
                    "strategy": "native_pdf_text_object",
                    "note": "isolated reusable-font span",
                },
            }],
            page_number=1,
            page_width=400,
            page_height=500,
        )
        self.assertTrue(evidence["candidate"])
        self.assertEqual(evidence["route"], "native_text_candidate")
        self.assertEqual(evidence["preview_operation"]["object_id"], "p1-text-4")
        self.assertFalse("editable" in evidence)

    def test_multi_span_paragraph_never_becomes_a_single_native_candidate(self):
        paragraph = next(
            item for item in build_text_paragraphs(make_snapshot())
            if item.text.startswith("First line")
        )
        evidence = paragraph_native_editability_evidence(
            paragraph,
            [{
                "id": "p1-text-1",
                "type": "text",
                "page": 1,
                "text": paragraph.text,
                "text_hash": "b" * 64,
                "rect": [0.05, 0.04, 0.25, 0.096],
                "editability": {"candidate": True},
            }],
            page_number=1,
            page_width=400,
            page_height=500,
        )
        self.assertFalse(evidence["candidate"])
        self.assertEqual(evidence["route"], "manual_review")

    def test_non_candidate_font_and_stale_geometry_remain_read_only(self):
        paragraph = next(
            item for item in build_text_paragraphs(make_snapshot())
            if item.text == "New column"
        )
        record = {
            "id": "p1-text-4",
            "type": "text",
            "page": 1,
            "text": "New column",
            "text_hash": "c" * 64,
            "rect": [0.575, 0.04, 0.775, 0.064],
            "editability": {"candidate": False, "note": "font cannot be reused"},
        }
        evidence = paragraph_native_editability_evidence(
            paragraph, [record], page_number=1, page_width=400, page_height=500
        )
        self.assertFalse(evidence["candidate"])
        self.assertIn("font cannot be reused", evidence["reason"])
        record["editability"] = {"candidate": True}
        record["rect"] = [0.1, 0.1, 0.2, 0.2]
        evidence = paragraph_native_editability_evidence(
            paragraph, [record], page_number=1, page_width=400, page_height=500
        )
        self.assertFalse(evidence["candidate"])
        self.assertIn("لا تطابق", evidence["reason"])


    def test_arabic_and_mixed_script_paragraphs_are_never_native_candidates(self):
        for text in ("نص عربي", "Meeting اجتماع"):
            with self.subTest(text=text):
                document_id, page_id = str(uuid4()), str(uuid4())
                ref = EngineObjectRef("pymupdf", "span:unicode", "d" * 64)
                obj = DocumentObject(
                    object_id=stable_object_id(document_id, page_id, ref),
                    page_id=page_id,
                    kind="text",
                    bounds=Rect(20, 20, 180, 36),
                    source_refs=(ref,),
                    text=text,
                    z_order=0,
                    editable=False,
                    metadata={"font": "NotoSansArabic", "font_size": 12,
                              "text_direction": [1, 0]},
                )
                snapshot = DocumentSnapshot(
                    document_id, 0, (DocumentPage(page_id, 0, 400, 500),), (obj,)
                )
                paragraph = build_text_paragraphs(snapshot)[0]
                evidence = paragraph_native_editability_evidence(
                    paragraph, [], page_number=1, page_width=400, page_height=500
                )
                self.assertFalse(evidence["candidate"])
                self.assertEqual(evidence["route"], "manual_review")
                self.assertIn("RTL/LTR", evidence["reason"])


if __name__ == "__main__":
    unittest.main()
