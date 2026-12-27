"""API tests for explicit, allowlisted PDF table-cell writing."""
import unittest
import unicodedata
from unittest.mock import patch

import httpx
import pymupdf

import main


def sample_pdf():
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=180)
    for x in (20, 150, 280):
        page.draw_line((x, 20), (x, 140), color=(0, 0, 0), width=1)
    for y in (20, 80, 140):
        page.draw_line((20, y), (280, y), color=(0, 0, 0), width=1)
    page.insert_text((30, 55), "Old", fontsize=11)
    page.insert_text((30, 165), "Outside", fontsize=10)
    payload = doc.tobytes()
    doc.close()
    return payload


class PdfTableCellWriteApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.guard = patch.object(main, "_guard_expensive_request", lambda *a, **k: None)
        self.guard.start()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://testserver",
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        self.guard.stop()

    async def test_cors_exposes_table_write_verification_headers(self):
        response = await self.client.options(
            "/api/pdf/tables/write-cell",
            headers={
                "Origin": "https://example.test",
                "Access-Control-Request-Method": "POST",
            },
        )
        self.assertEqual(response.status_code, 200)
        exposed = {
            value.strip().lower()
            for value in response.headers.get("access-control-expose-headers", "").split(",")
        }
        self.assertIn("x-source-modified", exposed)
        self.assertIn("x-manual-review-required", exposed)

    async def test_requires_explicit_layout_confirmation(self):
        response = await self.client.post(
            "/api/pdf/tables/write-cell",
            files={"file": ("table.pdf", sample_pdf(), "application/pdf")},
            data={
                "page_number": "1", "table_index": "0", "row_index": "0",
                "column_index": "0", "replacement_text": "New",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("confirmation", response.text)

    async def test_returns_new_pdf_using_detected_cell_and_allowlisted_font(self):
        candidate = {
            "table_index": 0, "bbox": [20, 20, 280, 140],
            "row_count": 2, "column_count": 2, "strategy": "lines",
            "rows": [
                [{"text": "Old", "bbox": [20, 20, 150, 80]}, {"text": "", "bbox": [150, 20, 280, 80]}],
                [{"text": "", "bbox": [20, 80, 150, 140]}, {"text": "", "bbox": [150, 80, 280, 140]}],
            ],
            "editable": False, "review_required": True,
        }
        generated = b"%PDF-1.7 test-copy"
        with patch.object(main, "extract_page_tables", return_value=[candidate]), patch.object(
            main, "resolve_table_font", return_value="/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf"
        ) as font_resolver, patch.object(
            main, "replace_existing_table_cell_text",
            return_value={"pdf_bytes": generated},
        ) as writer:
            response = await self.client.post(
                "/api/pdf/tables/write-cell",
                files={"file": ("table.pdf", sample_pdf(), "application/pdf")},
                data={
                    "page_number": "1", "table_index": "0", "row_index": "0",
                    "column_index": "0", "replacement_text": "New",
                    "font_id": "noto-naskh-arabic", "confirm_layout": "true",
                },
            )
        self.assertEqual(response.status_code, 200, response.text[:500])
        self.assertEqual(response.content, generated)
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertEqual(response.headers["x-source-modified"], "false")
        self.assertEqual(response.headers["x-manual-review-required"], "true")
        font_resolver.assert_called_once_with("noto-naskh-arabic", "New")
        writer.assert_called_once()
        self.assertEqual(writer.call_args.kwargs["cell_bbox"], [20, 20, 150, 80])
        self.assertTrue(writer.call_args.kwargs["confirm_layout"])

    async def test_rejects_empty_or_missing_cell(self):
        candidate = {
            "table_index": 0, "bbox": [20, 20, 280, 140],
            "row_count": 2, "column_count": 2, "strategy": "lines",
            "rows": [
                [{"text": "", "bbox": [20, 20, 150, 80]}, {"text": "", "bbox": [150, 20, 280, 80]}],
                [{"text": "", "bbox": [20, 80, 150, 140]}, {"text": "", "bbox": [150, 80, 280, 140]}],
            ],
            "editable": False, "review_required": True,
        }
        with patch.object(main, "extract_page_tables", return_value=[candidate]):
            response = await self.client.post(
                "/api/pdf/tables/write-cell",
                files={"file": ("table.pdf", sample_pdf(), "application/pdf")},
                data={
                    "page_number": "1", "table_index": "0", "row_index": "0",
                    "column_index": "0", "replacement_text": "New", "confirm_layout": "true",
                },
            )
        self.assertEqual(response.status_code, 422)
        self.assertIn("non-empty", response.text)


    async def test_malformed_pdf_returns_validation_error_not_server_error(self):
        response = await self.client.post(
            "/api/pdf/tables/write-cell",
            files={"file": ("broken.pdf", b"%PDF-1.7\nnot-a-valid-pdf", "application/pdf")},
            data={
                "page_number": "1", "table_index": "0", "row_index": "0",
                "column_index": "0", "replacement_text": "New",
                "confirm_layout": "true",
            },
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("PDF", response.text)


    async def test_real_api_writer_round_trip_on_synthetic_bordered_pdf(self):
        # Exercise table detection, local font resolution, and the real writer
        # together. This is intentionally a synthetic fixture, not a user PDF.
        import os

        candidates = (
            "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        )
        if not any(os.path.isfile(path) for path in candidates):
            self.skipTest("No local Arabic-capable runtime font is installed.")

        source = sample_pdf()
        original = bytes(source)
        response = await self.client.post(
            "/api/pdf/tables/write-cell",
            files={"file": ("synthetic-table.pdf", source, "application/pdf")},
            data={
                "page_number": "1",
                "table_index": "0",
                "row_index": "0",
                "column_index": "0",
                "replacement_text": "قيمة جديدة",
                "font_id": "noto-naskh-arabic",
                "confirm_layout": "true",
            },
        )
        self.assertEqual(response.status_code, 200, response.text[:500])
        self.assertEqual(source, original)
        self.assertNotEqual(response.content, original)
        self.assertEqual(response.headers["x-source-modified"], "false")
        self.assertEqual(response.headers["x-manual-review-required"], "true")

        # The response must be a reopenable PDF, and the selected cell must
        # contain extractable replacement text after the real writer runs.
        output = pymupdf.open(stream=response.content, filetype="pdf")
        try:
            self.assertEqual(output.page_count, 1)
            page_text = output[0].get_text()
            self.assertIn("Outside", page_text)
            self.assertNotIn("Old", page_text)
            normalized_text = unicodedata.normalize("NFKC", page_text)
            self.assertTrue(any(0x0600 <= ord(char) <= 0x08FF for char in normalized_text))
        finally:
            output.close()


if __name__ == "__main__":
    unittest.main()
