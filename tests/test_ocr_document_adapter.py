"""Unit and API tests for importing OCR evidence into the canonical document model."""
import hashlib
import unittest
from unittest.mock import patch

import httpx
import pymupdf

import main
import ocr_document_adapter
from ocr_document_adapter import ocr_pages_to_snapshot


SOURCE = hashlib.sha256(b"canonical OCR source").hexdigest()


def page_entry(
    *,
    page=1,
    width_points=500,
    height_points=1000,
    crop_width_points=None,
    crop_height_points=None,
    rotation=0,
    image_width=1000,
    image_height=2000,
    lines=None,
):
    entry = {
        "page": page,
        "width_points": width_points,
        "height_points": height_points,
        "rotation": rotation,
        "ocr": {
            "engine": "hybrid",
            "image_width": image_width,
            "image_height": image_height,
            "quality_assessment": {"score": 0.87},
            "layout": {"direction": "rtl", "column_count": 1},
            "lines": lines if lines is not None else [{
                "text": "مرحبا بالعالم",
                "confidence": 91.5,
                "bbox": [100, 200, 500, 260],
                "engine": "tesseract",
                "reading_order": 0,
                "direction": "rtl",
                "words": [
                    {"text": "مرحبا", "confidence": 94, "bbox": [100, 200, 280, 260]},
                    {"text": "بالعالم", "confidence": 89, "bbox": [290, 200, 500, 260]},
                ],
            }],
        },
    }
    if crop_width_points is not None:
        entry["crop_width_points"] = crop_width_points
    if crop_height_points is not None:
        entry["crop_height_points"] = crop_height_points
    return entry


