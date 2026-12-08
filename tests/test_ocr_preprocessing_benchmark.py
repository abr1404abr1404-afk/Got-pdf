import unittest

import numpy as np

from tools.ocr_preprocessing_benchmark import (build_variants, extract_surya_lines, extract_nuqta_text, extract_nuqta_lines, summarize, recommend_category_winners, _line_confidence)


class FakeOCR:
    @staticmethod
    def _preprocess(image):
        return image.copy()


class OCRPreprocessingBenchmarkTests(unittest.TestCase):
    def test_confidence_normalizes_probabilities_and_ignores_missing_values(self):
        lines = [
            {"text": "أ", "confidence": 0.91},
            {"text": "ب", "confidence": 82.0},
            {"text": "ج", "confidence": None},
            {"text": "د", "confidence": "bad"},
        ]
        self.assertEqual(_line_confidence(lines), 86.5)
        self.assertIsNone(_line_confidence([{"text": "بدون درجة"}]))

    def test_summary_includes_failure_empty_confidence_and_latency_metrics(self):
        rows = [
            {"engine": "tesseract", "preprocessing": "source", "cer": 0.2, "wer": 0.3,
             "seconds": 1.0, "confidence": 90.0, "prediction": "نص", "error": None},
            {"engine": "tesseract", "preprocessing": "source", "cer": 1.0, "wer": 1.0,
             "seconds": 3.0, "confidence": None, "prediction": "", "error": "timeout"},
        ]
        result = summarize(rows)[0]
        self.assertEqual(result["failure_rate"], 0.5)
        self.assertEqual(result["empty_rate"], 0.5)
        self.assertEqual(result["mean_confidence"], 90.0)
        self.assertEqual(result["confidence_samples"], 1)
        self.assertEqual(result["median_seconds"], 2.0)
        self.assertEqual(result["p95_seconds"], 2.9)

    def test_preprocessing_variants_keep_page_dimensions(self):
        image = np.full((160, 320, 3), 255, dtype=np.uint8)
        image[50:110, 40:280] = 20
        variants = build_variants(image, FakeOCR)

        self.assertEqual(set(variants), {"source", "production", "clahe", "adaptive", "otsu", "sharpen"})
        for variant in variants.values():
            self.assertEqual(variant.shape, image.shape)
            self.assertEqual(variant.dtype, np.uint8)

    def test_surya_lines_are_normalized_to_project_schema(self):
        page = {
            "text_lines": [
                {"text": "اختبار عربي", "confidence": 0.93, "bbox": [10.2, 20.4, 90.8, 40.6]},
                {"text": "polygon fallback", "confidence": 0.8,
                 "polygon": [[1, 2], [9, 2], [9, 8], [1, 8]]},
                {"text": "", "confidence": 0.2, "bbox": [0, 0, 1, 1]},
            ]
        }
        rows = extract_surya_lines(page)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["bbox"], [10, 20, 90, 40])
        self.assertEqual(rows[0]["engine"], "surya")
        self.assertEqual(rows[1]["bbox"], [1, 2, 9, 8])

    def test_nuqta_full_page_text_is_read_from_dict_or_object(self):
        self.assertEqual(extract_nuqta_text({"text": "نص عربي"}), "نص عربي")
        self.assertEqual(extract_nuqta_text({"text": ""}), "")

    def test_nuqta_line_geometry_is_normalized_without_fake_confidence(self):
        rows = extract_nuqta_lines({"pages": [{"lines": [
            {"text": "سطر عربي", "bbox": [10.2, 20.4, 90.8, 40.6]},
            {"text": "invalid", "bbox": [20, 20, 10, 40]},
            {"text": "missing box"},
        ]}]})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["bbox"], [10, 20, 91, 41])
        self.assertFalse(rows[0]["confidence_available"])
        self.assertNotIn("confidence", rows[0])

    def test_summary_reports_paired_metrics(self):
        rows = [
            {"engine": "tesseract", "preprocessing": "source", "cer": 0.2, "wer": 0.3, "seconds": 1.0, "error": None},
            {"engine": "tesseract", "preprocessing": "source", "cer": 0.1, "wer": 0.2, "seconds": 2.0, "error": None},
        ]
        result = summarize(rows)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["samples"], 2)
        self.assertEqual(result[0]["mean_cer"], 0.15)

    def test_category_winner_requires_five_distinct_clean_samples(self):
        insufficient = [{
            "sample_id": f"sample-{i}", "category": "printed_arabic",
            "engine": "tesseract", "preprocessing": "clahe",
            "cer": 0.02, "wer": 0.03, "seconds": 1.0,
            "prediction": "نص عربي", "error": None,
        } for i in range(4)]
        self.assertEqual(
            recommend_category_winners(insufficient)[0]["status"],
            "insufficient_samples",
        )

        sufficient = [{
            "sample_id": f"sample-{i}", "category": "printed_arabic",
            "engine": "tesseract", "preprocessing": "clahe",
            "cer": 0.02, "wer": 0.03, "seconds": 1.0,
            "prediction": "نص عربي", "error": None,
        } for i in range(5)]
        winner = recommend_category_winners(sufficient)[0]
        self.assertEqual(winner["status"], "candidate")
        self.assertEqual(winner["preprocessing"], "clahe")
        self.assertFalse(winner["production_change"])


if __name__ == "__main__":
    unittest.main()
