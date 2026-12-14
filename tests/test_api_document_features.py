"""End-to-end ASGI tests for deterministic document API features.

These tests generate small in-memory documents, call the real FastAPI routes,
and validate returned files. They do not call paid providers or production
services and never persist uploaded data.
"""
import io
import json
import re
import unittest
from unittest.mock import AsyncMock, patch
from docx import Document

import httpx
import pymupdf
from PIL import Image

import main


def make_ocr_image(text="INVOICE 12345"):
    image = Image.new("RGB", (1100, 300), "white")
    from PIL import ImageDraw, ImageFont
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 78)
    except OSError:
        font = ImageFont.load_default()
    draw.text((55, 85), text, fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()



def make_arabic_dark_poster(text="المجلس"):
    image = Image.new("RGB", (1500, 420), (5, 7, 14))
    from PIL import ImageDraw, ImageFont
    draw = ImageDraw.Draw(image)
    font = None
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf",
    ):
        try:
            font = ImageFont.truetype(path, 112)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()
    try:
        draw.text((1450, 80), text, fill=(245, 185, 45), font=font,
                  anchor="ra", direction="rtl", language="ar")
    except (KeyError, ValueError):
        draw.text((40, 80), text, fill=(245, 185, 45), font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def make_pdf(text="Alfalqi PDF API test"):
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=200)
    page.insert_text((40, 80), text, fontsize=16)
    page.insert_text((40, 150), "Public sample text", fontsize=11)
    image = Image.new("RGB", (24, 18), (210, 45, 35))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    page.insert_image(pymupdf.Rect(190, 35, 250, 80), stream=buffer.getvalue())
    data = doc.tobytes()
    doc.close()
    return data


def assert_pdf(testcase, payload):
    testcase.assertTrue(payload.startswith(b"%PDF-"))
    with pymupdf.open(stream=payload, filetype="pdf") as doc:
        testcase.assertGreaterEqual(doc.page_count, 1)


class ApiDocumentFeatureTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Route behavior tests should not depend on request ordering; limiter
        # semantics are covered independently in test_request_limits.py.
        self._request_guard_patch = patch.object(
            main, "_guard_expensive_request", lambda *args, **kwargs: None
        )
        self._request_guard_patch.start()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url="http://testserver",
        )
        self.pdf = make_pdf()

    async def asyncTearDown(self):
        await self.client.aclose()
        self._request_guard_patch.stop()

    def upload(self, name="sample.pdf", payload=None):
        return {"file": (name, payload or self.pdf, "application/pdf")}

    async def test_image_ocr_route_extracts_printed_english_text(self):
        response = await self.client.post(
            "/api/ocr/image",
            files={"file": ("invoice.png", make_ocr_image(), "image/png")},
            data={"language": "eng"},
        )
        self.assertEqual(response.status_code, 200, response.text[:500])
        payload = response.json()
        self.assertTrue(payload.get("lines"))
        recognized = " ".join(line.get("text", "") for line in payload["lines"]).upper()
        self.assertIn("INVOICE", recognized)
        self.assertIn("visual_style", payload["lines"][0])
        self.assertIsInstance(payload["lines"][0]["visual_style"], dict)
        self.assertEqual(payload["lines"][0]["visual_style"]["analysis"], "visual_heuristic")


    async def test_image_ocr_route_recognizes_arabic_on_dark_poster(self):
        response = await self.client.post(
            "/api/ocr/image",
            files={"file": ("arabic-poster.png", make_arabic_dark_poster(), "image/png")},
            data={"language": "ara"},
        )
        self.assertEqual(response.status_code, 200, response.text[:500])
        payload = response.json()
        recognized = " ".join(line.get("text", "") for line in payload.get("lines", []))
        self.assertTrue(any(0x0600 <= ord(char) <= 0x06ff for char in recognized),
                        f"No Arabic characters recognized: {recognized!r}")
        compact = re.sub(r"\s+", "", recognized)
        self.assertIn("المجلس", compact, f"Arabic word was not preserved exactly: {recognized!r}")
        self.assertTrue(all(len(line.get("bbox", [])) == 4 for line in payload["lines"]))

    async def test_text_cleanup_preview_returns_image_without_applying_changes(self):
        response = await self.client.post(
            "/api/image/text-cleanup/preview",
            files={"file": ("invoice.png", make_ocr_image(), "image/png")},
            data={"bbox": json.dumps([35, 65, 600, 210]), "method": "telea"},
        )
        self.assertEqual(response.status_code, 200, response.text[:500])
        payload = response.json()
        self.assertTrue(payload["preview_image"].startswith("data:image/png;base64,"))
        self.assertFalse(payload["applied"])
        self.assertEqual(payload["details"]["scope"], "selected_region_only")
        self.assertTrue(payload["details"]["preview_only"])
        self.assertGreater(payload["details"]["mask_pixels"], 0)

    async def test_text_cleanup_preview_rejects_invalid_bbox(self):
        response = await self.client.post(
            "/api/image/text-cleanup/preview",
            files={"file": ("invoice.png", make_ocr_image(), "image/png")},
            data={"bbox": json.dumps([2000, 2000, 2200, 2200])},
        )
        self.assertEqual(response.status_code, 400)

    async def test_pdf_ocr_route_processes_a_scanned_page(self):
        scanned = pymupdf.open()
        page = scanned.new_page(width=550, height=150)
        page.insert_image(page.rect, stream=make_ocr_image())
        scanned_bytes = scanned.tobytes()
        scanned.close()
        response = await self.client.post(
            "/api/ocr/pdf",
            files=self.upload(payload=scanned_bytes),
            data={"language": "eng", "dpi": "180"},
        )
        self.assertEqual(response.status_code, 200, response.text[:500])
        payload = response.json()
        self.assertEqual(payload.get("page_count"), 1)
        self.assertTrue(payload.get("pages"))
        self.assertTrue(payload["pages"][0]["ocr"].get("lines"))

    async def test_image_region_extraction_rejects_oversized_dimensions_before_decode(self):
        from unittest.mock import MagicMock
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

    async def test_image_region_extraction_rejects_oversized_soft_mask(self):
        from unittest.mock import MagicMock
        source_image = MagicMock()
        source_image.__enter__.return_value = source_image
        source_image.__exit__.return_value = False
        source_image.width = 10
        source_image.height = 10
        page = MagicMock()
        page.rect = pymupdf.Rect(0, 0, 200, 200)
        page.get_text.return_value = {"blocks": [{
            "type": 1, "bbox": [10, 10, 100, 100], "width": 10, "height": 10,
            "image": b"small-image", "mask": b"x" * (8 * 1024 * 1024 + 1), "ext": "png",
        }]}
        with patch("PIL.Image.open", return_value=source_image) as image_open:
            result = main.extract_pdf_image_regions(page)
        self.assertEqual(result["exported_count"], 0)
        self.assertEqual(result["skipped_count"], 1)
        image_open.assert_not_called()
        source_image.load.assert_not_called()

    async def test_mixed_pdf_opt_in_ocr_extracts_embedded_image_text(self):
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
            response = await self.client.post(
                "/api/ocr/pdf",
                files=self.upload(),
                data={"language": "eng", "dpi": "180", "include_image_region_ocr": "true"},
            )
        self.assertEqual(response.status_code, 200, response.text[:500])
        page = response.json()["pages"][0]
        self.assertEqual(page["image_region_ocr"]["regions_processed"], 1)
        self.assertEqual(page["image_region_ocr"]["lines_added"], 1)
        image_lines = [line for line in page["ocr"]["lines"] if line.get("source") == "embedded-image-region"]
        self.assertEqual(len(image_lines), 1)
        self.assertEqual(image_lines[0]["text"], "IMAGE LABEL")
        self.assertTrue(ocr.await_count >= 1)

    async def test_mixed_pdf_region_ocr_maps_rotated_image_geometry(self):
        document = pymupdf.open()
        page = document.new_page(width=300, height=200)
        page.insert_text((40, 80), "A searchable page with enough native text to qualify.", fontsize=12)
        page.insert_image(pymupdf.Rect(230, 30, 280, 80), stream=make_ocr_image())
        page.set_rotation(90)
        payload = document.tobytes()
        document.close()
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
            response = await self.client.post(
                "/api/ocr/pdf",
                files=self.upload(payload=payload),
                data={"language": "eng", "dpi": "180", "include_image_region_ocr": "true"},
            )
        self.assertEqual(response.status_code, 200, response.text[:500])
        page_result = response.json()["pages"][0]
        self.assertEqual(page_result["image_region_ocr"]["regions_processed"], 1)
        line = next(
            line for line in page_result["ocr"]["lines"]
            if line.get("source") == "embedded-image-region"
        )
        self.assertGreater(line["bbox"][0], 0)
        self.assertGreater(line["bbox"][1], 0)
        self.assertLessEqual(line["bbox"][2], page_result["ocr"]["image_width"])
        self.assertLessEqual(line["bbox"][3], page_result["ocr"]["image_height"])

    async def test_mixed_pdf_region_ocr_deduplicates_native_text(self):
        document = pymupdf.open()
        page = document.new_page(width=300, height=200)
        page.insert_text((40, 80), "Alfalqi PDF API test", fontsize=16)
        page.insert_text((40, 150), "Public sample text", fontsize=11)
        page.insert_image(pymupdf.Rect(30, 35, 250, 95), stream=make_ocr_image())
        payload = document.tobytes()
        document.close()
        fake_result = {
            "engine": "tesseract",
            "image_width": 1100,
            "image_height": 300,
            "lines": [{
                "text": "Alfalqi PDF API test",
                "bbox": [0, 0, 1100, 300],
                "confidence": 95,
                "engine": "tesseract",
            }],
        }
        with patch.object(main, "_run_ocr", new=AsyncMock(return_value=fake_result)):
            response = await self.client.post(
                "/api/ocr/pdf",
                files=self.upload(payload=payload),
                data={"language": "eng", "dpi": "180", "include_image_region_ocr": "true"},
            )
        self.assertEqual(response.status_code, 200, response.text[:500])
        page_result = response.json()["pages"][0]
        self.assertGreaterEqual(page_result["image_region_ocr"]["lines_deduplicated"], 1)
        self.assertFalse(any(
            line.get("source") == "embedded-image-region"
            and line.get("text") == "Alfalqi PDF API test"
            for line in page_result["ocr"]["lines"]
        ))

    async def test_searchable_pdf_route_returns_searchable_pdf(self):
        ocr_data = {
            "pages": [{
                "page": 1,
                "lines": [{
                    "text": "API searchable layer",
                    "bbox": [50, 95, 240, 115],
                }],
            }]
        }
        response = await self.client.post(
            "/api/pdf/searchable",
            files=self.upload(),
            data={"ocr_data": json.dumps(ocr_data)},
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        self.assertEqual(response.headers.get("x-ocr-text-layer"), "invisible")
        assert_pdf(self, response.content)
        with pymupdf.open(stream=response.content, filetype="pdf") as doc:
            self.assertIn("API searchable layer", doc[0].get_text())

    async def test_pdf_object_inspection_route_returns_structured_report(self):
        response = await self.client.post("/api/pdf/objects/inspect", files=self.upload())
        self.assertEqual(response.status_code, 200, response.text[:300])
        self.assertIn(response.headers.get("content-type", "").split(";")[0],
                      {"application/json"})
        self.assertIsInstance(response.json(), dict)

    async def test_pdf_image_listing_route_finds_embedded_image(self):
        response = await self.client.post("/api/pdf/images/list", files=self.upload())
        self.assertEqual(response.status_code, 200, response.text[:300])
        payload = response.json()
        self.assertGreaterEqual(payload.get("count", 0), 1)
        self.assertGreaterEqual(len(payload.get("images", [])), 1)

    async def test_redaction_route_removes_text_from_returned_pdf(self):
        response = await self.client.post(
            "/api/pdf/redact",
            files=self.upload(payload=make_pdf("PRIVATE-CODE-7341")),
            data={"regions": json.dumps({
                "regions": [{"page": 1, "rect": [0.08, 0.25, 0.72, 0.48]}]
            })},
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        self.assertEqual(response.headers.get("x-pdf-redaction"), "permanent")
        assert_pdf(self, response.content)
        with pymupdf.open(stream=response.content, filetype="pdf") as doc:
            self.assertNotIn("PRIVATE-CODE-7341", doc[0].get_text())
            self.assertIn("Public sample text", doc[0].get_text())

    async def test_compression_route_preserves_selectable_text(self):
        response = await self.client.post(
            "/api/compress/pdf", files=self.upload(), data={"level": "lossless"}
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        assert_pdf(self, response.content)
        with pymupdf.open(stream=response.content, filetype="pdf") as doc:
            text = doc[0].get_text()
            self.assertIn("Alfalqi PDF API test", text)
            self.assertIn("Public sample text", text)

    async def test_pdf_comparison_route_reports_changed_content(self):
        revised = make_pdf("Alfalqi PDF API revised")
        response = await self.client.post(
            "/api/pdf/compare",
            files={
                "original": ("original.pdf", self.pdf, "application/pdf"),
                "revised": ("revised.pdf", revised, "application/pdf"),
            },
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        payload = response.json()
        self.assertIn("changed_pages", payload)
        self.assertGreaterEqual(payload["changed_pages"], 1)

    async def test_docx_export_route_returns_valid_office_package(self):
        response = await self.client.post(
            "/api/export/docx",
            json={"pages": [{"page": 1, "text": "Arabic document export test"}]},
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        self.assertTrue(response.content.startswith(b"PK"))
        self.assertIn("word/document.xml", __import__("zipfile").ZipFile(
            io.BytesIO(response.content)
        ).namelist())

    async def test_xlsx_export_route_returns_valid_office_package(self):
        response = await self.client.post(
            "/api/export/xlsx",
            json={"pages": [{"page": 1, "text": "Spreadsheet export test"}]},
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        self.assertTrue(response.content.startswith(b"PK"))
        self.assertIn("xl/workbook.xml", __import__("zipfile").ZipFile(
            io.BytesIO(response.content)
        ).namelist())


    async def test_scanned_pdf_to_docx_reports_ocr_text_retention_basis(self):
        scanned = pymupdf.open()
        page = scanned.new_page(width=595, height=842)
        image = Image.new("RGB", (300, 420), "white")
        image_buffer = io.BytesIO()
        image.save(image_buffer, format="PNG")
        page.insert_image(page.rect, stream=image_buffer.getvalue())
        source = scanned.tobytes()
        scanned.close()

        fake_ocr = {
            "engine": "tesseract",
            "image_width": 1488,
            "image_height": 2105,
            "lines": [{
                "text": "المجلس نص قابل للتحرير",
                "confidence": 95.0,
                "bbox": [120, 180, 720, 230],
                "engine": "tesseract",
                "region": "body",
                "column": 1,
                "reading_order": 1,
            }],
            "layout": {"direction": "rtl"},
        }
        with patch.object(main, "_hybrid", return_value=fake_ocr), patch.object(
            main, "_detect_tables", return_value=[]
        ):
            response = await self.client.post(
                "/api/convert/pdf-to-docx",
                files=self.upload(payload=source),
            )

        self.assertEqual(response.status_code, 200, response.text[:500])
        self.assertEqual(response.headers.get("x-conversion-analysis"), "ocr_reconstructed")
        self.assertEqual(response.headers.get("x-conversion-text-basis"), "ocr-reconstruction")
        self.assertEqual(response.headers.get("x-conversion-text-coverage"), "100.0")
        self.assertTrue(response.content.startswith(b"PK"))

    async def test_pdf_to_docx_route_returns_docx_and_quality_headers(self):
        response = await self.client.post(
            "/api/convert/pdf-to-docx", files=self.upload()
        )
        self.assertEqual(response.status_code, 200, response.text[:300])
        self.assertTrue(response.content.startswith(b"PK"))
        self.assertEqual(response.headers.get("x-conversion-engine"), "pdf2docx")
        self.assertIn("x-conversion-analysis", response.headers)

    async def test_pdf_to_docx_prefers_configured_paddle_vl_engine(self):
        word = Document()
        word.add_paragraph("Alfalqi PDF API test")
        word.add_paragraph("Public sample text")
        buffer = io.BytesIO()
        word.save(buffer)
        parsed = {
            "engine": "PaddleOCR-VL-1.6",
            "page_count": 1,
            "markdown": "Alfalqi PDF API test\n\nPublic sample text",
            "docx_engine": "PaddleOCR-VL native DOCX",
        }
        with patch.object(main, "PADDLEOCR_VL_URL", "https://vl.example"), patch.object(
            main, "parse_with_paddle_vl",
            new=AsyncMock(return_value=(parsed, buffer.getvalue())),
        ) as parser:
            response = await self.client.post(
                "/api/convert/pdf-to-docx", files=self.upload()
            )

        self.assertEqual(response.status_code, 200, response.text[:500])
        self.assertEqual(response.headers.get("x-conversion-engine"), "paddleocr-vl-1.6")
        self.assertEqual(response.headers.get("x-conversion-document-engine"), "PaddleOCR-VL native DOCX")
        self.assertEqual(response.headers.get("x-conversion-advanced-fallback"), "false")
        self.assertTrue(response.content.startswith(b"PK"))
        parser.assert_awaited_once()

    async def test_pdf_to_docx_falls_back_when_paddle_vl_is_unavailable(self):
        with patch.object(main, "PADDLEOCR_VL_URL", "https://vl.example"), patch.object(
            main, "parse_with_paddle_vl",
            new=AsyncMock(side_effect=httpx.ConnectError("worker unavailable")),
        ) as parser:
            response = await self.client.post(
                "/api/convert/pdf-to-docx", files=self.upload()
            )

        self.assertEqual(response.status_code, 200, response.text[:500])
        self.assertEqual(response.headers.get("x-conversion-advanced-fallback"), "true")
        self.assertEqual(response.headers.get("x-conversion-engine"), "pdf2docx")
        self.assertTrue(response.content.startswith(b"PK"))
        parser.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
