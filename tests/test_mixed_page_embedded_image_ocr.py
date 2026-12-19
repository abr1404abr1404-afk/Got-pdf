"""Regression tests for opt-in OCR of embedded images on mixed-content PDF pages."""
import io
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pymupdf
from PIL import Image

import main


def _image_bytes():
    image = Image.new("RGB", (1100, 300), "white")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _mixed_pdf(rotated=False, overlap_text=False):
    document = pymupdf.open()
    page = document.new_page(width=300, height=200)
    page.insert_text((40, 80), "A searchable page with enough native text to qualify.", fontsize=12)
    page.insert_text((40, 150), "Public sample text", fontsize=11)
    image_box = pymupdf.Rect(30, 35, 250, 95) if overlap_text else pymupdf.Rect(230, 30, 280, 80)
    page.insert_image(image_box, stream=_image_bytes())
    if rotated:
        page.set_rotation(90)
    payload = document.tobytes()
    document.close()
    return payload


class MixedPageEmbeddedImageOcrTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.guard = patch.object(main, "_guard_expensive_request", lambda *args, **kwargs: None)
        self.guard.start()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://testserver",
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        self.guard.stop()

    async def _post_pdf(self, payload, enabled=True):
        data = {"language": "eng", "dpi": "180"}
        if enabled:
            data["include_image_region_ocr"] = "true"
        return await self.client.post(
            "/api/ocr/pdf",
            files={"file": ("mixed.pdf", payload, "application/pdf")},
            data=data,
        )

    async def test_opt_in_ocr_extracts_text_from_embedded_image(self):
        fake_result = {
            "engine": "tesseract",
            "image_width": 1100,
            "image_height": 300,
            "lines": [{
                "text": "IMAGE LABEL",
                "bbox": [100, 80, 800, 180],
                "confidence": 96,
                "engine": "tesseract",
            }],
        }
        with patch.object(main, "_run_ocr", new=AsyncMock(return_value=fake_result)) as ocr:
            response = await self._post_pdf(_mixed_pdf())
        self.assertEqual(response.status_code, 200, response.text[:500])
        page = response.json()["pages"][0]
        self.assertEqual(page["image_region_ocr"]["regions_processed"], 1)
        self.assertEqual(page["image_region_ocr"]["lines_added"], 1)
        image_lines = [line for line in page["ocr"]["lines"] if line.get("source") == "embedded-image-region"]
        self.assertEqual([line["text"] for line in image_lines], ["IMAGE LABEL"])
        self.assertGreaterEqual(ocr.await_count, 1)

    async def test_embedded_image_ocr_is_opt_in(self):
        with patch.object(main, "_run_ocr", new=AsyncMock(return_value={"lines": []})) as ocr:
            response = await self._post_pdf(_mixed_pdf(), enabled=False)
        self.assertEqual(response.status_code, 200, response.text[:500])
        self.assertNotIn("image_region_ocr", response.json()["pages"][0])
        ocr.assert_not_awaited()

    async def test_rotated_page_maps_embedded_image_coordinates(self):
        fake_result = {
            "engine": "tesseract",
            "image_width": 1100,
            "image_height": 300,
            "lines": [{
                "text": "ROTATED LABEL",
                "bbox": [100, 80, 800, 180],
                "confidence": 96,
                "engine": "tesseract",
            }],
        }
        with patch.object(main, "_run_ocr", new=AsyncMock(return_value=fake_result)):
            response = await self._post_pdf(_mixed_pdf(rotated=True))
        self.assertEqual(response.status_code, 200, response.text[:500])
        page = response.json()["pages"][0]
        line = next(line for line in page["ocr"]["lines"] if line.get("source") == "embedded-image-region")
        self.assertGreater(line["bbox"][0], 0)
        self.assertGreater(line["bbox"][1], 0)
        self.assertLessEqual(line["bbox"][2], page["ocr"]["image_width"])
        self.assertLessEqual(line["bbox"][3], page["ocr"]["image_height"])

    async def test_duplicate_image_text_is_not_added_twice(self):
        fake_result = {
            "engine": "tesseract",
            "image_width": 1100,
            "image_height": 300,
            "lines": [{
                "text": "A searchable page with enough native text to qualify.",
                "bbox": [0, 0, 1100, 300],
                "confidence": 95,
                "engine": "tesseract",
            }],
        }
        with patch.object(main, "_run_ocr", new=AsyncMock(return_value=fake_result)):
            response = await self._post_pdf(_mixed_pdf(overlap_text=True))
        self.assertEqual(response.status_code, 200, response.text[:500])
        page = response.json()["pages"][0]
        self.assertGreaterEqual(page["image_region_ocr"]["lines_deduplicated"], 1)
        self.assertFalse(any(
            line.get("source") == "embedded-image-region"
            and line.get("text") == "A searchable page with enough native text to qualify."
            for line in page["ocr"]["lines"]
        ))

    async def test_oversized_image_dimensions_are_rejected_before_decode(self):
        source_image = MagicMock()
        source_image.__enter__.return_value = source_image
        source_image.__exit__.return_value = False
        source_image.width = 10000
        source_image.height = 10000
        page = MagicMock()
        page.rect = pymupdf.Rect(0, 0, 200, 200)
        page.get_text.return_value = {"blocks": [{
            "type": 1, "bbox": [10, 10, 100, 100], "width": 1, "height": 1,
            "image": b"small-compressed-payload", "ext": "png",
        }]}
        with patch("PIL.Image.open", return_value=source_image):
            result = main.extract_pdf_image_regions(page)
        self.assertEqual(result["exported_count"], 0)
        self.assertEqual(result["skipped_count"], 1)
        source_image.load.assert_not_called()

    async def test_oversized_soft_mask_is_rejected_before_decode(self):
        page = MagicMock()
        page.rect = pymupdf.Rect(0, 0, 200, 200)
        page.get_text.return_value = {"blocks": [{
            "type": 1, "bbox": [10, 10, 100, 100], "width": 10, "height": 10,
            "image": b"small-image", "mask": b"x" * (8 * 1024 * 1024 + 1), "ext": "png",
        }]}
        with patch("PIL.Image.open") as image_open:
            result = main.extract_pdf_image_regions(page)
        self.assertEqual(result["exported_count"], 0)
        self.assertEqual(result["skipped_count"], 1)
        image_open.assert_not_called()


if __name__ == "__main__":
    unittest.main()
