"""API tests for read-only PDF table inspection."""
import unittest
from unittest.mock import patch

import httpx
import pymupdf

import main


def make_table_pdf():
    document = pymupdf.open()
    page = document.new_page(width=420, height=260)
    xs = [40, 210, 370]
    ys = [40, 105, 170]
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]), color=(0, 0, 0), width=0.8)
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y), color=(0, 0, 0), width=0.8)
    values = (("الاسم", "القيمة"), ("أحمد", "١٢٣"))
    for row_index, row in enumerate(values):
        for column_index, value in enumerate(row):
            page.insert_text(
                (xs[column_index] + 8, ys[row_index] + 38),
                value,
                fontsize=12,
            )
    payload = document.tobytes()
    document.close()
    return payload


class PdfTableInspectionApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._rate_guard = patch.object(
            main, "_guard_expensive_request", lambda *args, **kwargs: None
        )
        self._rate_guard.start()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://testserver",
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        self._rate_guard.stop()

    async def test_inspects_arabic_table_without_writing_pdf(self):
        source = make_table_pdf()
        response = await self.client.post(
            "/api/pdf/tables/inspect",
            files={"file": ("arabic-table.pdf", source, "application/pdf")},
            data={"page_number": "1", "strategy": "lines"},
        )
        self.assertEqual(response.status_code, 200, response.text[:500])
        payload = response.json()
        self.assertEqual(payload["page_number"], 1)
        self.assertEqual(payload["strategy"], "lines")
        self.assertTrue(payload["tables"])
        self.assertEqual(payload["tables"][0]["rows"][0][0]["text"], "الاسم")
        self.assertEqual(payload["tables"][0]["rows"][1][0]["text"], "أحمد")
        self.assertFalse(payload["source_modified"])
        self.assertFalse(payload["pdf_written"])
        self.assertFalse(payload["editable"])
        self.assertTrue(payload["review_required"])

    async def test_rejects_page_number_outside_document(self):
        response = await self.client.post(
            "/api/pdf/tables/inspect",
            files={"file": ("table.pdf", make_table_pdf(), "application/pdf")},
            data={"page_number": "2"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("page_number", response.text)

    async def test_rejects_unknown_detection_strategy(self):
        response = await self.client.post(
            "/api/pdf/tables/inspect",
            files={"file": ("table.pdf", make_table_pdf(), "application/pdf")},
            data={"strategy": "guess"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("strategy", response.text)

    async def test_rejects_non_pdf_upload(self):
        response = await self.client.post(
            "/api/pdf/tables/inspect",
            files={"file": ("not-pdf.pdf", b"not a pdf", "application/pdf")},
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
