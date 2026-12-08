import unittest
from unittest.mock import patch

import numpy as np
import main


class BoundedOcrTests(unittest.TestCase):
    def test_timeout_failure_is_distinguishable_and_retryable(self):
        detail = main._ocr_failure_detail({
            "tesseract": {"available": False, "error": "Tesseract process timeout"},
            "paddleocr": {"available": False, "error": "disabled"},
        })
        self.assertEqual(detail["reason"], "engine_timeout")
        self.assertEqual(detail["timed_out_engines"], ["tesseract"])
        self.assertIn("انتهت مهلة", detail["message"])

    def test_no_text_failure_is_not_mislabeled_as_timeout(self):
        detail = main._ocr_failure_detail({
            "tesseract": {"available": True, "error": "no text detected"},
        })
        self.assertEqual(detail["reason"], "no_text")
        self.assertNotIn("timed_out_engines", detail)

    @patch.object(main.pytesseract, "image_to_data", return_value={
        "text": ["المجلس"], "page_num": [1], "block_num": [1],
        "par_num": [1], "line_num": [1], "conf": ["88"],
        "left": [10], "top": [10], "width": [100], "height": [25],
    })
    def test_tesseract_primary_pass_uses_configured_timeout(self, image_to_data):
        image = np.full((120, 240, 3), 255, dtype=np.uint8)
        rows, error = main._tesseract(image, "ara")
        self.assertIsNone(error)
        self.assertEqual(rows[0]["text"], "المجلس")
        self.assertEqual(image_to_data.call_count, 1)
        self.assertEqual(
            image_to_data.call_args.kwargs["timeout"],
            main.TESSERACT_TIMEOUT_SECONDS,
        )

    def test_preprocess_downscales_oversized_images_to_configured_edge(self):
        image = np.full((3000, 2000, 3), 255, dtype=np.uint8)
        with patch.object(main, "OCR_MAX_IMAGE_EDGE", 1600), patch.object(main, "_deskew", side_effect=lambda value: value):
            result = main._preprocess(image)
        self.assertEqual(max(result.shape[:2]), min(1600, main.OCR_PREPROCESS_TARGET_EDGE))
        self.assertLess(result.shape[0] * result.shape[1], image.shape[0] * image.shape[1])

    @patch.object(main.pytesseract, "image_to_data")
    def test_primary_timeout_retry_restores_original_pixel_coordinates(self, image_to_data):
        image = np.full((1800, 1200, 3), 255, dtype=np.uint8)
        image_to_data.side_effect = [
            RuntimeError("Tesseract process timeout"),
            {
                "text": ["المجلس"], "page_num": [1], "block_num": [1],
                "par_num": [1], "line_num": [1], "conf": ["80"],
                "left": [10], "top": [10], "width": [100], "height": [25],
            },
        ]
        with patch.object(main, "TESSERACT_RETRY_MAX_EDGE", 900), patch.object(main, "TESSERACT_RETRY_TIMEOUT_SECONDS", 12):
            rows, error = main._tesseract(image, "ara")
        self.assertIsNone(error)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["text"], "المجلس")
        # The timeout path must use the reduced image, then map both line and
        # word boxes back into the original 1800px coordinate system.
        self.assertEqual(rows[0]["bbox"], [20, 20, 220, 70])
        self.assertEqual(rows[0]["words"][0]["bbox"], [20, 20, 220, 70])
        self.assertEqual(image_to_data.call_count, 2)
        self.assertEqual(image_to_data.call_args.kwargs["timeout"], 12)
        self.assertEqual(max(image_to_data.call_args.args[0].shape[:2]), 900)
        self.assertEqual(max(image_to_data.call_args_list[0].args[0].shape[:2]), 1800)

    @patch.object(main.pytesseract, "image_to_data", side_effect=RuntimeError("Tesseract process timeout"))
    def test_retry_timeout_is_bounded_and_reported(self, image_to_data):
        image = np.full((1800, 1200, 3), 255, dtype=np.uint8)
        with patch.object(main, "TESSERACT_RETRY_MAX_EDGE", 900), patch.object(main, "TESSERACT_RETRY_TIMEOUT_SECONDS", 12):
            rows, error = main._tesseract(image, "ara")
        self.assertEqual(rows, [])
        self.assertIn("reduced-resolution retry failed", error)
        # A primary timeout must skip both expensive full-size variants and
        # perform exactly one bounded reduced-size retry.
        self.assertEqual(image_to_data.call_count, 2)
        timeouts = [call.kwargs["timeout"] for call in image_to_data.call_args_list]
        self.assertEqual(timeouts, [main.TESSERACT_TIMEOUT_SECONDS, 12])
        self.assertTrue(all(0 < value <= main.TESSERACT_TIMEOUT_SECONDS for value in timeouts))
        self.assertEqual(max(image_to_data.call_args_list[0].args[0].shape[:2]), 1800)
        self.assertEqual(max(image_to_data.call_args_list[1].args[0].shape[:2]), 900)


if __name__ == "__main__":
    unittest.main()
