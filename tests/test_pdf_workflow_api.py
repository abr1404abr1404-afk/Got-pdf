"""API tests for one-file PDF workflow sessions."""
import base64
import io
import json
import unittest
from unittest.mock import patch

import httpx
import pymupdf
from PIL import Image

import main
from pdf_workflow_session import PDFWorkflowSessionStore


def make_pdf():
    document = pymupdf.open()
    page = document.new_page(width=300, height=400)
    page.insert_text((30, 60), "Shared workflow source")
    payload = document.tobytes()
    document.close()
    return payload


class PdfWorkflowApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        main._pdf_workflow_sessions = PDFWorkflowSessionStore()
        # Rate limiting has dedicated unit coverage in test_request_limits.py.
        # Isolate workflow API behavior tests from shared per-IP request budgets.
        self._rate_guard = patch.object(main, "_guard_expensive_request", lambda *args, **kwargs: None)
        self._rate_guard.start()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://testserver",
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        self._rate_guard.stop()

    async def open_session(self):
        response = await self.client.post(
            "/api/pdf/workflow/session/open",
            files={"file": ("source.pdf", make_pdf(), "application/pdf")},
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        return response.json()

    async def test_open_apply_and_read_share_one_source_fingerprint(self):
        opened = await self.open_session()
        self.assertEqual(opened["revision"], 0)
        self.assertEqual(opened["source_sha256"], opened["current_sha256"])
        session_id = opened["session_id"]

        form = {"expected_revision": "0", "operations": "[]"}
        response = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/apply",
            data=form,
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        self.assertEqual(response.headers["x-workflow-session-id"], session_id)
        self.assertEqual(response.headers["x-workflow-revision"], "0")
        with pymupdf.open(stream=response.content, filetype="pdf") as result:
            self.assertIn("Shared workflow source", result[0].get_text())

        state = await self.client.get(f"/api/pdf/workflow/session/{session_id}")
        self.assertEqual(state.status_code, 200)
        self.assertEqual(state.json()["source_sha256"], opened["source_sha256"])
        self.assertEqual(state.json()["current_sha256"], opened["current_sha256"])

    async def test_apply_rejects_unexpected_page_geometry_change_without_committing(self):
        opened = await self.open_session()
        session_id = opened["session_id"]
        changed = pymupdf.open()
        changed.new_page(width=500, height=700)
        changed_bytes = changed.tobytes()
        changed.close()

        async def fake_edit_assist(*args, **kwargs):
            return main.Response(content=changed_bytes, media_type="application/pdf")

        with patch.object(main, "pdf_edit_assist", fake_edit_assist):
            rejected = await self.client.post(
                f"/api/pdf/workflow/session/{session_id}/apply",
                data={"expected_revision": "0", "operations": "[]"},
            )
        self.assertEqual(rejected.status_code, 422, rejected.text[:500])
        detail = rejected.json()["detail"]
        self.assertIn("integrity", detail)
        self.assertFalse(detail["integrity"]["valid"])
        state = await self.client.get(f"/api/pdf/workflow/session/{session_id}")
        self.assertEqual(state.json()["revision"], 0)
        self.assertEqual(state.json()["history_revisions"], 1)

    async def test_native_vector_edit_and_undo_share_the_same_pdf_session(self):
        document = pymupdf.open()
        page = document.new_page(width=400, height=500)
        page.insert_text((30, 60), "Keep native source text")
        page.draw_rect(pymupdf.Rect(180, 180, 240, 230), color=(0, 0, 0), width=2)
        source = document.tobytes()
        document.close()

        opened = await self.client.post(
            "/api/pdf/workflow/session/open",
            files={"file": ("source.pdf", source, "application/pdf")},
        )
        self.assertEqual(opened.status_code, 200, opened.text[:300])
        session = opened.json()

        inventory = await self.client.post(
            "/api/pdf/objects/inspect",
            files={"file": ("source.pdf", source, "application/pdf")},
        )
        self.assertEqual(inventory.status_code, 200, inventory.text[:300])
        vector = next(item for item in inventory.json()["objects"] if item["type"] == "vector")

        edited = await self.client.post(
            f"/api/pdf/workflow/session/{session['session_id']}/apply",
            data={
                "expected_revision": "0",
                "operations": json.dumps([{
                    "page": vector["page"],
                    "object_id": vector["id"],
                    "rect": vector["rect"],
                    "action": "delete",
                }]),
            },
        )
        self.assertEqual(edited.status_code, 200, edited.text[:300])
        self.assertEqual(edited.headers["x-workflow-revision"], "1")
        with pymupdf.open(stream=edited.content, filetype="pdf") as output:
            self.assertIn("Keep native source text", output[0].get_text())
            self.assertEqual(len(output[0].get_drawings()), 0)

        undone = await self.client.post(
            f"/api/pdf/workflow/session/{session['session_id']}/undo",
            data={"expected_revision": "1"},
        )
        self.assertEqual(undone.status_code, 200, undone.text[:300])
        self.assertEqual(undone.headers["x-workflow-revision"], "2")
        with pymupdf.open(stream=undone.content, filetype="pdf") as restored:
            self.assertIn("Keep native source text", restored[0].get_text())
            self.assertEqual(len(restored[0].get_drawings()), 1)

    async def test_image_edit_runs_ocr_fallback_and_shares_undo_history(self):
        stamp_buffer = io.BytesIO()
        Image.new("RGB", (32, 32), (180, 40, 40)).save(stamp_buffer, format="PNG")

        scan_source = pymupdf.open()
        scan_page = scan_source.new_page(width=400, height=500)
        scan_page.insert_text((35, 180), "SCANNED SOURCE 12345", fontsize=28)
        scan_png = scan_page.get_pixmap(matrix=pymupdf.Matrix(3, 3), alpha=False).tobytes("png")
        scan_source.close()

        document = pymupdf.open()
        native_page = document.new_page(width=400, height=500)
        native_page.insert_text((30, 60), "Native text remains searchable")
        stamp_page = document.new_page(width=400, height=500)
        stamp_page.insert_image(
            pymupdf.Rect(340, 430, 372, 462), stream=stamp_buffer.getvalue()
        )
        scanned_page = document.new_page(width=400, height=500)
        scanned_page.insert_image(scanned_page.rect, stream=scan_png)
        source = document.tobytes()
        document.close()

        opened = await self.client.post(
            "/api/pdf/workflow/session/open",
            files={"file": ("source.pdf", source, "application/pdf")},
        )
        self.assertEqual(opened.status_code, 200, opened.text[:300])
        session_id = opened.json()["session_id"]

        inventory = await self.client.post(
            "/api/pdf/images/list",
            files={"file": ("source.pdf", source, "application/pdf")},
        )
        self.assertEqual(inventory.status_code, 200, inventory.text[:300])
        images = inventory.json()["images"]
        stamp = min(
            images,
            key=lambda item: (item["rect"][2] - item["rect"][0])
            * (item["rect"][3] - item["rect"][1]),
        )
        self.assertEqual(stamp["page"], 2)

        edited = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/images",
            data={
                "expected_revision": "0",
                "operations": json.dumps([{
                    "page": stamp["page"],
                    "xref": stamp["xref"],
                    "occurrence": stamp["occurrence"],
                    "rect": stamp["rect"],
                    "action": "delete",
                }]),
            },
        )
        self.assertEqual(edited.status_code, 200, edited.text[:300])
        self.assertEqual(edited.headers["x-workflow-revision"], "1")
        self.assertEqual(edited.headers["x-edit-assist-ocr-pages"], "2")
        assist_report = json.loads(
            base64.urlsafe_b64decode(edited.headers["x-edit-assist-report"])
        )
        self.assertIn(3, [item["page"] for item in assist_report["ocr_pages"]])
        self.assertTrue(all(item["requires_review"] for item in assist_report["ocr_pages"]))
        with pymupdf.open(stream=edited.content, filetype="pdf") as output:
            self.assertIn("Native text remains searchable", output[0].get_text())
            self.assertEqual(output[1].get_text().strip(), "")
            self.assertEqual(len(output[1].get_images(full=True)), 0)
            self.assertEqual(len(output[2].get_images(full=True)), 1)

        undone = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/undo",
            data={"expected_revision": "1"},
        )
        self.assertEqual(undone.status_code, 200, undone.text[:300])
        with pymupdf.open(stream=undone.content, filetype="pdf") as restored:
            self.assertEqual(len(restored[1].get_images(full=True)), 1)
            self.assertEqual(len(restored[2].get_images(full=True)), 1)


    async def test_client_commit_returns_503_when_store_memory_budget_would_be_exceeded(self):
        source_doc = pymupdf.open()
        source_page = source_doc.new_page(width=320, height=420)
        source_page.insert_text((25, 55), "Before memory budget")
        source = source_doc.tobytes()
        source_doc.close()

        edited_doc = pymupdf.open()
        edited_page = edited_doc.new_page(width=320, height=420)
        edited_page.insert_text((25, 55), "After memory budget " + ("expanded " * 30))
        edited = edited_doc.tobytes()
        edited_doc.close()
        self.assertGreater(len(edited), len(source))

        opened = await self.client.post(
            "/api/pdf/workflow/session/open",
            files={"file": ("source.pdf", source, "application/pdf")},
        )
        self.assertEqual(opened.status_code, 200, opened.text[:300])
        session_id = opened.json()["session_id"]

        with patch("pdf_workflow_session.MAX_SESSION_STORE_BYTES", len(source)):
            rejected = await self.client.post(
                f"/api/pdf/workflow/session/{session_id}/commit-client",
                data={"expected_revision": "0"},
                files={"file": ("edited.pdf", edited, "application/pdf")},
            )
        self.assertEqual(rejected.status_code, 503, rejected.text[:300])
        state = await self.client.get(f"/api/pdf/workflow/session/{session_id}")
        self.assertEqual(state.status_code, 200)
        self.assertEqual(state.json()["revision"], 0)
        self.assertEqual(state.json()["history_revisions"], 1)

    async def test_client_commit_rejects_unexpected_link_loss_before_revision(self):
        source_doc = pymupdf.open()
        page = source_doc.new_page(width=320, height=420)
        page.insert_text((25, 55), "Keep linked source")
        page.insert_link({
            "kind": pymupdf.LINK_URI,
            "from": pymupdf.Rect(20, 70, 180, 95),
            "uri": "https://example.com/reference",
        })
        source = source_doc.tobytes()
        source_doc.close()

        edited_doc = pymupdf.open()
        edited_page = edited_doc.new_page(width=320, height=420)
        edited_page.insert_text((25, 55), "Keep linked source")
        edited = edited_doc.tobytes()
        edited_doc.close()

        opened = await self.client.post(
            "/api/pdf/workflow/session/open",
            files={"file": ("linked.pdf", source, "application/pdf")},
        )
        self.assertEqual(opened.status_code, 200, opened.text[:300])
        session_id = opened.json()["session_id"]

        rejected = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/commit-client",
            data={"expected_revision": "0", "operation": "pdfium_editcore_native_export"},
            files={"file": ("link-lost.pdf", edited, "application/pdf")},
        )
        self.assertEqual(rejected.status_code, 422, rejected.text[:500])
        detail = rejected.json()["detail"]
        self.assertIn("integrity", detail)
        self.assertFalse(detail["integrity"]["valid"])
        self.assertIn("links", [item["category"] for item in detail["integrity"]["violations"]])
        state = await self.client.get(f"/api/pdf/workflow/session/{session_id}")
        self.assertEqual(state.json()["revision"], 0)
        self.assertEqual(state.json()["history_revisions"], 1)

    async def test_pdfium_export_can_commit_to_same_session_without_changing_page_geometry(self):
        source_doc = pymupdf.open()
        source_page = source_doc.new_page(width=320, height=420)
        source_page.insert_text((25, 55), "Before EditCore")
        source = source_doc.tobytes()
        source_doc.close()

        edited_doc = pymupdf.open()
        edited_page = edited_doc.new_page(width=320, height=420)
        edited_page.insert_text((25, 55), "After EditCore")
        edited = edited_doc.tobytes()
        edited_doc.close()

        opened = await self.client.post(
            "/api/pdf/workflow/session/open",
            files={"file": ("source.pdf", source, "application/pdf")},
        )
        self.assertEqual(opened.status_code, 200, opened.text[:300])
        session_id = opened.json()["session_id"]

        committed = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/commit-client",
            data={"expected_revision": "0"},
            files={"file": ("edited.pdf", edited, "application/pdf")},
        )
        self.assertEqual(committed.status_code, 200, committed.text[:300])
        self.assertEqual(committed.json()["revision"], 1)
        self.assertEqual(committed.json()["engine"], "bentopdf_editcore_pdfium")

        downloaded = await self.client.get(
            f"/api/pdf/workflow/session/{session_id}/download"
        )
        with pymupdf.open(stream=downloaded.content, filetype="pdf") as result:
            self.assertIn("After EditCore", result[0].get_text())

        invalid = pymupdf.open()
        invalid.new_page(width=320, height=420)
        invalid.new_page(width=320, height=420)
        invalid_bytes = invalid.tobytes()
        invalid.close()
        rejected = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/commit-client",
            data={"expected_revision": "1"},
            files={"file": ("wrong-pages.pdf", invalid_bytes, "application/pdf")},
        )
        self.assertEqual(rejected.status_code, 422)
        state = await self.client.get(f"/api/pdf/workflow/session/{session_id}")
        self.assertEqual(state.json()["revision"], 1)

    async def test_reviewed_ocr_layer_is_a_shared_undoable_revision(self):
        document = pymupdf.open()
        document.new_page(width=595, height=842)
        source = document.tobytes()
        document.close()
        opened = await self.client.post(
            "/api/pdf/workflow/session/open",
            files={"file": ("scan.pdf", source, "application/pdf")},
        )
        self.assertEqual(opened.status_code, 200, opened.text[:300])
        session_id = opened.json()["session_id"]

        response = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/searchable",
            data={
                "expected_revision": "0",
                "ocr_data": json.dumps({"pages": [{
                    "page": 1,
                    "lines": [{"text": "Reviewed OCR result", "bbox": [60, 80, 260, 110]}],
                }]}),
            },
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        self.assertEqual(response.headers["x-workflow-revision"], "1")
        with pymupdf.open(stream=response.content, filetype="pdf") as output:
            self.assertIn("Reviewed OCR result", output[0].get_text())
            span = output[0].get_text("dict")["blocks"][0]["lines"][0]["spans"][0]
            self.assertEqual(span["alpha"], 0)

        undone = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/undo",
            data={"expected_revision": "1"},
        )
        self.assertEqual(undone.status_code, 200, undone.text[:300])
        with pymupdf.open(stream=undone.content, filetype="pdf") as restored:
            self.assertEqual(restored[0].get_text().strip(), "")

    async def test_redaction_and_ocr_recovery_share_one_revision(self):
        document = pymupdf.open()
        page = document.new_page(width=300, height=200)
        page.insert_text((40, 80), "SECRET-CODE-9281", fontsize=18)
        page.insert_text((40, 150), "PUBLIC TEXT", fontsize=12)
        source = document.tobytes()
        document.close()
        opened = await self.client.post(
            "/api/pdf/workflow/session/open",
            files={"file": ("source.pdf", source, "application/pdf")},
        )
        self.assertEqual(opened.status_code, 200, opened.text[:300])
        session_id = opened.json()["session_id"]

        response = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/redact",
            data={
                "expected_revision": "0",
                "regions": json.dumps({"regions": [{
                    "page": 1, "rect": [0.10, 0.25, 0.72, 0.48],
                }]}),
            },
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        self.assertEqual(response.headers["x-workflow-revision"], "1")
        with pymupdf.open(stream=response.content, filetype="pdf") as redacted:
            extracted = redacted[0].get_text()
            self.assertNotIn("SECRET-CODE-9281", extracted)
            self.assertIn("PUBLIC TEXT", extracted)

        undone = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/undo",
            data={"expected_revision": "1"},
        )
        self.assertEqual(undone.status_code, 200, undone.text[:300])
        with pymupdf.open(stream=undone.content, filetype="pdf") as restored:
            self.assertIn("SECRET-CODE-9281", restored[0].get_text())

    async def test_scanned_redaction_reapplies_mask_after_ocr_recovery(self):
        from PIL import ImageDraw

        # Build a scan-like page: all source text exists only in raster pixels.
        image = Image.new("RGB", (300, 200), "white")
        draw = ImageDraw.Draw(image)
        draw.text((40, 60), "SECRET-CODE-9281", fill="black")
        draw.text((40, 150), "PUBLIC TEXT", fill="black")
        image_buffer = io.BytesIO()
        image.save(image_buffer, format="PNG")

        source_doc = pymupdf.open()
        source_page = source_doc.new_page(width=300, height=200)
        source_page.insert_image(source_page.rect, stream=image_buffer.getvalue())
        source = source_doc.tobytes()
        source_doc.close()

        # Simulate a faulty/over-eager OCR recovery that emits the secret as
        # invisible searchable text even though the source pixels were masked.
        async def fake_ocr_recovery(request, *, file, operations, language, dpi):
            redacted_scan = file.file.read()
            with pymupdf.open(stream=redacted_scan, filetype="pdf") as recovered:
                page = recovered[0]
                page.insert_text((40, 80), "SECRET-CODE-9281", fontsize=18, render_mode=3)
                page.insert_text((40, 150), "PUBLIC TEXT", fontsize=12, render_mode=3)
                payload = recovered.tobytes(garbage=4, deflate=True)
            return main.Response(content=payload, media_type="application/pdf")

        opened = await self.client.post(
            "/api/pdf/workflow/session/open",
            files={"file": ("scanned-source.pdf", source, "application/pdf")},
        )
        self.assertEqual(opened.status_code, 200, opened.text[:300])
        session_id = opened.json()["session_id"]

        with patch.object(main, "pdf_edit_assist", fake_ocr_recovery):
            response = await self.client.post(
                f"/api/pdf/workflow/session/{session_id}/redact",
                data={
                    "expected_revision": "0",
                    "regions": json.dumps({"regions": [{
                        "page": 1, "rect": [0.10, 0.25, 0.72, 0.48],
                    }]}),
                },
            )

        self.assertEqual(response.status_code, 200, response.text[:300])
        self.assertEqual(response.headers["x-workflow-revision"], "1")
        with pymupdf.open(stream=response.content, filetype="pdf") as redacted:
            page = redacted[0]
            extracted = page.get_text()
            self.assertNotIn("SECRET-CODE-9281", extracted)
            self.assertIn("PUBLIC TEXT", extracted)
            pix = page.get_pixmap(alpha=False)
            # The selected scan region remains black after OCR recovery and
            # the second redaction pass; nearby unselected scan pixels remain.
            self.assertLess(max(pix.pixel(70, 70)[:3]), 20)
            self.assertGreater(min(pix.pixel(260, 170)[:3]), 220)

        undone = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/undo",
            data={"expected_revision": "1"},
        )
        self.assertEqual(undone.status_code, 200, undone.text[:300])
        with pymupdf.open(stream=undone.content, filetype="pdf") as restored:
            self.assertEqual(len(restored[0].get_images(full=True)), 1)
            self.assertFalse(restored[0].get_text().strip())

    async def test_overlay_and_form_editors_commit_to_the_same_revision_journal(self):
        def make_pdf(text):
            document = pymupdf.open()
            page = document.new_page(width=320, height=420)
            page.insert_text((25, 55), text)
            payload = document.tobytes()
            document.close()
            return payload

        source = make_pdf("Original source")
        overlay = make_pdf("Overlay export committed")
        form_fill = make_pdf("Form values committed")
        opened = await self.client.post(
            "/api/pdf/workflow/session/open",
            files={"file": ("source.pdf", source, "application/pdf")},
        )
        self.assertEqual(opened.status_code, 200, opened.text[:300])
        session_id = opened.json()["session_id"]

        overlay_commit = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/commit-client",
            data={"expected_revision": "0", "operation": "browser_overlay_export"},
            files={"file": ("overlay.pdf", overlay, "application/pdf")},
        )
        self.assertEqual(overlay_commit.status_code, 200, overlay_commit.text[:300])
        self.assertEqual(overlay_commit.json()["revision"], 1)
        self.assertEqual(overlay_commit.json()["operation"], "browser_overlay_export")

        form_commit = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/commit-client",
            data={"expected_revision": "1", "operation": "pdf_form_fill"},
            files={"file": ("form-fill.pdf", form_fill, "application/pdf")},
        )
        self.assertEqual(form_commit.status_code, 200, form_commit.text[:300])
        self.assertEqual(form_commit.json()["revision"], 2)
        self.assertEqual(form_commit.json()["operation"], "pdf_form_fill")
        self.assertEqual(
            [item["operation"] for item in form_commit.json()["journal"]],
            ["browser_overlay_export", "pdf_form_fill"],
        )

        undone = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/undo",
            data={"expected_revision": "2"},
        )
        self.assertEqual(undone.status_code, 200, undone.text[:300])
        with pymupdf.open(stream=undone.content, filetype="pdf") as result:
            self.assertIn("Overlay export committed", result[0].get_text())
            self.assertNotIn("Form values committed", result[0].get_text())

    async def test_client_export_noop_does_not_create_revision_for_native_or_overlay(self):
        source = make_pdf()
        opened = await self.client.post(
            "/api/pdf/workflow/session/open",
            files={"file": ("source.pdf", source, "application/pdf")},
        )
        self.assertEqual(opened.status_code, 200, opened.text[:300])
        session_id = opened.json()["session_id"]

        for operation in ("pdfium_editcore_native_export", "browser_overlay_export"):
            response = await self.client.post(
                f"/api/pdf/workflow/session/{session_id}/commit-client",
                data={"expected_revision": "0", "operation": operation},
                files={"file": ("unchanged.pdf", source, "application/pdf")},
            )
            self.assertEqual(response.status_code, 200, response.text[:300])
            payload = response.json()
            self.assertFalse(payload["committed"])
            self.assertEqual(payload["revision"], 0)
            self.assertEqual(payload["history_revisions"], 1)

        state = await self.client.get(f"/api/pdf/workflow/session/{session_id}")
        self.assertEqual(state.status_code, 200)
        self.assertEqual(state.json()["revision"], 0)
        self.assertEqual(state.json()["history_revisions"], 1)

    async def test_browser_overlay_export_can_delete_pages_and_shared_undo_restores_them(self):
        source_doc = pymupdf.open()
        source_doc.new_page(width=320, height=420).insert_text((25, 55), "Keep first page")
        source_doc.new_page(width=320, height=420).insert_text((25, 55), "Delete second page")
        source = source_doc.tobytes()
        source_doc.close()

        output_doc = pymupdf.open()
        output_doc.new_page(width=320, height=420).insert_text((25, 55), "Keep first page")
        output = output_doc.tobytes()
        output_doc.close()

        opened = await self.client.post(
            "/api/pdf/workflow/session/open",
            files={"file": ("two-pages.pdf", source, "application/pdf")},
        )
        self.assertEqual(opened.status_code, 200, opened.text[:300])
        session_id = opened.json()["session_id"]

        committed = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/commit-client",
            data={
                "expected_revision": "0",
                "operation": "browser_overlay_export",
            },
            files={"file": ("one-page.pdf", output, "application/pdf")},
        )
        self.assertEqual(committed.status_code, 200, committed.text[:300])
        self.assertEqual(committed.json()["revision"], 1)
        downloaded = await self.client.get(
            f"/api/pdf/workflow/session/{session_id}/download"
        )
        self.assertEqual(downloaded.status_code, 200)
        with pymupdf.open(stream=downloaded.content, filetype="pdf") as result:
            self.assertEqual(result.page_count, 1)
            self.assertIn("Keep first page", result[0].get_text())

        undone = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/undo",
            data={"expected_revision": "1"},
        )
        self.assertEqual(undone.status_code, 200, undone.text[:300])
        with pymupdf.open(stream=undone.content, filetype="pdf") as restored:
            self.assertEqual(restored.page_count, 2)
            self.assertIn("Delete second page", restored[1].get_text())

    async def test_stale_revision_and_empty_undo_are_rejected(self):
        opened = await self.open_session()
        session_id = opened["session_id"]

        stale = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/apply",
            data={"expected_revision": "1", "operations": "[]"},
        )
        self.assertEqual(stale.status_code, 409)

        empty_undo = await self.client.post(
            f"/api/pdf/workflow/session/{session_id}/undo",
            data={"expected_revision": "0"},
        )
        self.assertEqual(empty_undo.status_code, 409)

        state = await self.client.get(f"/api/pdf/workflow/session/{session_id}")
        self.assertEqual(state.json()["revision"], 0)


if __name__ == "__main__":
    unittest.main()
