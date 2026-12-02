import unittest

from ocr_quality import assess_ocr_quality, should_retry_ocr_quality


class OcrQualityAssessmentTests(unittest.TestCase):
    def test_good_arabic_result_has_no_review_warning(self):
        rows = [
            {
                "text": "هذا نص عربي واضح للاختبار",
                "confidence": 92,
                "bbox": [10, 10, 450, 60],
                "words": [{"confidence": 92}],
            },
            {
                "text": "وهذا سطر ثان يحتوي على كلمات مفهومة",
                "confidence": 90,
                "bbox": [10, 80, 500, 130],
                "words": [{"confidence": 90}],
            },
            {
                "text": "والسطر الثالث لاستكمال عينة النص",
                "confidence": 94,
                "bbox": [10, 150, 480, 200],
                "words": [{"confidence": 94}],
            },
        ]
        result = assess_ocr_quality(rows, 600, 800)
        self.assertFalse(result["review_recommended"])
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["score_type"], "heuristic_review_signal_not_accuracy")

    def test_missing_engine_confidence_is_not_treated_as_zero(self):
        rows = [{
            "text": "هذا نص عربي واضح من محرك لا يوفر درجة ثقة",
            "confidence": 0,
            "confidence_available": False,
            "bbox": [10, 10, 500, 90],
        }]
        result = assess_ocr_quality(rows, 600, 800)
        self.assertFalse(result["metrics"]["confidence_available"])
        self.assertIsNone(result["metrics"]["mean_confidence"])
        self.assertNotIn("low_recognition_confidence", result["warnings"])
        self.assertGreater(result["score"], 0)

    def test_empty_result_recommends_review(self):
        result = assess_ocr_quality([], 600, 800)
        self.assertTrue(result["review_recommended"])
        self.assertIn("no_text_detected", result["warnings"])
        self.assertEqual(result["score"], 0.0)

    def test_low_arabic_content_is_flagged_for_arabic_document(self):
        rows = [{
            "text": "this is only latin text and not Arabic",
            "confidence": 88,
            "bbox": [10, 10, 500, 100],
        }]
        result = assess_ocr_quality(rows, 600, 800, expected_arabic=True)
        self.assertIn("arabic_script_not_detected", result["warnings"])

    def test_english_document_does_not_get_arabic_script_warning(self):
        rows = [{
            "text": "This is an English paragraph for testing OCR output",
            "confidence": 88,
            "bbox": [10, 10, 500, 100],
        }]
        result = assess_ocr_quality(rows, 600, 800, expected_arabic=False)
        self.assertNotIn("arabic_script_not_detected", result["warnings"])

    def test_invalid_boxes_do_not_crash_assessment(self):
        rows = [{"text": "اختبار عربي بسيط", "confidence": 70, "bbox": []}]
        result = assess_ocr_quality(rows, 0, 0)
        self.assertTrue(result["review_recommended"])
        self.assertEqual(result["metrics"]["bbox_coverage_ratio"], 0.0)

    def test_quality_retry_is_bounded_to_weak_non_timeout_results(self):
        weak = {"warnings": ["low_recognition_confidence"], "review_recommended": True}
        strong = {"warnings": [], "review_recommended": False}
        self.assertTrue(should_retry_ocr_quality(weak))
        self.assertFalse(should_retry_ocr_quality(weak, timed_out=True))
        self.assertFalse(should_retry_ocr_quality(strong))

    def test_engine_disagreement_triggers_one_comparison_retry(self):
        disagreement = {
            "warnings": ["engine_disagreement"],
            "review_recommended": True,
        }
        self.assertTrue(should_retry_ocr_quality(disagreement))
        self.assertFalse(should_retry_ocr_quality(disagreement, timed_out=True))

    def test_confident_engine_outlier_triggers_comparison_retry(self):
        outlier = {
            "warnings": ["engine_consensus_outlier"],
            "review_recommended": True,
        }
        self.assertTrue(should_retry_ocr_quality(outlier))


if __name__ == "__main__":
    unittest.main()
