import unittest
from unittest.mock import patch

import numpy as np
import main


class HybridOcrSelectionTests(unittest.TestCase):
    def setUp(self):
        self._local_only_policy_patch = patch.object(
            main, "local_ocr_only_enabled", return_value=False
        )
        self._local_only_policy_patch.start()
        self.addCleanup(self._local_only_policy_patch.stop)
        self.image = np.full((240, 320, 3), 255, dtype=np.uint8)
        self.row = {
            "text": "المجلس",
            "confidence": 86.0,
            "bbox": [10, 20, 150, 55],
            "engine": "paddleocr",
        }

    @patch.object(main, "analyze_text_style", return_value=None)
    @patch.object(main, "analyze_layout")
    @patch.object(main, "_tesseract", return_value=([{
        "text": "المجلس", "confidence": 82.0, "bbox": [10, 20, 150, 55],
        "engine": "tesseract",
    }], None))
    @patch.object(main, "_paddle", return_value=([{
        "text": "المجلس", "confidence": 86.0, "bbox": [10, 20, 150, 55],
        "engine": "paddleocr",
    }], None))
    @patch.object(main, "_preprocess", side_effect=lambda image: image)
    def test_confident_paddle_result_still_cross_checks_tesseract_once(
        self, preprocess, paddle, tesseract, analyze_layout, style
    ):
        analyze_layout.return_value = {
            "lines": [dict(self.row)], "direction": "rtl"
        }
        with patch.object(main, "_paddle_runtime_available", return_value=True), patch.object(main, "OCR_MODE", "hybrid"), patch.object(main, "should_retry_ocr_quality", return_value=False):
            result = main._hybrid(self.image, "ara")
        tesseract.assert_called_once()
        self.assertEqual(result["engine"], "hybrid")
        self.assertEqual(result["lines"][0]["text"], "المجلس")

    @patch.object(main, "analyze_text_style", return_value=None)
    @patch.object(main, "analyze_layout")
    @patch.object(main, "_tesseract", return_value=([{
        "text": "المجلس", "confidence": 82.0, "bbox": [10, 20, 150, 55],
        "engine": "tesseract",
    }], None))
    @patch.object(main, "_paddle", return_value=([{
        "text": "المجلس", "confidence": 22.0, "bbox": [10, 20, 150, 55],
        "engine": "paddleocr",
    }], None))
    @patch.object(main, "_preprocess", side_effect=lambda image: image)
    def test_weak_paddle_result_falls_back_to_tesseract(
        self, preprocess, paddle, tesseract, analyze_layout, style
    ):
        analyze_layout.return_value = {
            "lines": [{
                "text": "المجلس", "confidence": 82.0, "bbox": [10, 20, 150, 55],
                "engine": "tesseract",
            }], "direction": "rtl"
        }
        with patch.object(main, "_paddle_runtime_available", return_value=True), patch.object(main, "OCR_MODE", "hybrid"), patch.object(main, "should_retry_ocr_quality", return_value=False):
            result = main._hybrid(self.image, "ara")
        tesseract.assert_called_once()
        self.assertEqual(result["engine"], "hybrid")
        self.assertEqual(result["lines"][0]["text"], "المجلس")

    @patch.object(main, "analyze_text_style", return_value=None)
    @patch.object(main, "analyze_layout")
    @patch.object(main, "_tesseract", return_value=([{
        "text": "المجلس", "confidence": 82.0, "bbox": [10, 20, 150, 55],
        "engine": "tesseract",
    }], None))
    @patch.object(main, "_paddle", return_value=([{
        "text": "المجلس", "confidence": 90.0, "bbox": [10, 20, 150, 55],
        "engine": "paddleocr",
    }], None))
    @patch.object(main, "_preprocess", side_effect=lambda image: image)
    def test_explicit_tesseract_override_runs_even_when_paddle_is_confident(
        self, preprocess, paddle, tesseract, analyze_layout, style
    ):
        analyze_layout.return_value = {
            "lines": [{
                "text": "المجلس", "confidence": 82.0, "bbox": [10, 20, 150, 55],
                "engine": "tesseract",
            }], "direction": "rtl"
        }
        with patch.object(main, "OCR_MODE", "hybrid"), patch.object(main, "should_retry_ocr_quality", return_value=False):
            result = main._hybrid(self.image, "ara", "tesseract")
        tesseract.assert_called_once()
        paddle.assert_not_called()
        self.assertEqual(result["engine"], "tesseract")


    def test_quality_retry_preserves_optional_specialist_lines(self):
        tess_first = {
            "text": "سطر تيسراكت", "confidence": 82.0,
            "bbox": [10, 10, 150, 30], "engine": "tesseract",
        }
        tess_retry = {
            "text": "سطر تيسراكت", "confidence": 90.0,
            "bbox": [11, 10, 151, 30], "engine": "tesseract_retry",
        }
        paddle_row = {
            "text": "سطر بادل", "confidence": 86.0,
            "bbox": [10, 45, 150, 65], "engine": "paddleocr",
        }
        surya_row = {
            "text": "سطر سوريا", "confidence": 88.0,
            "bbox": [10, 80, 150, 100], "engine": "surya",
        }
        with (
            patch.object(main, "_document_focus_crop", return_value=(self.image, None)),
            patch.object(main, "_preprocess", side_effect=lambda image: image),
            patch.object(main, "_ocr_page_routing", return_value={
                "strategy": "layout_aware", "engine_plan": {"candidates": ["paddleocr"]},
                "preserve_strokes": False, "tesseract_psm": 11,
            }),
            patch.object(main, "OCR_MODE", "hybrid"),
            patch.object(main, "_paddle_runtime_available", return_value=True),
            patch.object(main, "_paddle", return_value=([paddle_row], None)),
            patch.object(main, "_tesseract", side_effect=[([tess_first], None), ([tess_retry], None)]),
            patch.object(main, "SURYA_OCR_URL", "https://surya.example"),
            patch.object(main, "EASYOCR_OCR_URL", ""),
            patch.object(main, "run_optional_ocr_worker", return_value=([surya_row], None)),
            patch.object(main, "should_retry_ocr_quality", return_value=True),
            patch.object(main, "assess_ocr_quality", side_effect=[
                {"score": 50.0}, {"score": 80.0}, {"score": 80.0},
            ]),
            patch.object(main, "analyze_layout", side_effect=lambda rows, width, height: {
                "lines": rows, "direction": "rtl",
            }),
            patch.object(main, "analyze_text_style", return_value=None),
        ):
            result = main._hybrid(self.image, "ara")

        texts = {line["text"] for line in result["lines"]}
        self.assertTrue({"سطر تيسراكت", "سطر بادل", "سطر سوريا"}.issubset(texts))
        self.assertTrue(result["quality_retry"]["accepted"])
        self.assertIn("fusion", result["quality_retry"])
        self.assertEqual(result["engine_selection"]["selected"], "region_fusion+quality_retry")
        self.assertEqual(result["engine_selection"]["contributing_engines"], [
            "paddleocr", "surya", "tesseract", "tesseract_retry",
        ])

    def test_weak_dense_print_automatically_retries_with_paddle(self):
        tess_row = {
            "text": "المجلس", "confidence": 38.0,
            "bbox": [10, 20, 150, 55], "engine": "tesseract",
        }
        paddle_row = {
            "text": "المجلس", "confidence": 86.0,
            "bbox": [10, 20, 150, 55], "engine": "paddleocr",
        }
        with (
            patch.object(main, "_document_focus_crop", return_value=(self.image, None)),
            patch.object(main, "_preprocess", side_effect=lambda image: image),
            patch.object(main, "_ocr_page_routing", return_value={
                "strategy": "standard_block", "engine_plan": {"candidates": ["tesseract"]},
                "preserve_strokes": False, "tesseract_psm": 6,
            }),
            patch.object(main, "OCR_MODE", "hybrid"),
            patch.object(main, "PADDLEOCR_REMOTE_URL", ""),
            patch.object(main, "_paddle_runtime_available", return_value=True),
            patch.object(main, "_tesseract", return_value=([tess_row], None)),
            patch.object(main, "_paddle", return_value=([paddle_row], None)) as paddle,
            patch.object(main, "analyze_layout", side_effect=lambda rows, width, height: {
                "lines": rows, "direction": "rtl",
            }),
            patch.object(main, "analyze_text_style", return_value=None),
            patch.object(main, "should_retry_ocr_quality", return_value=False),
        ):
            result = main._hybrid(self.image, "ara")

        paddle.assert_called_once()
        self.assertTrue(result["routing"]["paddle_fallback_triggered"])
        self.assertEqual(result["routing"]["paddle_fallback_result"], "text_returned")
        self.assertEqual(result["engine"], "hybrid")

    def test_hybrid_without_paddle_uses_tesseract_fallback(self):
        tess_row = dict(self.row, engine="tesseract")
        with (
            patch.object(main, "_preprocess", return_value=self.image),
            patch.object(main, "_paddle") as paddle,
            patch.object(main, "_tesseract", return_value=([tess_row], None)) as tesseract,
            patch.object(main, "analyze_layout", return_value={"lines": [tess_row], "direction": "rtl"}),
            patch.object(main, "analyze_text_style", return_value=None),
            patch.object(main, "_paddle_runtime_available", return_value=False),
            patch.object(main, "OCR_MODE", "hybrid"),
            patch.object(main, "should_retry_ocr_quality", return_value=False),
        ):
            result = main._hybrid(self.image, "ara")
        paddle.assert_not_called()
        tesseract.assert_called_once()
        self.assertEqual(result["engine"], "tesseract")

    def test_explicit_paddle_override_requires_opt_in(self):
        with patch.object(main, "PADDLE_OCR_OPT_IN", False):
            with self.assertRaises(ValueError):
                main._hybrid(self.image, "ara", "paddleocr")


if __name__ == "__main__":
    unittest.main()
