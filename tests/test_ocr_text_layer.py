"""Round-trip tests for invisible searchable OCR text layers."""
import os
import unittest

import pymupdf
from ocr_text_layer import add_verified_ocr_text_layer, _normalized


def _pdf():
    doc = pymupdf.open()
    doc.new_page(width=300, height=200)
    result = doc.tobytes()
    doc.close()
    return result


class OCRTextLayerTests(unittest.TestCase):
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

    def test_ocr_layer_is_searchable_after_reopen(self):
        if not os.path.isfile(self.font):
            self.skipTest("DejaVuSans test font is unavailable")
        result = add_verified_ocr_text_layer(
            _pdf(), page_index=0, font_path=self.font,
            words=[{"text": "Attendance", "bbox": [20, 30, 150, 55]}],
        )
        self.assertTrue(result["round_trip_extraction_verified"])
        self.assertEqual(result["edit_class"], "searchable_ocr_layer_not_native_text_edit")
        reopened = pymupdf.open(stream=result["pdf_bytes"], filetype="pdf")
        try:
            self.assertIn("Attendance", reopened[0].get_text())
        finally:
            reopened.close()

    def test_rejects_ocr_bbox_outside_page(self):
        if not os.path.isfile(self.font):
            self.skipTest("DejaVuSans test font is unavailable")
        with self.assertRaisesRegex(ValueError, "fully inside"):
            add_verified_ocr_text_layer(
                _pdf(), page_index=0, font_path=self.font,
                words=[{"text": "outside", "bbox": [290, 190, 320, 220]}],
            )

    def test_rejects_unknown_ocr_item_fields(self):
        with self.assertRaisesRegex(ValueError, "exactly text and bbox"):
            add_verified_ocr_text_layer(
                _pdf(), page_index=0, font_path="/missing/font.ttf",
                words=[{"text": "x", "bbox": [1, 1, 20, 20], "confidence": 1}],
            )

    def test_whitespace_normalization_collapses_real_whitespace(self):
        self.assertEqual(_normalized("alpha\\n\\t beta   gamma"), "alpha beta gamma")


if __name__ == "__main__":
    unittest.main()
