import unittest

from document_model import DocumentObject, DocumentPage, DocumentSnapshot, EngineObjectRef, Rect, stable_object_id
from document_snapshot_codec import snapshot_from_browser_dict


HASH = "a" * 64
DOC = "11111111-1111-4111-8111-111111111111"
PAGE = "22222222-2222-4222-8222-222222222222"


def payload():
    ref = EngineObjectRef("pdfjs", "text:0", "b" * 64)
    obj = DocumentObject(
        object_id=stable_object_id(DOC, PAGE, ref), page_id=PAGE, kind="text",
        bounds=Rect(10, 20, 80, 40), source_refs=(ref,), text="مرحبا",
    )
    page = DocumentPage(PAGE, 0, 600, 800, 0, Rect(0, 0, 600, 800))
    return DocumentSnapshot(DOC, 0, (page,), (obj,), source_sha256=HASH).to_dict()


class BrowserSnapshotCodecTests(unittest.TestCase):
    def test_accepts_bound_pdfjs_snapshot_and_forces_read_only(self):
        result = snapshot_from_browser_dict(payload(), expected_source_sha256=HASH)
        self.assertEqual(result.source_sha256, HASH)
        self.assertFalse(result.objects[0].editable)
        self.assertEqual(result.objects[0].source_refs[0].engine, "pdfjs")

    def test_rejects_invalid_page_limit(self):
        for limit in (0, -1, 501, True, 1.5):
            with self.subTest(limit=limit):
                with self.assertRaisesRegex(ValueError, "max_pages"):
                    snapshot_from_browser_dict(payload(), expected_source_sha256=HASH, max_pages=limit)

    def test_rejects_malformed_expected_source_hash(self):
        for digest in ("", "A" * 64, "g" * 64, "a" * 63, None):
            with self.subTest(digest=digest):
                with self.assertRaisesRegex(ValueError, "expected_source_sha256"):
                    snapshot_from_browser_dict(payload(), expected_source_sha256=digest)

    def test_rejects_boolean_page_index_and_revision(self):
        data = payload()
        data["pages"][0]["index"] = False
        with self.assertRaisesRegex(ValueError, "integer indexes"):
            snapshot_from_browser_dict(data, expected_source_sha256=HASH)
        data = payload()
        data["revision"] = True
        with self.assertRaisesRegex(ValueError, "revision"):
            snapshot_from_browser_dict(data, expected_source_sha256=HASH)

    def test_rejects_malformed_crop_box_and_non_object_metadata(self):
        data = payload()
        data["pages"][0]["crop_box"] = {"x0": 0, "y0": 0, "x1": 600, "y1": 800, "extra": 1}
        with self.assertRaisesRegex(ValueError, "exactly x0"):
            snapshot_from_browser_dict(data, expected_source_sha256=HASH)
        data = payload()
        data["objects"][0]["metadata"] = []
        with self.assertRaisesRegex(ValueError, "metadata must be a JSON object"):
            snapshot_from_browser_dict(data, expected_source_sha256=HASH)

    def test_rejects_boolean_geometry_and_confidence(self):
        data = payload()
        data["objects"][0]["bounds"]["x0"] = True
        with self.assertRaisesRegex(ValueError, "coordinates must be finite numbers"):
            snapshot_from_browser_dict(data, expected_source_sha256=HASH)
        data = payload()
        data["objects"][0]["confidence"] = False
        with self.assertRaisesRegex(ValueError, "confidence must be a number"):
            snapshot_from_browser_dict(data, expected_source_sha256=HASH)

    def test_rejects_non_finite_json_numbers(self):
        data = payload()
        data["objects"][0]["bounds"]["x0"] = float("nan")
        with self.assertRaisesRegex(ValueError, "unsupported JSON values"):
            snapshot_from_browser_dict(data, expected_source_sha256=HASH)

    def test_rejects_different_source_hash(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            snapshot_from_browser_dict(payload(), expected_source_sha256="c" * 64)

    def test_rejects_non_pdfjs_provenance(self):
        data = payload()
        data["objects"][0]["source_refs"][0]["engine"] = "pymupdf"
        with self.assertRaisesRegex(ValueError, "only PDF.js"):
            snapshot_from_browser_dict(data, expected_source_sha256=HASH)

    def test_rejects_client_claimed_editability(self):
        data = payload()
        data["objects"][0]["editable"] = True
        with self.assertRaisesRegex(ValueError, "editable"):
            snapshot_from_browser_dict(data, expected_source_sha256=HASH)

    def test_rejects_non_text_browser_objects(self):
        data = payload()
        data["objects"][0]["kind"] = "image"
        with self.assertRaisesRegex(ValueError, "text objects only"):
            snapshot_from_browser_dict(data, expected_source_sha256=HASH)

    def test_rejects_browser_text_outside_page(self):
        data = payload()
        data["objects"][0]["bounds"] = {"x0": 700, "y0": 20, "x1": 780, "y1": 40}
        with self.assertRaisesRegex(ValueError, "outside the page"):
            snapshot_from_browser_dict(data, expected_source_sha256=HASH)

    def test_rejects_non_contiguous_page_indexes(self):
        data = payload()
        data["pages"][0]["index"] = 2
        with self.assertRaisesRegex(ValueError, "contiguous"):
            snapshot_from_browser_dict(data, expected_source_sha256=HASH)


if __name__ == "__main__":
    unittest.main()
