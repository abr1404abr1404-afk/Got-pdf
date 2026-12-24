"""Tests for Alfalqi's engine-neutral canonical document model."""
import unittest
from types import MappingProxyType
from uuid import uuid4

from document_model import (
    DocumentObject, DocumentPage, DocumentSnapshot, EngineObjectRef,
    Rect, stable_object_id,
)


class DocumentModelTests(unittest.TestCase):
    def setUp(self):
        self.document_id = str(uuid4())
        self.page_id = str(uuid4())
        self.page = DocumentPage(
            page_id=self.page_id, index=0, width=595.0, height=842.0,
            rotation=90, crop_box=Rect(0, 0, 595, 842),
        )
        self.ref = EngineObjectRef(
            engine="pymupdf", source_id="page:0/block:2/line:1/span:0",
            fingerprint="a" * 64,
        )

    def test_rejects_boolean_integer_fields(self):
        ref = EngineObjectRef("pdfjs", "text:0", "b" * 64)
        with self.assertRaisesRegex(ValueError, "Page index"):
            DocumentPage(self.page_id, True, 600, 800)
        with self.assertRaisesRegex(ValueError, "revision"):
            DocumentSnapshot(self.document_id, True, (DocumentPage(self.page_id, 0, 600, 800),))
        with self.assertRaisesRegex(ValueError, "z_order"):
            DocumentObject(
                stable_object_id(self.document_id, self.page_id, ref), self.page_id, "text",
                Rect(0, 0, 10, 10), (ref,), z_order=True,
            )

    def test_engine_reference_requires_string_source_id(self):
        with self.assertRaisesRegex(ValueError, "source_id must be a string"):
            EngineObjectRef("pdfjs", ["mutable", "list"], "b" * 64)

    def test_engine_reference_rejects_non_string_engine_and_fingerprint(self):
        for engine, fingerprint in ((None, "b" * 64), ("pdfjs", None), ([], "b" * 64)):
            with self.subTest(engine=engine, fingerprint=fingerprint), self.assertRaisesRegex(ValueError, "engine|fingerprint"):
                EngineObjectRef(engine, "text:1", fingerprint)

    def test_object_rejects_unknown_kind_and_invalid_source_reference(self):
        ref = EngineObjectRef("pdfjs", "text:strict", "d" * 64)
        object_id = stable_object_id(self.document_id, self.page_id, ref)
        with self.assertRaisesRegex(ValueError, "kind"):
            DocumentObject(object_id, self.page_id, [], Rect(0, 0, 1, 1))
        with self.assertRaisesRegex(ValueError, "source_refs"):
            DocumentObject(object_id, self.page_id, "text", Rect(0, 0, 1, 1), source_refs=({},))

    def test_page_and_snapshot_reject_wrong_nested_types(self):
        with self.assertRaisesRegex(ValueError, "crop_box"):
            DocumentPage(self.page_id, 0, 100, 100, crop_box={})
        with self.assertRaisesRegex(ValueError, "DocumentPage"):
            DocumentSnapshot(self.document_id, 0, ({"page_id": self.page_id},))
        with self.assertRaisesRegex(ValueError, "DocumentObject"):
            DocumentSnapshot(self.document_id, 0, (self.page,), objects=({},))

    def test_canonical_geometry_and_intersection(self):
        a = Rect(10, 20, 100, 80)
        b = Rect(90, 70, 120, 110)
        self.assertEqual(a.width, 90)
        self.assertEqual(a.height, 60)
        self.assertTrue(a.intersects(b))
        self.assertFalse(a.contains(b))
        self.assertTrue(Rect(0, 0, 200, 200).contains(a))

    def test_rejects_invalid_or_non_finite_rectangles(self):
        for args in ((10, 0, 5, 4), (0, 0, float("nan"), 2), (0, 0, 2, float("inf"))):
            with self.subTest(args=args), self.assertRaises(ValueError):
                Rect(*args)

    def test_rejects_boolean_and_string_geometry_values(self):
        for args in ((True, 0, 10, 10), (0, 0, "10", 10)):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "finite number"):
                Rect(*args)

    def test_rejects_non_integer_or_boolean_rotation(self):
        for rotation in (True, False, 90.0, "90"):
            with self.subTest(rotation=rotation), self.assertRaisesRegex(ValueError, "rotation"):
                DocumentPage(self.page_id, 0, 100, 100, rotation=rotation)

    def test_rejects_non_boolean_editable_and_non_string_text(self):
        ref = EngineObjectRef("pdfjs", "text:strict-types", "c" * 64)
        object_id = stable_object_id(self.document_id, self.page_id, ref)
        for editable in (0, 1, "false", None):
            with self.subTest(editable=editable), self.assertRaisesRegex(ValueError, "editable"):
                DocumentObject(object_id, self.page_id, "text", Rect(0, 0, 10, 10), editable=editable)
        with self.assertRaisesRegex(ValueError, "text must be a string"):
            DocumentObject(object_id, self.page_id, "text", Rect(0, 0, 10, 10), text=123)

    def test_stable_object_id_is_deterministic_and_page_scoped(self):
        first = stable_object_id(self.document_id, self.page_id, self.ref)
        second = stable_object_id(self.document_id, self.page_id, self.ref)
        other_page = stable_object_id(self.document_id, str(uuid4()), self.ref)
        self.assertEqual(first, second)
        self.assertNotEqual(first, other_page)

    def test_snapshot_keeps_cross_engine_refs_for_one_logical_object(self):
        pdfjs_ref = EngineObjectRef("pdfjs", "textLayer:span:15", "b" * 64)
        item = DocumentObject(
            object_id=stable_object_id(self.document_id, self.page_id, self.ref),
            page_id=self.page_id, kind="text", bounds=Rect(20, 30, 180, 52),
            source_refs=(self.ref, pdfjs_ref), text="مرحبا بالعالم",
            editable=False, confidence=0.99,
        )
        snapshot = DocumentSnapshot(
            document_id=self.document_id, revision=0,
            pages=(self.page,), objects=(item,),
            source_sha256="c" * 64,
        )
        self.assertEqual(len(snapshot.objects_on_page(self.page_id)), 1)
        self.assertEqual(len(snapshot.objects[0].source_refs), 2)
        self.assertEqual(snapshot.to_dict()["objects"][0]["text"], "مرحبا بالعالم")

    def test_rejects_duplicate_page_and_object_ids(self):
        with self.assertRaises(ValueError):
            DocumentSnapshot(
                document_id=self.document_id, revision=0,
                pages=(self.page, self.page),
            )
        item = DocumentObject(
            object_id=str(uuid4()), page_id=self.page_id, kind="image",
            bounds=Rect(0, 0, 10, 10),
        )
        with self.assertRaises(ValueError):
            DocumentSnapshot(
                document_id=self.document_id, revision=0,
                pages=(self.page,), objects=(item, item),
            )

    def test_rejects_objects_outside_snapshot_and_invalid_rotation(self):
        with self.assertRaises(ValueError):
            DocumentPage(str(uuid4()), 0, 100, 100, rotation=45)
        with self.assertRaises(ValueError):
            DocumentSnapshot(
                document_id=self.document_id, revision=0,
                pages=(self.page,),
                objects=(DocumentObject(
                    object_id=str(uuid4()), page_id=str(uuid4()), kind="text",
                    bounds=Rect(0, 0, 10, 10),
                ),),
            )

    def test_rejects_invalid_engine_ref_and_confidence(self):
        with self.assertRaises(ValueError):
            EngineObjectRef("unknown-engine", "id", "a" * 64)
        with self.assertRaises(ValueError):
            DocumentObject(
                object_id=str(uuid4()), page_id=self.page_id, kind="text",
                bounds=Rect(0, 0, 10, 10), confidence=1.5,
            )

    def test_snapshot_metadata_is_deeply_immutable(self):
        page = DocumentPage(
            self.page_id, 0, 595, 842,
            metadata={"layout": {"columns": 2}, "tags": ["arabic", "rtl"]},
        )
        snapshot = DocumentSnapshot(
            self.document_id, 0, (page,),
            metadata={"source": {"name": "upload.pdf"}},
        )
        with self.assertRaises(TypeError):
            page.metadata["new"] = "value"
        with self.assertRaises(TypeError):
            page.metadata["layout"]["columns"] = 3
        with self.assertRaises(TypeError):
            snapshot.metadata["source"]["name"] = "tampered.pdf"
        with self.assertRaises(AttributeError):
            page.metadata["tags"].append("changed")
        exported = snapshot.to_dict()
        self.assertEqual(exported["pages"][0]["metadata"]["layout"]["columns"], 2)
        self.assertEqual(exported["metadata"]["source"]["name"], "upload.pdf")
        self.assertEqual(exported["pages"][0]["metadata"]["tags"], ["arabic", "rtl"])

    def test_rejects_non_finite_metadata_numbers(self):
        with self.assertRaisesRegex(ValueError, "metadata numbers must be finite"):
            DocumentSnapshot(
                document_id=self.document_id, revision=0,
                pages=(self.page,), metadata={"invalid": float("nan")},
            )

    def test_serialization_preserves_rotation_and_engine_provenance(self):
        item = DocumentObject(
            object_id=stable_object_id(self.document_id, self.page_id, self.ref),
            page_id=self.page_id, kind="text", bounds=Rect(1, 2, 30, 40),
            source_refs=(self.ref,),
        )
        result = DocumentSnapshot(
            self.document_id, 4, (self.page,), (item,),
        ).to_dict()
        self.assertEqual(result["pages"][0]["rotation"], 90)
        self.assertEqual(result["objects"][0]["source_refs"][0]["engine"], "pymupdf")
        self.assertEqual(result["revision"], 4)


if __name__ == "__main__":
    unittest.main()
