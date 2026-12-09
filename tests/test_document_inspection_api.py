"""API integration tests for canonical PDF inspection."""
import hashlib
import json
import unittest
from unittest.mock import patch

import httpx
import pymupdf
import main
from document_model import DocumentObject, EngineObjectRef, Rect, stable_object_id


def sample_pdf():
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=400)
    page.insert_text((30, 50), "Alfalqi API inspection", fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


class DocumentInspectionApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Each API test gets an isolated in-process rate-limit window. The
        # limiter is process-global in production, but sharing its history
        # across tests makes unrelated endpoint tests order-dependent.
        main._request_limiter = main.SlidingWindowRateLimiter(max_keys=4096)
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

    async def test_reconcile_endpoint_validates_and_merges_pdfjs_provenance(self):
        pdf_bytes = sample_pdf()
        inspected = await self.client.post(
            "/api/pdf/document/inspect",
            files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
        )
        self.assertEqual(inspected.status_code, 200, inspected.text[:300])
        server = inspected.json()
        native_text = next(
            item for item in server["objects"]
            if item.get("kind") == "text" and item.get("text")
        )
        page = server["pages"][0]
        ref = EngineObjectRef("pdfjs", "page:0/text:0", "f" * 64)
        browser_object = DocumentObject(
            object_id=stable_object_id(server["document_id"], page["page_id"], ref),
            page_id=page["page_id"],
            kind="text",
            bounds=Rect(**native_text["bounds"]),
            source_refs=(ref,),
            text=native_text["text"],
            editable=False,
        )
        forged_ref = EngineObjectRef("pdfjs", "page:0/text:999", "e" * 64)
        forged_object = DocumentObject(
            object_id=stable_object_id(server["document_id"], page["page_id"], forged_ref),
            page_id=page["page_id"],
            kind="text",
            bounds=Rect(10, 350, 180, 370),
            source_refs=(forged_ref,),
            text="FORGED BROWSER TEXT",
            editable=False,
        )
        browser_snapshot = {
            "schema_version": "1.0",
            "document_id": server["document_id"],
            "revision": 0,
            "source_sha256": hashlib.sha256(pdf_bytes).hexdigest(),
            "pages": server["pages"],
            "objects": [
                {
                    "object_id": item.object_id,
                    "page_id": item.page_id,
                    "kind": item.kind,
                    "bounds": item.bounds.to_dict(),
                    "source_refs": [{"engine": source.engine, "source_id": source.source_id, "fingerprint": source.fingerprint}],
                    "text": item.text,
                    "editable": False,
                }
                for item, source in ((browser_object, ref), (forged_object, forged_ref))
            ],
        }
        response = await self.client.post(
            "/api/pdf/document/reconcile",
            files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
            data={"browser_snapshot": json.dumps(browser_snapshot, ensure_ascii=False)},
        )
        self.assertEqual(response.status_code, 200, response.text[:500])
        merged = response.json()
        corroborated = next(
            item for item in merged["objects"]
            if any(source["engine"] == "pdfjs" for source in item["source_refs"])
        )
        self.assertFalse(corroborated["editable"])
        self.assertEqual(corroborated["text"], native_text["text"])
        self.assertNotIn("FORGED BROWSER TEXT", [item.get("text") for item in merged["objects"]])

    async def test_reconcile_endpoint_rejects_snapshot_for_another_pdf(self):
        pdf_bytes = sample_pdf()
        inspected = await self.client.post(
            "/api/pdf/document/inspect",
            files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
        )
        server = inspected.json()
        browser_snapshot = {
            "schema_version": "1.0",
            "document_id": server["document_id"],
            "revision": 0,
            "source_sha256": "0" * 64,
            "pages": server["pages"],
            "objects": [],
        }
        response = await self.client.post(
            "/api/pdf/document/reconcile",
            files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
            data={"browser_snapshot": json.dumps(browser_snapshot)},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("SHA-256", response.text)

    async def test_inspect_endpoint_uses_expensive_request_guard(self):
        with patch.object(main, "_guard_expensive_request") as guard:
            response = await self.client.post(
                "/api/pdf/document/inspect",
                files={"file": ("sample.pdf", sample_pdf(), "application/pdf")},
            )
        self.assertEqual(response.status_code, 200, response.text[:300])
        guard.assert_called_once()

    async def test_inspect_endpoint_rejects_non_pdf_upload(self):
        response = await self.client.post(
            "/api/pdf/document/inspect",
            files={"file": ("not.pdf", b"not a PDF", "application/pdf")},
        )
        self.assertEqual(response.status_code, 400)

    async def test_reconcile_reports_only_verified_single_span_native_candidates(self):
        pdf_bytes = sample_pdf()
        inspected = await self.client.post(
            "/api/pdf/document/inspect",
            files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
        )
        self.assertEqual(inspected.status_code, 200, inspected.text[:300])
        server = inspected.json()
        browser_snapshot = {
            "schema_version": "1.0",
            "document_id": server["document_id"],
            "revision": 0,
            "source_sha256": hashlib.sha256(pdf_bytes).hexdigest(),
            "pages": server["pages"],
            "objects": [],
        }
        response = await self.client.post(
            "/api/pdf/document/reconcile",
            files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
            data={"browser_snapshot": json.dumps(browser_snapshot, ensure_ascii=False)},
        )
        self.assertEqual(response.status_code, 200, response.text[:500])
        paragraphs = response.json()["paragraphs"]
        self.assertEqual(len(paragraphs), 1)
        paragraph = paragraphs[0]
        self.assertFalse(paragraph["editable"])
        self.assertEqual(paragraph["route"], "native_text_candidate")
        self.assertTrue(paragraph["native_editability"]["candidate"])
        self.assertEqual(
            paragraph["native_editability"]["preview_operation"]["action"],
            "replace",
        )


if __name__ == "__main__":
    unittest.main()
