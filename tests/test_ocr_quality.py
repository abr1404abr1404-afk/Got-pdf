import unittest

from ocr_quality import (
    assess_ocr_quality, has_weak_retry_spatial_corroboration,
    should_retry_ocr_quality,
)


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

    def test_arabic_extended_and_presentation_letters_count_as_arabic(self):
        text = chr(0x08A0) + chr(0x08A1) + chr(0xFEFB) + " " + "نص عربي"
        result = assess_ocr_quality([{
            "text": text, "confidence": 90, "bbox": [10, 10, 500, 100],
        }], 600, 800, expected_arabic=True)
        self.assertGreater(result["metrics"]["arabic_character_ratio"], 0.5)
        self.assertNotIn("arabic_script_not_detected", result["warnings"])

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

    def test_unresolved_engine_disagreement_requires_review(self):
        rows = [
            {
                "text": "هذا نص عربي متفق عليه",
                "confidence": 94,
                "bbox": [10, 10, 450, 60],
            },
            {
                "text": "قراءة مرشحة غير محسومة",
                "confidence": 96,
                "bbox": [10, 80, 450, 130],
                "ocr_review_required": True,
                "ocr_alternatives": [
                    {"text": "قراءة مرشحة غير محسومة", "engine": "tesseract"},
                    {"text": "قراءة بديلة مختلفة", "engine": "paddleocr"},
                ],
            },
        ]
        result = assess_ocr_quality(rows, 600, 800)
        self.assertTrue(result["review_recommended"])
        self.assertIn("cross_engine_disagreement", result["warnings"])
        self.assertEqual(result["metrics"]["cross_engine_disagreement_count"], 1)
        self.assertEqual(result["metrics"]["cross_engine_disagreement_ratio"], 0.5)
        self.assertGreater(result["metrics"]["cross_engine_disagreement_penalty"], 0)

    def test_engine_disagreement_does_not_trigger_unvalidated_auto_retry(self):
        assessment = {
            "warnings": ["cross_engine_disagreement"],
            "review_recommended": True,
        }
        self.assertFalse(should_retry_ocr_quality(assessment))

    def test_quality_retry_is_bounded_to_weak_non_timeout_results(self):
        weak = {"warnings": ["low_recognition_confidence"], "review_recommended": True}
        strong = {"warnings": [], "review_recommended": False}
        self.assertTrue(should_retry_ocr_quality(weak))
        self.assertFalse(should_retry_ocr_quality(weak, timed_out=True))
        self.assertFalse(should_retry_ocr_quality(strong))


    def test_retry_fusion_guard_rejects_pathological_unmatched_region_explosion(self):
        # Regression signature from handwritten page 3: 288 detections became
        # 279 regions, with only 6 conflicting regions. The high heuristic score
        # did not prevent a materially worse reference CER.
        self.assertTrue(has_weak_retry_spatial_corroboration({
            "input_lines": 288,
            "output_regions": 279,
            "conflicting_regions": 6,
            "corroborated_regions": 0,
        }))

    def test_retry_fusion_guard_keeps_well_aligned_multi_engine_candidates(self):
        # These match the materially improved handwritten retry pages 2 and 5.
        self.assertFalse(has_weak_retry_spatial_corroboration({
            "input_lines": 94,
            "output_regions": 41,
            "conflicting_regions": 21,
            "corroborated_regions": 20,
        }))
        self.assertFalse(has_weak_retry_spatial_corroboration({
            "input_lines": 116,
            "output_regions": 43,
            "conflicting_regions": 22,
            "corroborated_regions": 22,
        }))

    def test_retry_fusion_guard_does_not_block_small_or_single_engine_results(self):
        self.assertFalse(has_weak_retry_spatial_corroboration({
            "input_lines": 40,
            "output_regions": 39,
            "conflicting_regions": 0,
            "corroborated_regions": 0,
        }))
        self.assertFalse(has_weak_retry_spatial_corroboration(None))


    def test_retry_fusion_guard_does_not_treat_conflicts_as_corroboration(self):
        self.assertTrue(has_weak_retry_spatial_corroboration({
            "input_lines": 288,
            "output_regions": 279,
            "conflicting_regions": 25,
            "corroborated_regions": 0,
        }))

    def test_retry_fusion_guard_requires_explicit_positive_agreement_metric(self):
        # Legacy diagnostics with conflicts only cannot establish agreement.
        self.assertFalse(has_weak_retry_spatial_corroboration({
            "input_lines": 288,
            "output_regions": 279,
            "conflicting_regions": 0,
        }))

    def test_retry_fusion_guard_ignores_malformed_diagnostics(self):
        self.assertFalse(has_weak_retry_spatial_corroboration({
            "input_lines": "unknown",
            "output_regions": None,
            "conflicting_regions": [],
        }))

    def test_corrupt_unicode_characters_are_flagged_without_penalizing_valid_arabic(self):
        clean = assess_ocr_quality([{
            "text": "هذا نص عربي سليم للاختبار والتأكد من القراءة",
            "confidence": 92,
            "bbox": [10, 10, 450, 60],
        }], 600, 800)
        corrupt = assess_ocr_quality([{
            "text": "هذا نص عربي " + chr(0xfffd) + chr(0xfffd) + " للاختبار والتأكد من القراءة",
            "confidence": 92,
            "bbox": [10, 10, 450, 60],
        }], 600, 800)
        self.assertNotIn("suspicious_characters_detected", clean["warnings"])
        self.assertIn("suspicious_characters_detected", corrupt["warnings"])
        self.assertEqual(corrupt["metrics"]["suspicious_character_count"], 2)
        self.assertLess(corrupt["score"], clean["score"])

    def test_non_finite_confidence_and_geometry_are_ignored_safely(self):
        result = assess_ocr_quality([{
            "text": "نص عربي صالح للاختبار",
            "confidence": float("nan"),
            "bbox": [0, 0, float("inf"), 20],
        }], 600, 800)
        self.assertEqual(result["metrics"]["mean_confidence"], 0.0)
        self.assertEqual(result["metrics"]["bbox_coverage_ratio"], 0.0)


if __name__ == "__main__":
    unittest.main()
