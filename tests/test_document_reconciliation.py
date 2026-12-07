import unittest

from document_model import (
    DocumentObject, DocumentPage, DocumentSnapshot, EngineObjectRef, Rect,
    stable_object_id,
)
from document_reconciliation import reconcile_document_snapshots


SOURCE_HASH = "a" * 64
DOCUMENT_ID = "11111111-1111-4111-8111-111111111111"
PAGE_ID = "22222222-2222-4222-8222-222222222222"


def make_object(engine, source_id, text, bounds, index=0):
    fingerprint = f"{index + 1:064x}"
    ref = EngineObjectRef(engine, source_id, fingerprint)
    return DocumentObject(
        object_id=stable_object_id(DOCUMENT_ID, PAGE_ID, ref),
        page_id=PAGE_ID,
        kind="text",
        bounds=Rect(*bounds),
        source_refs=(ref,),
        text=text,
        editable=False,
        metadata={"source_engine": engine},
    )


def make_snapshot(engine, objects):
    page = DocumentPage(
        page_id=PAGE_ID, index=0, width=600, height=800,
        rotation=0, crop_box=Rect(0, 0, 600, 800),
    )
    return DocumentSnapshot(
        document_id=DOCUMENT_ID, revision=0, pages=(page,),
        objects=tuple(objects), source_sha256=SOURCE_HASH,
        metadata={"import_engine": engine},
    )


class DocumentReconciliationTests(unittest.TestCase):
    def test_merges_matching_text_provenance_and_keeps_primary_geometry(self):
        primary_object = make_object("pymupdf", "span:1", "مرحبا بالعالم", (40, 80, 180, 100))
        secondary_object = make_object("pdfjs", "text:4", "مرحبا   بالعالم", (41, 81, 181, 101))
        result = reconcile_document_snapshots(
            make_snapshot("pymupdf", [primary_object]),
            make_snapshot("pdfjs", [secondary_object]),
        )
        self.assertEqual(len(result.objects), 1)
        merged = result.objects[0]
        self.assertEqual(merged.object_id, primary_object.object_id)
        self.assertEqual(merged.bounds, primary_object.bounds)
        self.assertEqual({ref.engine for ref in merged.source_refs}, {"pymupdf", "pdfjs"})
        self.assertFalse(merged.editable)
        self.assertEqual(merged.metadata["reconciled_engines"], ("pdfjs",))
        self.assertEqual(result.metadata["reconciliation"]["matched_text_objects"], 1)

    def test_preserves_unmatched_and_ambiguous_repeated_text(self):
        first = make_object("pymupdf", "span:1", "نعم", (10, 10, 50, 25), 0)
        second = make_object("pymupdf", "span:2", "نعم", (10, 10, 50, 25), 1)
        browser = make_object("pdfjs", "text:3", "نعم", (10, 10, 50, 25), 2)
        result = reconcile_document_snapshots(
            make_snapshot("pymupdf", [first, second]),
            make_snapshot("pdfjs", [browser]),
        )
        self.assertEqual(len(result.objects), 3)
        self.assertTrue(all(len(item.source_refs) == 1 for item in result.objects))
        self.assertEqual(result.metadata["reconciliation"]["matched_text_objects"], 0)
        self.assertTrue(result.metadata["reconciliation"]["ambiguous_candidates_preserved"])

    def test_large_duplicate_text_bucket_is_skipped_as_ambiguous(self):
        primary = [
            make_object("pymupdf", f"span:{index}", "متكرر", (10, 10, 50, 25), index)
            for index in range(501)
        ]
        secondary = [
            make_object("pdfjs", f"text:{index}", "متكرر", (10, 10, 50, 25), index + 1000)
            for index in range(501)
        ]
        result = reconcile_document_snapshots(
            make_snapshot("pymupdf", primary),
            make_snapshot("pdfjs", secondary),
        )
        self.assertEqual(result.metadata["reconciliation"]["matched_text_objects"], 0)
        self.assertEqual(len(result.objects), 1002)

    def test_dense_candidate_graph_keeps_ambiguous_matches_without_quadratic_scans(self):
        primary = [
            make_object("pymupdf", f"span:{index}", "متكرر", (10, 10, 50, 25), index)
            for index in range(80)
        ]
        secondary = [
            make_object("pdfjs", f"text:{index}", "متكرر", (10, 10, 50, 25), index + 1000)
            for index in range(80)
        ]
        result = reconcile_document_snapshots(
            make_snapshot("pymupdf", primary),
            make_snapshot("pdfjs", secondary),
        )
        self.assertEqual(result.metadata["reconciliation"]["matched_text_objects"], 0)
        self.assertEqual(len(result.objects), 160)

    def test_api_mode_can_exclude_unmatched_secondary_objects(self):
        primary = make_object("pymupdf", "span:1", "الأصل", (10, 10, 50, 25))
        unmatched = make_object("pdfjs", "text:2", "غير مطابق", (10, 40, 50, 55), 2)
        result = reconcile_document_snapshots(
            make_snapshot("pymupdf", [primary]),
            make_snapshot("pdfjs", [unmatched]),
            preserve_unmatched_secondary=False,
        )
        self.assertEqual([item.object_id for item in result.objects], [primary.object_id])
        self.assertEqual(result.metadata["reconciliation"]["unmatched_secondary_preserved"], False)

    def test_rejects_different_source_files(self):
        left = make_snapshot("pymupdf", [])
        right = make_snapshot("pdfjs", [])
        right = DocumentSnapshot(
            document_id=right.document_id, revision=0, pages=right.pages,
            objects=right.objects, source_sha256="b" * 64,
        )
        with self.assertRaisesRegex(ValueError, "same source PDF"):
            reconcile_document_snapshots(left, right)


if __name__ == "__main__":
    unittest.main()
