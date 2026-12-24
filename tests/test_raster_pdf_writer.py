"""Tests for the fail-closed single-image raster PDF writer."""
import unittest
from io import BytesIO

from PIL import Image

import numpy as np
import pymupdf

from image_cleanup import _image_sha256
from raster_pdf_writer import write_staged_raster_replacement
from pdf_workflow_session import PDFWorkflowSession
from pdf_workflow_transaction import execute_pdf_workflow_operation


def _fixture():
    source = np.full((48, 64, 3), 245, dtype=np.uint8)
    source[15:30, 20:40] = (20, 20, 20)
    candidate = source.copy()
    candidate[15:30, 20:40] = (220, 220, 220)
    doc = pymupdf.open()
    page = doc.new_page(width=64, height=48)
    encoded = BytesIO()
    Image.fromarray(source[:, :, ::-1], mode="RGB").save(encoded, format="PNG")
    page.insert_image(page.rect, stream=encoded.getvalue())
    pdf = doc.tobytes()
    doc.close()
    stage = {
        "schema_version": 1,
        "source_sha256": _image_sha256(source),
        "candidate_sha256": _image_sha256(candidate),
        "candidate_image": candidate,
        "bbox": [20, 15, 40, 30],
        "persisted": False,
        "operation": "raster_text_replacement_preview",
    }
    return pdf, source, stage, candidate


class RasterPDFWriterTests(unittest.TestCase):
    def test_writer_creates_new_pdf_and_reopens_exact_candidate(self):
        pdf, source, stage, candidate = _fixture()
        result = write_staged_raster_replacement(
            pdf, page_index=0, source_image_bgr=source, stage=stage
        )
        self.assertNotEqual(result["pdf_bytes"], pdf)
        self.assertTrue(result["persisted"])
        self.assertEqual(result["edit_class"], "image_replacement_not_native_text_edit")
        reopened = pymupdf.open(stream=result["pdf_bytes"], filetype="pdf")
        try:
            pix = reopened[0].get_pixmap(colorspace=pymupdf.csRGB, alpha=False)
            self.assertEqual(pix.width, candidate.shape[1])
            self.assertEqual(pix.height, candidate.shape[0])
        finally:
            reopened.close()

    def test_writer_rejects_stale_source_image(self):
        pdf, source, stage, _ = _fixture()
        changed = source.copy()
        changed[0, 0] = (0, 0, 0)
        with self.assertRaisesRegex(ValueError, "source image changed"):
            write_staged_raster_replacement(
                pdf, page_index=0, source_image_bgr=changed, stage=stage
            )

    def test_writer_rejects_modified_candidate(self):
        pdf, source, stage, _ = _fixture()
        stage["candidate_image"] = stage["candidate_image"].copy()
        stage["candidate_image"][0, 0] = (0, 0, 0)
        with self.assertRaisesRegex(ValueError, "candidate was modified"):
            write_staged_raster_replacement(
                pdf, page_index=0, source_image_bgr=source, stage=stage
            )

    def test_writer_rejects_multi_image_page(self):
        pdf, source, stage, _ = _fixture()
        doc = pymupdf.open(stream=pdf, filetype="pdf")
        encoded = BytesIO()
        Image.new("RGB", (2, 2), (255, 0, 0)).save(encoded, format="PNG")
        doc[0].insert_image(pymupdf.Rect(2, 2, 8, 8), stream=encoded.getvalue())
        multi_image_pdf = doc.tobytes()
        doc.close()
        with self.assertRaisesRegex(ValueError, "exactly one unique embedded image"):
            write_staged_raster_replacement(
                multi_image_pdf, page_index=0, source_image_bgr=source, stage=stage
            )


    def test_raster_writer_commits_through_validated_workflow_coordinator(self):
        pdf, source, stage, candidate = _fixture()
        session = PDFWorkflowSession.open(pdf)
        result = execute_pdf_workflow_operation(
            session,
            expected_revision=0,
            operation="raster_page_image_replacement",
            writer=lambda source_pdf: write_staged_raster_replacement(
                source_pdf,
                page_index=0,
                source_image_bgr=source,
                stage=stage,
            ),
            allow_pages={"images": [1]},
        )
        self.assertTrue(result["committed"])
        self.assertEqual(result["state"]["revision"], 1)
        self.assertEqual(result["writer_report"]["edit_class"], "image_replacement_not_native_text_edit")
        self.assertEqual(result["immutable_source_sha256"], session.source_sha256)
        reopened = pymupdf.open(stream=session.read(), filetype="pdf")
        try:
            _, _, reopened_image = __import__("raster_pdf_writer")._single_page_image(reopened, 0)
            self.assertTrue(np.array_equal(reopened_image, candidate))
        finally:
            reopened.close()


if __name__ == "__main__":
    unittest.main()
