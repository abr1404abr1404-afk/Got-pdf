"""API tests for the read-only PDF operation planner."""
import unittest

import httpx
import main


class PdfEnginePlannerApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://testserver",
        )

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_native_text_engine_status_does_not_enable_unlicensed_candidates(self):
        response = await self.client.get("/api/pdf/text-edit/engines")
        self.assertEqual(response.status_code, 200, response.text[:300])
        payload = response.json()
        self.assertEqual(payload["mode"], "capability_status_only")
        self.assertFalse(payload["native_text_edit_enabled"])
        self.assertIsNone(payload["selected_engine"])
        self.assertEqual(payload["registered_runtime_engines"], [])
        self.assertTrue(payload["existing_engines_preserved"])
        self.assertFalse(payload["source_modified"])
        self.assertFalse(payload["pdf_written"])
        # Paid commercial SDKs must never appear in the free-only candidate registry.
        self.assertNotIn("apryse_webviewer", payload["candidates"])
        self.assertNotIn("nutrient_web_sdk", payload["candidates"])
        self.assertIn("mupdf_js", payload["candidates"])
        self.assertIn("pdfium_native_text", payload["candidates"])
        self.assertEqual(
            payload["candidates"]["pdfium_native_text"]["state"],
            "experimental_adapter_not_registered",
        )

    async def test_engine_inventory_endpoint_lists_routing(self):
        response = await self.client.get("/api/pdf/engines")
        self.assertEqual(response.status_code, 200, response.text[:300])
        payload = response.json()
        self.assertEqual(payload["mode"], "read_only_capability_inventory")
        self.assertIn("pdfjs", payload["engines"])
        self.assertIn("pymupdf", payload["engines"])
        self.assertIn("harfbuzz", payload["engines"])
        self.assertIn("edit_paragraph", {item["operation"] for item in payload["engines"]["harfbuzz"]["routed_operations"]})
        self.assertFalse(payload["engines"]["harfbuzz"]["availability_confirmed"])
        self.assertFalse(payload["source_modified"])
        self.assertFalse(payload["pdf_written"])

    async def test_font_inspection_endpoint_reports_diagnostic_only(self):
        import pymupdf
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, 72), "Arabic font diagnostic", fontname="helv")
        data = doc.tobytes()
        doc.close()
        response = await self.client.post(
            "/api/pdf/fonts/inspect", files={"file": ("sample.pdf", data, "application/pdf")}
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        payload = response.json()
        self.assertEqual(payload["mode"], "read_only_pdf_font_encoding_diagnostic")
        self.assertGreaterEqual(payload["font_count"], 1)
        self.assertFalse(payload["arabic_editing_ready"])
        self.assertFalse(payload["pdf_modified"])
        self.assertFalse(payload["pdf_written"])

    async def test_font_inspection_endpoint_rejects_malformed_pdf(self):
        response = await self.client.post(
            "/api/pdf/fonts/inspect",
            files={"file": ("broken.pdf", b"%PDF-1.7\\nnot a valid pdf", "application/pdf")},
        )
        self.assertEqual(response.status_code, 400, response.text[:300])
        self.assertIn("valid PDF", response.text)

    async def test_planner_endpoint_returns_multi_engine_plan_without_pdf(self):
        response = await self.client.post(
            "/api/pdf/operations/plan",
            json={"operations": ["add_overlay"]},
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        payload = response.json()
        self.assertEqual(payload["mode"], "read_only")
        self.assertEqual(payload["selected_engines"], ["pdf_lib", "pymupdf"])
        self.assertFalse(payload["source_modified"])
        self.assertFalse(payload["pdf_written"])

    async def test_planner_endpoint_reports_native_paragraph_edit_as_blocked(self):
        response = await self.client.post(
            "/api/pdf/operations/plan",
            json={"operations": ["edit_paragraph"]},
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        payload = response.json()
        self.assertEqual(payload["status"], "blocked")
        self.assertTrue(payload["unavailable_capabilities"])

    async def test_planner_endpoint_rejects_unknown_operation(self):
        response = await self.client.post(
            "/api/pdf/operations/plan",
            json={"operations": ["not_a_pdf_operation"]},
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
