import io
import unittest
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image

from pdf_scanned_text_regions import replace_scanned_page_regions

FONT_CANDIDATES = [
    Path("/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf"),
    Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
]


def make_two_line_scanned_pdf():
    image = np.full((500, 700, 3), 248, dtype=np.uint8)
    cv2.putText(image, "OLD FIRST", (150, 165), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (18, 18, 18), 3, cv2.LINE_AA)
    cv2.putText(image, "OLD SECOND", (150, 355), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (18, 18, 18), 3, cv2.LINE_AA)
    buffer = io.BytesIO()
    Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB)).save(buffer, format="PNG")
    document = pymupdf.open()
    page = document.new_page(width=350, height=250)
    page.insert_image(page.rect, stream=buffer.getvalue())
    data = document.tobytes()
    document.close()
    return data


class ScannedPdfTextRegionsTests(unittest.TestCase):
    def test_replaces_multiple_non_overlapping_regions_in_one_page_copy(self):
        font = next((path for path in FONT_CANDIDATES if path.is_file()), None)
        if font is None:
            self.skipTest("No local Arabic-capable font installed")
        from PIL import features
        if not features.check_feature("raqm"):
            self.skipTest("Pillow libraqm is unavailable")
        source = make_two_line_scanned_pdf()
        original = source[:]
        result, details = replace_scanned_page_regions(
            source,
            page_number=1,
            replacements=[
                {"bbox": [100, 70, 570, 230], "replacement_text": "النص الأول الجديد"},
                {"bbox": [100, 260, 570, 420], "replacement_text": "النص الثاني الجديد"},
            ],
            font_path=str(font),
            confirm_layout=True,
            allow_risky_preview=True,
        )
        self.assertEqual(source, original)
        self.assertEqual(details["replacement_count"], 2)
        self.assertTrue(details["outside_regions_verified"])
        with pymupdf.open(stream=result, filetype="pdf") as output:
            self.assertEqual(output.page_count, 1)
            self.assertEqual(output[0].get_text("text").strip(), "")
            self.assertEqual(len(output[0].get_image_info()), 1)

    def test_rejects_overlapping_regions(self):
        font = next((path for path in FONT_CANDIDATES if path.is_file()), None)
        if font is None:
            self.skipTest("No local Arabic-capable font installed")
        from PIL import features
        if not features.check_feature("raqm"):
            self.skipTest("Pillow libraqm is unavailable")
        with self.assertRaisesRegex(ValueError, "متداخلة"):
            replace_scanned_page_regions(
                make_two_line_scanned_pdf(),
                page_number=1,
                replacements=[
                    {"bbox": [100, 70, 400, 240], "replacement_text": "الأول"},
                    {"bbox": [200, 150, 500, 300], "replacement_text": "الثاني"},
                ],
                font_path=str(font),
                confirm_layout=True,
                allow_risky_preview=True,
            )


if __name__ == "__main__":
    unittest.main()
