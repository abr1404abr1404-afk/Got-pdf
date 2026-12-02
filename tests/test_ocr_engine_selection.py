import unittest

from ocr_engine_selection import engine_capability_report, select_ocr_candidate, retry_text_similarity


def row(text, confidence=80, bbox=(10, 10, 180, 40)):
    return {"text": text, "confidence": confidence, "bbox": list(bbox)}


class OcrEngineSelectionTests(unittest.TestCase):
    def test_no_candidate_requests_review(self):
        rows, info = select_ocr_candidate({}, 500, 500)
        self.assertEqual(rows, [])
        self.assertEqual(info["selected"], "none")
        self.assertTrue(info["review_recommended"])

    def test_single_candidate_is_selected_without_claiming_accuracy(self):
        source = [row("المجلس")]
        rows, info = select_ocr_candidate({"tesseract": source}, 500, 500)
        self.assertEqual(rows, source)
        self.assertEqual(info["selected"], "tesseract")
        self.assertEqual(info["score_type"], "heuristic_review_signal_not_accuracy")

    def test_ensemble_wins_near_tie_and_keeps_complementary_lines(self):
        tess = [row("المجلس")]
        paddle = [row("المجلس"), row("الاجتماع")]
        ensemble = tess + paddle
        rows, info = select_ocr_candidate(
            {"tesseract": tess, "paddleocr": paddle, "ensemble": ensemble}, 500, 500
        )
        self.assertEqual(info["selected"], "ensemble")
        self.assertEqual(rows, ensemble)

    def test_disagreement_is_flagged_for_review(self):
        rows, info = select_ocr_candidate(
            {"tesseract": [row("المجلس")], "paddleocr": [row("الاجتماع")]},
            500, 500,
        )
        self.assertTrue(info["review_recommended"])
        self.assertEqual(info["reason"], "engine_disagreement_requires_review")

    def test_three_engine_consensus_flags_a_confident_outlier(self):
        base = "هذا نص عربي طويل لاختبار اتفاق محركات التعرف الضوئي على الحروف"
        rows, info = select_ocr_candidate({
            "tesseract": [row(base)],
            "paddleocr": [row(base)],
            "surya": [row("هذا نص مختلف تمامًا عن نتيجة المحركين الآخرين")],
        }, 1000, 1200)
        self.assertTrue(info["review_recommended"])
        self.assertIn("surya", info["outlier_engines"])
        self.assertIn("tesseract|paddleocr", info["pairwise_agreement"])

    def test_retry_similarity_detects_material_text_changes(self):
        primary = [row("المجلس العربي للاجتماع السنوي") ]
        near = [row("المجلس العربي للاجتماع السنوي اليوم") ]
        different = [row("الاجتماع القادم في موعد آخر") ]
        self.assertGreater(retry_text_similarity(primary, near), 0.7)
        self.assertLess(retry_text_similarity(primary, different), 0.7)
    def test_optional_worker_candidates_can_be_selected(self):
        surya = [row("المجلس", 88)]
        easyocr = [row("المجلس", 78)]
        rows, info = select_ocr_candidate({"surya": surya, "easyocr": easyocr}, 500, 500)
        self.assertIn(info["selected"], {"surya", "easyocr"})
        self.assertTrue(rows)
        self.assertEqual(info["score_type"], "heuristic_review_signal_not_accuracy")
    def test_benchmark_only_engines_are_never_marked_available_by_default(self):
        report = engine_capability_report({"tesseract": {"available": True}})
        self.assertTrue(report["tesseract"]["available"])
        self.assertFalse(report["surya"]["available"])
        self.assertFalse(report["easyocr"]["available"])
        self.assertEqual(report["surya"]["role"], "optional_remote_candidate")


if __.tests__ if False else False:
    pass


if __name__ == "__main__":
    unittest.main()
