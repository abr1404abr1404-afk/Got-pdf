import io
import unittest
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image

from pdf_scanned_text_writer import replace_scanned_page_text


FONT_CANDIDATES = [
    Path("/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf"),
    Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
]


def make_scanned_pdf():
    image = np.full((400, 600, 3), 248, dtype=np.uint8)
    cv2.putText(image, "OLD NAME", (185, 235), cv2.FONT_HERSHEY_SIMPLEX,
                1.5, (18, 18, 18), 3, cv2.LINE_AA)
    buffer = io.BytesIO()
    Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB)).save(buffer, format="PNG")
    document = pymupdf.open()
    page = document.new_page(width=300, height=200)
    page.insert_image(page.rect, stream=buffer.getvalue())
    data = document.tobytes()
    document.close()
    return data, image


class ScannedPdfTextWriterTests(unittest.TestCase):
    def test_replaces_one_region_and_preserves_other_pixels_and_source(self):
        font = next((path for path in FONT_CANDIDATES if path.is_file()), None)
        if font is None:
            self.skipTest("No local Arabic-capable font installed")
        from PIL import features
        if not features.check_feature("raqm"):
            self.skipTest("Pillow libraqm is unavailable")

        source, original_pixels = make_scanned_pdf()
        original_copy = source[:]
        result, details = replace_scanned_page_text(
            source,
            page_number=1,
            bbox=[150, 130, 470, 280],
            replacement_text="اسم جديد",
            font_path=str(font),
            confirm_layout=True,
            allow_risky_preview=True,
        )
        self.assertEqual(source, original_copy)
        self.assertFalse(details["source_modified"])
        self.assertTrue(details["page_flattened"])
        self.assertTrue(details["outside_region_verified"])
        with pymupdf.open(stream=result, filetype="pdf") as output:
            self.assertEqual(output.page_count, 1)
            page = output[0]
            self.assertEqual(page.get_text("text").strip(), "")
            self.assertEqual(len(page.get_image_info()), 1)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False, colorspace=pymupdf.csRGB)
            rendered = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        x0, y0, x1, y1 = details["bbox_pixels"]
        outside = np.ones(original_pixels.shape[:2], dtype=bool)
        outside[y0:y1, x0:x1] = False
        original_rgb = cv2.cvtColor(original_pixels, cv2.COLOR_BGR2RGB)
        self.assertTrue(np.array_equal(rendered[outside], original_rgb[outside]))
        self.assertFalse(np.array_equal(rendered, original_rgb))

    def test_requires_explicit_confirmation(self):
        source, _ = make_scanned_pdf()
        with self.assertRaisesRegex(ValueError, "تأكيد"):
            replace_scanned_page_text(
                source, page_number=1, bbox=[150, 130, 470, 280],
                replacement_text="بديل", font_path=str(FONT_CANDIDATES[-1]),
                confirm_layout=False,
            )

    def test_rejects_native_text_pages_instead_of_flattening_them(self):
        document = pymupdf.open()
        page = document.new_page(width=300, height=200)
        page.insert_text((40, 80), "Native PDF text")
        source = document.tobytes()
        document.close()
        with self.assertRaisesRegex(ValueError, "صفحات الصور فقط"):
            replace_scanned_page_text(
                source, page_number=1, bbox=[20, 20, 200, 100],
                replacement_text="بديل", font_path=str(FONT_CANDIDATES[-1]),
                confirm_layout=True,
            )


if __name__ == "__main__":
    unittest.main()
