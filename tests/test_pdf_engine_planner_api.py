"""API tests for the read-only PDF operation planner."""
import base64
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx
import pymupdf
import main


class PdfEnginePlannerApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        main._request_limiter = main.SlidingWindowRateLimiter(max_keys=4096)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://testserver",
        )

    async def asyncTearDown(self):
        await self.client.aclose()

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

    async def test_planner_endpoint_exposes_unified_edit_fallback_workflow(self):
        response = await self.client.post(
            "/api/pdf/operations/plan",
            json={
                "operations": ["edit_document"],
                "context": {
                    "has_sufficient_native_text": False,
                    "handwriting_candidate": True,
                    "decorative_text_candidate": True,
                },
            },
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        payload = response.json()
        self.assertEqual(payload["fallback_policy"]["preferred"], "native_source_edit")
        self.assertTrue(payload["fallback_policy"]["requires_roundtrip_validation"])
        self.assertFalse(payload["pdf_written"])
        steps = {step["id"].split(".", 1)[1]: step for step in payload["steps"]}
        self.assertEqual(steps["ocr"]["when"], "when_text_layer_is_missing_or_incomplete")
        self.assertEqual(steps["overlay_fallback"]["when"], "when_native_edit_is_unsupported_or_rejected")
        self.assertIn("muharaf", payload["specialist_candidates"])
        self.assertTrue(any("Handwriting mode is experimental" in warning for warning in payload["warnings"]))

    async def test_edit_assist_keeps_native_text_and_skips_unneeded_ocr(self):
        document = pymupdf.open()
        page = document.new_page(width=595, height=842)
        page.insert_text((72, 100), "Native searchable source text")
        source = document.tobytes()
        document.close()

        response = await self.client.post(
            "/api/pdf/edit-assist",
            files={"file": ("native.pdf", source, "application/pdf")},
            data={"operations": "[]"},
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertEqual(response.headers["x-edit-assist-status"], "native-applied")
        report = json.loads(base64.urlsafe_b64decode(
            response.headers["x-edit-assist-report"].encode("ascii")
        ))
        self.assertEqual(report["workflow"], "single_pdf_native_edit_then_ocr_recovery")
        self.assertEqual(report["ocr_text_layer"], "not_needed")
        self.assertEqual(report["ocr_pages"], [])
        self.assertEqual(report["skipped_pages"][0]["reason"], "native_text_present")
        self.assertFalse(report["source_modified"])
        with pymupdf.open(stream=response.content, filetype="pdf") as output:
            self.assertIn("Native searchable source text", output[0].get_text())

    async def test_image_only_ocr_reports_handwriting_and_decorative_style_hints(self):
        document = pymupdf.open()
        document.new_page(width=595, height=842)
        source = document.tobytes()
        document.close()
        ocr_result = {
            "lines": [{
                "text": "Stylized note",
                "bbox": [100, 100, 320, 150],
            }],
            "engine": "test-hybrid",
            "quality_assessment": {"confidence": 0.91},
            "engines": ["test-hybrid"],
        }
        style_result = {
            "handwriting_candidate": True,
            "style_classification": "decorative_or_irregular",
            "style_confidence": 0.74,
            "ink_color": "#222222",
            "background_color": "#ffffff",
            "background_complexity": "low",
        }
        with patch("main._run_ocr", new=AsyncMock(return_value=ocr_result)), patch(
            "main.analyze_text_style", return_value=style_result
        ):
            response = await self.client.post(
                "/api/pdf/edit-assist",
                files={"file": ("scan.pdf", source, "application/pdf")},
                data={"operations": "[]"},
            )
        self.assertEqual(response.status_code, 200, response.text[:300])
        report = json.loads(base64.urlsafe_b64decode(
            response.headers["x-edit-assist-report"].encode("ascii")
        ))
        self.assertEqual(report["style_analysis"][0]["handwriting_candidate_count"], 1)
        self.assertEqual(report["style_analysis"][0]["decorative_candidate_count"], 1)
        self.assertTrue(report["style_analysis"][0]["requires_human_review"])
        self.assertTrue(any("مرشحات كتابة يدوية/زخرفية" in warning for warning in report["warnings"]))
        with pymupdf.open(stream=response.content, filetype="pdf") as output:
            self.assertIn("Stylized note", output[0].get_text())

    async def test_edit_assist_reports_failed_native_edit_without_losing_source(self):
        document = pymupdf.open()
        page = document.new_page(width=595, height=842)
        page.insert_text((72, 100), "Keep this original text")
        source = document.tobytes()
        document.close()

        response = await self.client.post(
            "/api/pdf/edit-assist",
            files={"file": ("native.pdf", source, "application/pdf")},
            data={"operations": json.dumps([{"action": "replace"}])},
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        report = json.loads(base64.urlsafe_b64decode(
            response.headers["x-edit-assist-report"].encode("ascii")
        ))
        self.assertEqual(report["native_edits"][0]["status"], "not_applied")
        self.assertEqual(response.headers["x-edit-assist-status"], "native-edit-failed")
        self.assertEqual(report["ocr_text_layer"], "not_needed")
        with pymupdf.open(stream=response.content, filetype="pdf") as output:
            self.assertIn("Keep this original text", output[0].get_text())

    async def test_planner_endpoint_rejects_unknown_operation(self):
        response = await self.client.post(
            "/api/pdf/operations/plan",
            json={"operations": ["not_a_pdf_operation"]},
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