class OcrDocumentAdapterTests(unittest.TestCase):
    def test_page_iterator_consumption_is_bounded_by_document_page_limit(self):
        consumed = []

        def page_stream():
            for index in range(10):
                consumed.append(index)
                yield page_entry(page=index + 1)

        with patch.object(ocr_document_adapter, "MAX_PAGES", 2):
            with self.assertRaisesRegex(ValueError, "between 1 and 2"):
                ocr_pages_to_snapshot(page_stream(), source_sha256=SOURCE)
        self.assertEqual(consumed, [0, 1, 2])

    def test_line_budget_counts_all_lines_across_pages_including_invalid_lines(self):
        entries = [
            page_entry(page=1, lines=[None, None]),
            page_entry(page=2, lines=[None]),
        ]
        with patch.object(ocr_document_adapter, "MAX_LINES", 2):
            with self.assertRaisesRegex(ValueError, "2-line document limit"):
                ocr_pages_to_snapshot(entries, source_sha256=SOURCE)

    def test_page_iterator_accepts_exact_document_page_limit(self):
        with patch.object(ocr_document_adapter, "MAX_PAGES", 2):
            snapshot = ocr_pages_to_snapshot(
                (page_entry(page=index + 1) for index in range(2)),
                source_sha256=SOURCE,
            )
        self.assertEqual(len(snapshot.pages), 2)
        self.assertEqual([page.index for page in snapshot.pages], [0, 1])

    def test_converts_pixel_geometry_and_confidence_to_read_only_pdf_objects(self):
        snapshot = ocr_pages_to_snapshot([page_entry()], source_sha256=SOURCE)
        self.assertEqual(snapshot.metadata["import_engine"], "ocr")
        self.assertTrue(snapshot.metadata["read_only"])
        self.assertEqual(len(snapshot.pages), 1)
        self.assertEqual(len(snapshot.objects), 1)
        item = snapshot.objects[0]
        self.assertEqual(item.text, "مرحبا بالعالم")
        self.assertEqual(
            (item.bounds.x0, item.bounds.y0, item.bounds.x1, item.bounds.y1),
            (50, 100, 250, 130),
        )
        self.assertAlmostEqual(item.confidence, 0.915)
        self.assertFalse(item.editable)
        self.assertEqual(item.source_refs[0].engine, "tesseract")
        self.assertEqual(len(item.metadata["words"]), 2)
        self.assertEqual(item.metadata["direction"], "rtl")
        self.assertEqual(snapshot.pages[0].metadata["coordinate_space"],
                         "unrotated-cropbox-top-left-points")

    def test_rotated_page_coordinates_are_mapped_back_to_unrotated_cropbox(self):
        entry = page_entry(
            width_points=500,
            height_points=300,
            crop_width_points=300,
            crop_height_points=500,
            rotation=90,
            image_width=1000,
            image_height=600,
            lines=[{
                "text": "rotated",
                "confidence": 80,
                "bbox": [100, 100, 300, 200],
                "engine": "paddleocr",
            }],
        )
        snapshot = ocr_pages_to_snapshot([entry], source_sha256=SOURCE)
        item = snapshot.objects[0]
        self.assertEqual((snapshot.pages[0].width, snapshot.pages[0].height), (300, 500))
        self.assertEqual(
            (item.bounds.x0, item.bounds.y0, item.bounds.x1, item.bounds.y1),
            (50, 350, 100, 450),
        )

    def test_ids_are_deterministic_and_source_specific(self):
        first = ocr_pages_to_snapshot([page_entry()], source_sha256=SOURCE)
        second = ocr_pages_to_snapshot([page_entry()], source_sha256=SOURCE)
        other = ocr_pages_to_snapshot([page_entry()], source_sha256="b" * 64)
        self.assertEqual(first.document_id, second.document_id)
        self.assertEqual(first.pages[0].page_id, second.pages[0].page_id)
        self.assertEqual(first.objects[0].object_id, second.objects[0].object_id)
        self.assertNotEqual(first.document_id, other.document_id)
        self.assertFalse(first.objects[0].editable)

    def test_invalid_lines_are_skipped_and_reported(self):
        entry = page_entry(lines=[
            {"text": "valid", "bbox": [10, 10, 40, 30], "confidence": 90},
            {"text": "outside", "bbox": [5000, 5000, 5100, 5100]},
            {"text": "", "bbox": [10, 10, 40, 30]},
            None,
        ])
        snapshot = ocr_pages_to_snapshot([entry], source_sha256=SOURCE)
        self.assertEqual(len(snapshot.objects), 1)
        self.assertEqual(snapshot.metadata["skipped_lines"], 3)

    def test_empty_ocr_page_is_preserved(self):
        entry = page_entry(lines=[])
        snapshot = ocr_pages_to_snapshot([entry], source_sha256=SOURCE)
        self.assertEqual(len(snapshot.pages), 1)
        self.assertEqual(snapshot.objects, ())

    def test_word_evidence_has_a_document_wide_budget_and_reports_truncation(self):
        with patch.object(ocr_document_adapter, "MAX_WORDS_PER_DOCUMENT", 1):
            snapshot = ocr_pages_to_snapshot([page_entry()], source_sha256=SOURCE)
        self.assertEqual(snapshot.metadata["imported_words"], 1)
        self.assertEqual(snapshot.metadata["skipped_words"], 1)
        self.assertEqual(len(snapshot.objects[0].metadata["words"]), 1)

    def test_text_evidence_has_a_document_wide_character_budget(self):
        with patch.object(ocr_document_adapter, "MAX_TEXT_CHARS_PER_DOCUMENT", 5):
            snapshot = ocr_pages_to_snapshot([page_entry()], source_sha256=SOURCE)
        self.assertEqual(snapshot.objects, ())
        self.assertEqual(snapshot.metadata["imported_text_chars"], 0)
        self.assertEqual(snapshot.metadata["skipped_text_chars"], len("مرحبا بالعالم"))
        self.assertEqual(snapshot.metadata["skipped_lines"], 1)

    def test_word_evidence_obeys_character_budget_and_reports_skipped_text(self):
        entry = page_entry(lines=[{
            "text": "ok",
            "bbox": [10, 10, 40, 30],
            "words": [
                {"text": "كلمة", "bbox": [10, 10, 20, 30]},
                {"text": "ثانية", "bbox": [21, 10, 40, 30]},
            ],
        }])
        with patch.object(ocr_document_adapter, "MAX_TEXT_CHARS_PER_DOCUMENT", 6):
            snapshot = ocr_pages_to_snapshot([entry], source_sha256=SOURCE)
        self.assertEqual(snapshot.metadata["imported_text_chars"], 6)
        self.assertEqual(snapshot.metadata["skipped_text_chars"], len("ثانية"))
        self.assertEqual(snapshot.metadata["imported_words"], 1)
        self.assertEqual(snapshot.metadata["skipped_words"], 1)
        self.assertEqual(len(snapshot.objects[0].metadata["words"]), 1)

    def test_invalid_word_evidence_is_counted_as_skipped(self):
        entry = page_entry(lines=[{
            "text": "line",
            "bbox": [10, 10, 40, 30],
            "words": [
                {"text": "valid", "bbox": [10, 10, 20, 30]},
                {"text": "bad geometry", "bbox": [5000, 5000, 5100, 5100]},
                {"text": "   ", "bbox": [21, 10, 30, 30]},
                None,
            ],
        }])
        snapshot = ocr_pages_to_snapshot([entry], source_sha256=SOURCE)
        self.assertEqual(snapshot.metadata["imported_words"], 1)
        self.assertEqual(snapshot.metadata["skipped_words"], 3)
        self.assertEqual([word["text"] for word in snapshot.objects[0].metadata["words"]], ["valid"])

    def test_invalid_line_geometry_does_not_consume_text_budget(self):
        entry = page_entry(lines=[
            {"text": "invalid geometry", "bbox": [5000, 5000, 5100, 5100]},
            {"text": "valid", "bbox": [10, 10, 40, 30]},
        ])
        snapshot = ocr_pages_to_snapshot([entry], source_sha256=SOURCE)
        self.assertEqual([item.text for item in snapshot.objects], ["valid"])
        self.assertEqual(snapshot.metadata["imported_text_chars"], len("valid"))

    def test_rejects_invalid_source_hash_page_order_and_dimensions(self):
        with self.assertRaisesRegex(ValueError, "source_sha256"):
            ocr_pages_to_snapshot([page_entry()], source_sha256="bad")
        with self.assertRaisesRegex(ValueError, "contiguous"):
            ocr_pages_to_snapshot([page_entry(page=2)], source_sha256=SOURCE)
        bad = page_entry(image_width=0)
        with self.assertRaisesRegex(ValueError, "image_width"):
            ocr_pages_to_snapshot([bad], source_sha256=SOURCE)
        bad_rotation = page_entry(rotation=45)
        with self.assertRaisesRegex(ValueError, "rotation"):
            ocr_pages_to_snapshot([bad_rotation], source_sha256=SOURCE)


class OcrDocumentAdapterApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        main._request_limiter = main.SlidingWindowRateLimiter(max_keys=4096)
        self.guard = patch.object(main, "_guard_expensive_request", lambda *args, **kwargs: None)
        self.guard.start()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://testserver",
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        self.guard.stop()

    @staticmethod
    def sample_pdf():
        doc = pymupdf.open()
        doc.new_page(width=300, height=200)
        payload = doc.tobytes()
        doc.close()
        return payload

    async def test_pdf_ocr_opt_in_returns_canonical_snapshot_without_changing_default_shape(self):
        fake_ocr = {
            "engine": "tesseract",
            "image_width": 600,
            "image_height": 400,
            "lines": [{
                "text": "API OCR snapshot",
                "confidence": 88,
                "bbox": [100, 100, 300, 150],
                "engine": "tesseract",
            }],
        }
        with patch("main._native_pdf_page_result", return_value=fake_ocr):
            default_response = await self.client.post(
                "/api/ocr/pdf",
                files={"file": ("sample.pdf", self.sample_pdf(), "application/pdf")},
                data={"language": "eng", "dpi": "144"},
            )
        self.assertEqual(default_response.status_code, 200, default_response.text[:300])
        self.assertNotIn("document_snapshot", default_response.json())

        with patch("main._native_pdf_page_result", return_value=fake_ocr):
            response = await self.client.post(
                "/api/ocr/pdf",
                files={"file": ("sample.pdf", self.sample_pdf(), "application/pdf")},
                data={
                    "language": "eng",
                    "dpi": "144",
                    "include_document_snapshot": "true",
                },
            )
        self.assertEqual(response.status_code, 200, response.text[:300])
        payload = response.json()
        snapshot = payload["document_snapshot"]
        self.assertEqual(snapshot["metadata"]["import_engine"], "ocr")
        self.assertEqual(snapshot["pages"][0]["width"], 300)
        self.assertEqual(snapshot["pages"][0]["height"], 200)
        self.assertIn("API OCR snapshot", [item["text"] for item in snapshot["objects"]])
        self.assertFalse(snapshot["objects"][0]["editable"])
        self.assertEqual(snapshot["objects"][0]["source_refs"][0]["engine"], "tesseract")


if __name__ == "__main__":
    unittest.main()
