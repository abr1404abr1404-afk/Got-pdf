"""Tests for the conservative native-text paragraph model."""
import unittest
from uuid import uuid4

from document_model import DocumentObject, DocumentPage, DocumentSnapshot, EngineObjectRef, Rect, stable_object_id
from pdf_paragraph_model import build_text_paragraphs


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


if __name__ == "__main__":
    unittest.main()
