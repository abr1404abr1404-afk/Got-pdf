import unittest

from ocr_routing import classify_page_features, choose_available_engines, measure_central_gutter, should_route_nuqta, should_try_paddle_fallback, strategy_preserves_strokes


class PageRoutingTests(unittest.TestCase):
    def test_sustained_center_gutter_detects_two_column_layout(self):
        projection = [0.18] * 1000
        projection[450:550] = [0.0] * 100
        self.assertGreaterEqual(measure_central_gutter(projection), 0.72)

    def test_single_narrow_whitespace_gap_does_not_fake_a_column_gutter(self):
        projection = [0.18] * 1000
        projection[498:502] = [0.0] * 4
        self.assertLess(measure_central_gutter(projection), 0.72)

    def test_empty_projection_has_no_detected_gutter(self):
        self.assertEqual(measure_central_gutter([]), 0.0)

    def test_dense_printed_page_uses_block_segmentation(self):
        profile = classify_page_features({
            "width": 1200, "height": 1600, "contrast": 72,
            "ink_ratio": 0.12, "component_count": 1200, "column_gutter": 0.2,
        })
        self.assertEqual(profile["document_type"], "printed_dense")
        self.assertEqual(profile["tesseract_psm"], 6)

    def test_sparse_decorative_page_uses_sparse_segmentation(self):
        profile = classify_page_features({
            "width": 1200, "height": 1600, "contrast": 60,
            "ink_ratio": 0.018, "component_count": 55, "column_gutter": 0.1,
        })
        self.assertEqual(profile["document_type"], "sparse_or_decorative")
        self.assertEqual(profile["tesseract_psm"], 11)

    def test_low_quality_scan_selects_enhanced_strategy(self):
        profile = classify_page_features({
            "width": 1000, "height": 1400, "contrast": 18,
            "ink_ratio": 0.08, "component_count": 400, "column_gutter": 0.1,
        })
        self.assertEqual(profile["strategy"], "enhanced_sparse")

    def test_complex_layout_is_classified(self):
        profile = classify_page_features({
            "width": 1600, "height": 1200, "contrast": 65,
            "ink_ratio": 0.11, "component_count": 900, "column_gutter": 0.9,
        })
        self.assertEqual(profile["document_type"], "multi_column_or_layout_complex")

    def test_router_never_selects_unavailable_engines(self):
        profile = classify_page_features({
            "width": 1200, "height": 1600, "contrast": 60,
            "ink_ratio": 0.02, "component_count": 40, "column_gutter": 0.1,
        })
        plan = choose_available_engines(profile, ["tesseract"])
        self.assertEqual(plan["primary"], "tesseract")
        self.assertEqual(plan["candidates"], ["tesseract"])
        self.assertFalse(plan["ensemble"])

    def test_clean_printed_page_uses_only_measured_lightweight_primary(self):
        profile = classify_page_features({
            "width": 1200, "height": 1600, "contrast": 72,
            "ink_ratio": 0.12, "component_count": 1200, "column_gutter": 0.2,
        })
        plan = choose_available_engines(profile, ["tesseract", "paddleocr"])
        self.assertEqual(plan["primary"], "tesseract")
        self.assertEqual(plan["candidates"], ["tesseract"])
        self.assertFalse(plan["ensemble"])

    def test_router_prefers_configured_paddle_for_sparse_recovery(self):
        profile = classify_page_features({
            "width": 1200, "height": 1600, "contrast": 60,
            "ink_ratio": 0.02, "component_count": 40, "column_gutter": 0.1,
        })
        plan = choose_available_engines(profile, ["tesseract", "paddleocr"])
        self.assertEqual(plan["primary"], "paddleocr")
        self.assertTrue(plan["ensemble"])

    def test_hybrid_uses_paddle_fallback_when_tesseract_returns_no_text(self):
        self.assertTrue(should_try_paddle_fallback("hybrid", True, False, [], 0))

    def test_hybrid_uses_paddle_fallback_when_tesseract_confidence_is_weak(self):
        self.assertTrue(should_try_paddle_fallback("hybrid", True, False, [{"text": "نص"}], 42.0))

    def test_hybrid_skips_paddle_fallback_when_tesseract_is_strong(self):
        self.assertFalse(should_try_paddle_fallback("hybrid", True, False, [{"text": "نص"}], 76.0))

    def test_paddle_fallback_never_runs_twice_or_without_availability(self):
        rows = [{"text": "نص"}]
        self.assertFalse(should_try_paddle_fallback("hybrid", True, True, rows, 20.0))
        self.assertFalse(should_try_paddle_fallback("hybrid", False, False, rows, 20.0))

    def test_explicit_tesseract_mode_does_not_start_paddle_fallback(self):
        self.assertFalse(should_try_paddle_fallback("tesseract", True, False, [], 0))

    def test_paddle_fallback_treats_non_finite_confidence_as_weak(self):
        rows = [{"text": "نص"}]
        for confidence in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(confidence=confidence):
                self.assertTrue(should_try_paddle_fallback("hybrid", True, False, rows, confidence))

    def test_paddle_fallback_treats_non_finite_threshold_as_invalid(self):
        self.assertTrue(should_try_paddle_fallback(
            "hybrid", True, False, [{"text": "نص"}], 80.0, float("nan")
        ))

    def test_nuqta_routes_non_finite_confidence_conservatively(self):
        for confidence in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(confidence=confidence):
                self.assertTrue(should_route_nuqta(
                    "ara", True, False, True, confidence
                ))

    def test_malformed_and_non_finite_features_fall_back_safely(self):
        profile = classify_page_features({
            "width": "not-a-number", "height": float("inf"),
            "contrast": float("nan"), "ink_ratio": "invalid",
            "component_count": -4, "column_gutter": float("inf"),
        })
        self.assertEqual(profile["features"]["aspect_ratio"], 1.0)
        self.assertEqual(profile["features"]["contrast"], 0.0)
        self.assertEqual(profile["features"]["ink_ratio"], 0.0)
        self.assertEqual(profile["features"]["component_count"], 0)
        self.assertEqual(profile["features"]["column_gutter"], 0.0)
        self.assertEqual(profile["strategy"], "enhanced_sparse")

    def test_gutter_projection_fails_closed_on_invalid_samples(self):
        # Invalid samples must not be interpreted as blank paper: that could
        # fabricate a central gutter and misroute the page as multi-column.
        projection = [0.18] * 100
        projection[40:60] = [float("nan"), float("inf"), "bad"] + [0.0] * 17
        self.assertEqual(measure_central_gutter(projection), 0.0)

    def test_gutter_projection_still_detects_valid_two_column_gap(self):
        projection = [0.18] * 100
        projection[40:60] = [0.0] * 20
        self.assertGreaterEqual(measure_central_gutter(projection), 0.72)

    def test_handwriting_is_not_claimed_from_heuristics(self):
        profile = classify_page_features({
            "width": 1200, "height": 1600, "contrast": 60,
            "ink_ratio": 0.02, "component_count": 40, "column_gutter": 0.1,
        })
        self.assertFalse(profile["handwriting_detected"])

    def test_sparse_decorative_pages_preserve_thin_strokes(self):
        profile = classify_page_features({
            "width": 1200, "height": 1600, "contrast": 60,
            "ink_ratio": 0.018, "component_count": 55, "column_gutter": 0.1,
        })
        self.assertTrue(profile["preserve_strokes"])
        self.assertTrue(strategy_preserves_strokes(profile["strategy"]))

    def test_dense_printed_pages_keep_threshold_recovery(self):
        profile = classify_page_features({
            "width": 1200, "height": 1600, "contrast": 72,
            "ink_ratio": 0.12, "component_count": 1200, "column_gutter": 0.2,
        })
        self.assertFalse(profile["preserve_strokes"])
        self.assertFalse(strategy_preserves_strokes(profile["strategy"]))

    def test_low_quality_pages_preserve_strokes_instead_of_binarizing(self):
        profile = classify_page_features({
            "width": 1000, "height": 1400, "contrast": 18,
            "ink_ratio": 0.08, "component_count": 400, "column_gutter": 0.1,
        })
        self.assertTrue(profile["preserve_strokes"])


if __name__ == "__main__":
    unittest.main()
