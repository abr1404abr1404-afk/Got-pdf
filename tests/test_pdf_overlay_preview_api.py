"""Integration tests for the read-only PDF overlay preview API."""
import json
import unittest

import httpx
import pymupdf

import main
from document_operations import DocumentOperation, OperationTransaction
from document_model import Rect
from pdf_editor_session import PDFEditorSession
from request_limits import SlidingWindowRateLimiter


def sample_pdf():
    document = pymupdf.open()
    page = document.new_page(width=300, height=400)
    page.insert_text((30, 50), "Imported source text", fontsize=12)
    payload = document.tobytes()
    document.close()
    return payload


class OverlayPreviewApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Each API test starts with a fresh limiter so earlier test requests do not
        # consume the per-minute budget of later cases sharing the ASGI client IP.
        main._request_limiter = SlidingWindowRateLimiter()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://testserver",
        )
        self.source = sample_pdf()
        self.session = PDFEditorSession.open(self.source)
        self.page_id = self.session.snapshot.pages[0].page_id

    async def asyncTearDown(self):
        await self.client.aclose()

    async def post_preview_payload(self, transaction_json, *, source=None, page_id=None):
        return await self.client.post(
            "/api/pdf/document/overlay-preview",
            files={
                "file": ("sample.pdf", self.source if source is None else source, "application/pdf"),
                "transaction": (None, transaction_json),
                "page_id": (None, self.page_id if page_id is None else page_id),
            },
        )

    async def post_preview(self, transaction):
        return await self.post_preview_payload(
            json.dumps(transaction.to_dict(), ensure_ascii=False)
        )

    async def test_preview_returns_user_overlay_draw_commands_only(self):
        overlay = self.session.create_overlay_object(
            page_id=self.page_id,
            kind="text",
            bounds=Rect(40, 80, 180, 120),
            text="مرحبا بالعالم",
            metadata={
                "alfalqi_style": {
                    "font_family": "Noto Naskh Arabic",
                    "font_size": 16,
                    "fill": "#112233",
                    "text_align": "start",
                },
                "text_direction": [-1, 0],
            },
        )
        transaction = OperationTransaction(
            document_id=self.session.snapshot.document_id,
            expected_revision=0,
            operations=(DocumentOperation.add_object(overlay),),
            label="Preview Arabic overlay",
        )

        response = await self.post_preview(transaction)

        self.assertEqual(response.status_code, 200, response.text[:500])
        payload = response.json()
        self.assertEqual(len(payload["commands"]), 1)
        self.assertEqual(payload["commands"][0]["text"], "مرحبا بالعالم")
        self.assertEqual(payload["commands"][0]["text_direction"], [-1.0, 0.0])
        self.assertFalse(payload["writes_pdf_bytes"])
        self.assertFalse(payload["imported_objects_included"])

    async def test_preview_rejects_operations_on_imported_pdf_objects(self):
        imported = next(
            item for item in self.session.snapshot.objects
            if item.kind == "text" and item.text
        )
        transaction = OperationTransaction(
            document_id=self.session.snapshot.document_id,
            expected_revision=0,
            operations=(
                DocumentOperation.move_object(
                    imported.object_id, Rect(40, 80, 180, 120)
                ),
            ),
        )

        response = await self.post_preview(transaction)

        self.assertEqual(response.status_code, 400)
        self.assertIn("Alfalqi-created", response.text)

    async def test_preview_rejects_unknown_page(self):
        overlay = self.session.create_overlay_object(
            page_id=self.page_id,
            kind="text",
            bounds=Rect(40, 80, 180, 120),
            text="preview",
        )
        transaction = OperationTransaction(
            document_id=self.session.snapshot.document_id,
            expected_revision=0,
            operations=(DocumentOperation.add_object(overlay),),
        )
        self.page_id = "00000000-0000-0000-0000-000000000000"

        response = await self.post_preview(transaction)

        self.assertEqual(response.status_code, 400)

    async def test_preview_rejects_malformed_transaction_json(self):
        response = await self.post_preview_payload("{not-json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("not valid JSON", response.text)

    async def test_preview_rejects_transaction_over_two_megabytes_before_parsing(self):
        oversized = " " * (2 * 1024 * 1024 + 1)
        response = await self.post_preview_payload(oversized)
        self.assertEqual(response.status_code, 413)
        self.assertIn("2 MB transaction limit", response.text)

    async def test_preview_rejects_non_pdf_upload(self):
        response = await self.post_preview_payload("{}", source=b"not a PDF")
        self.assertEqual(response.status_code, 400)
        self.assertIn("PDF header", response.text)

    async def test_preview_rejects_empty_page_id(self):
        response = await self.post_preview_payload("{}", page_id="   ")
        self.assertEqual(response.status_code, 400)
        self.assertIn("page_id", response.text)

    async def test_preview_rejects_duplicate_multipart_fields(self):
        response = await self.client.post(
            "/api/pdf/document/overlay-preview",
            files=[
                ("file", ("sample.pdf", self.source, "application/pdf")),
                ("transaction", (None, "{}")),
                ("page_id", (None, self.page_id)),
                ("page_id", (None, self.page_id)),
            ],
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("exactly one", response.text)


if __name__ == "__main__":
    unittest.main()
