"""API integration tests for canonical PDF inspection."""
import unittest

import httpx
import pymupdf
import main


def sample_pdf():
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=400)
    page.insert_text((30, 50), "Alfalqi API inspection", fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


class DocumentInspectionApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://testserver",
        )

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_inspect_endpoint_returns_canonical_snapshot(self):
        response = await self.client.post(
            "/api/pdf/document/inspect",
            files={"file": ("sample.pdf", sample_pdf(), "application/pdf")},
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        payload = response.json()
        self.assertEqual(payload["schema_version"], "1.0")
        self.assertEqual(len(payload["pages"]), 1)
        self.assertEqual(payload["metadata"]["import_engine"], "pymupdf")
        self.assertIn("Alfalqi API inspection", " ".join(
            item.get("text") or "" for item in payload["objects"]
        ))

    async def test_inspect_endpoint_rejects_non_pdf_upload(self):
        response = await self.client.post(
            "/api/pdf/document/inspect",
            files={"file": ("not.pdf", b"not a PDF", "application/pdf")},
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
