"""API tests for one-file PDF workflow sessions."""
import unittest

import httpx
import pymupdf

import main


def make_pdf():
    document = pymupdf.open()
    page = document.new_page(width=300, height=400)
    page.insert_text((30, 60), "Shared workflow source")
    payload = document.tobytes()
    document.close()
    return payload


class PdfWorkflowApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://testserver",
        )

    async def asyncTearDown(self):
        await self.client.aclose()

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
