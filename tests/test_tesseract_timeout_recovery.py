import unittest
from unittest.mock import patch

import numpy as np

import main


def _tesseract_result(text: str = "المجلس") -> dict:
    return {
        "text": [text],
        "page_num": [1],
        "block_num": [1],
        "par_num": [1],
        "line_num": [1],
        "conf": ["92"],
        "left": [10],
        "top": [20],
        "width": [90],
        "height": [24],
    }


class TesseractTimeoutRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.image = np.full((1200, 1000, 3), 255, dtype=np.uint8)

    @patch.object(main.pytesseract, "image_to_data")
    def test_primary_timeout_skips_full_size_variants_and_uses_small_retry(self, image_to_data):
        image_to_data.side_effect = [
            RuntimeError("Tesseract process timeout"),
            _tesseract_result(),
        ]

        with (
            patch.object(main, "TESSERACT_TIMEOUT_SECONDS", 25),
            patch.object(main, "TESSERACT_RETRY_TIMEOUT_SECONDS", 20),
            patch.object(main, "TESSERACT_RETRY_MAX_EDGE", 800),
        ):
            rows, error = main._tesseract(self.image, "ara", page_segmentation=11)

        self.assertIsNone(error)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["text"], "المجلس")
        # One timed-out full-size call, followed immediately by one smaller call.
        self.assertEqual(image_to_data.call_count, 2)
        retry_call = image_to_data.call_args_list[1]
        self.assertEqual(retry_call.kwargs["timeout"], 20)
        retry_image = retry_call.args[0]
        self.assertLessEqual(max(retry_image.shape[:2]), 800)

    @patch.object(main.pytesseract, "image_to_data")
    def test_reduced_retry_timeout_is_reported_without_extra_full_size_passes(self, image_to_data):
        image_to_data.side_effect = [
            RuntimeError("Tesseract process timeout"),
            RuntimeError("Tesseract process timeout"),
        ]

        with (
            patch.object(main, "TESSERACT_TIMEOUT_SECONDS", 25),
            patch.object(main, "TESSERACT_RETRY_TIMEOUT_SECONDS", 20),
            patch.object(main, "TESSERACT_RETRY_MAX_EDGE", 800),
        ):
            rows, error = main._tesseract(self.image, "ara", page_segmentation=11)

        self.assertEqual(rows, [])
        self.assertIn("reduced-resolution retry failed", error)
        self.assertEqual(image_to_data.call_count, 2)


if __name__ == "__main__":
    unittest.main()
