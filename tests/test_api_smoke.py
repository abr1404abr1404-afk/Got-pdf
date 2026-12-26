"""ASGI smoke tests for the public FastAPI contract.

These tests intentionally avoid OCR model downloads and external services. They
verify that the app imports, the health endpoint responds, and every documented
API route is registered. Feature-specific behavior remains covered by the
focused unit tests in this directory.
"""
import unittest

import httpx

import main


EXPECTED_ROUTES = {
    ("GET", "/api/health"),
    ("POST", "/api/convert/office-to-pdf"),
    ("POST", "/api/pdf/searchable"),
    ("POST", "/api/pdf/unlock"),
    ("POST", "/api/convert/pdf-to-docx"),
    ("POST", "/api/pdf/objects/inspect"),
    ("POST", "/api/pdf/text-order/diagnose"),
    ("POST", "/api/pdf/objects/edit"),
    ("POST", "/api/pdf/images/list"),
    ("POST", "/api/pdf/images/edit"),
    ("POST", "/api/pdf/redact"),
    ("POST", "/api/compress/pdf"),
    ("POST", "/api/export/docx"),
    ("POST", "/api/export/xlsx"),
    ("POST", "/api/assistant/chat"),
    ("POST", "/api/assistant/extract"),
    ("POST", "/api/document/parse"),
    ("POST", "/api/ocr/image"),
    ("POST", "/api/ocr/pdf"),
    ("POST", "/api/pdf/compare"),
}


class ApiSmokeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.transport = httpx.ASGITransport(app=main.app)
        self.client = httpx.AsyncClient(
            transport=self.transport, base_url="http://testserver"
        )

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_health_endpoint_returns_service_capabilities(self):
        response = await self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIs(payload.get("ok"), True)
        self.assertEqual(payload.get("service"), main.APP_NAME)
        self.assertIn("mode", payload)
        self.assertIn("arabic_ocr_ready", payload)
        self.assertIn("searchable_pdf_available", payload)
        capabilities = payload.get("capabilities", {})
        for feature in (
            "ocr.image", "ocr.pdf", "pdf.searchable", "pdf.unlock",
            "pdf.to_docx", "pdf.inspect", "pdf.text_order_diagnostic", "pdf.objects.edit",
            "pdf.images.list", "pdf.images.edit", "pdf.redact",
            "pdf.compress", "pdf.compare", "export.docx", "export.xlsx",
            "convert.office_to_pdf", "assistant.chat", "assistant.extract",
        ):
            with self.subTest(feature=feature):
                self.assertIn(feature, capabilities)
                self.assertIn("available", capabilities[feature])
        self.assertIn("configured", capabilities["convert.office_to_pdf"])
        self.assertIn("configured", capabilities["assistant.chat"])

    async def test_all_expected_api_routes_are_registered(self):
        schema_response = await self.client.get("/openapi.json")
        self.assertEqual(schema_response.status_code, 200)
        schema = schema_response.json()
        actual = {
            (method.upper(), path)
            for path, operations in schema.get("paths", {}).items()
            for method in operations
            if method.lower() in {"get", "post", "put", "patch", "delete"}
        }
        self.assertTrue(
            EXPECTED_ROUTES.issubset(actual),
            f"Missing API routes: {sorted(EXPECTED_ROUTES - actual)}",
        )

    async def test_post_routes_reject_missing_required_inputs_cleanly(self):
        post_routes = sorted(path for method, path in EXPECTED_ROUTES if method == "POST")
        for path in post_routes:
            with self.subTest(path=path):
                response = await self.client.post(path)
                self.assertEqual(
                    response.status_code, 422,
                    f"{path} should reject a request missing required inputs; "
                    f"received {response.status_code}: {response.text[:300]}",
                )

    async def test_text_order_diagnostic_endpoint_is_read_only(self):
        document = main.pymupdf.open()
        page = document.new_page()
        page.insert_text((72, 72), "API diagnostic", fontname="helv", fontsize=12)
        source = document.tobytes()
        document.close()
        response = await self.client.post(
            "/api/pdf/text-order/diagnose",
            files={"file": ("diagnostic.pdf", source, "application/pdf")},
        )
        self.assertEqual(response.status_code, 200, response.text[:500])
        payload = response.json()
        self.assertEqual(payload["mode"], "read_only_text_order_diagnostic")
        self.assertFalse(payload["pdf_modified"])
        self.assertEqual(payload["page_count"], 1)
        self.assertIn("API diagnostic", payload["pages"][0]["pymupdf"]["text"])

    async def test_unknown_api_route_returns_not_found(self):
        response = await self.client.get("/api/__smoke_test_unknown_route__")
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
