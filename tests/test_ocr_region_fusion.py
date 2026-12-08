import unittest

from ocr_region_fusion import fuse_ocr_regions


def row(text, engine, confidence=80, bbox=(10, 10, 180, 40), words=None):
    value = {"text": text, "engine": engine, "confidence": confidence, "bbox": list(bbox)}
    if words is not None:
        value["words"] = words
    return value


class OcrRegionFusionTests(unittest.TestCase):
    def test_keeps_complementary_lines_from_different_engines(self):
        fused, info = fuse_ocr_regions({
            "tesseract": [row("المجلس", "tesseract", bbox=(10, 10, 120, 35))],
            "paddleocr": [
                row("الاجتماع", "paddleocr", bbox=(10, 55, 130, 80)),
                row("المجلس", "paddleocr", bbox=(11, 11, 121, 36)),
            ],
        })
        self.assertEqual(len(fused), 2)
        self.assertEqual({item["text"] for item in fused}, {"المجلس", "الاجتماع"})
        self.assertEqual(info["unique_lines_preserved"], 1)

    def test_overlapping_agreement_collapses_and_keeps_word_geometry(self):
        words = [{"text": "المجلس", "bbox": [12, 12, 90, 32]}]
        fused, info = fuse_ocr_regions({
            "tesseract": [row("المجلس", "tesseract", 82, (10, 10, 120, 40))],
            "paddleocr": [row("المجلس", "paddleocr", 0.94, (11, 10, 121, 40), words)],
        })
        self.assertEqual(len(fused), 1)
        self.assertEqual(fused[0]["text"], "المجلس")
        self.assertEqual(fused[0]["confidence"], 94.0)
        self.assertEqual(fused[0]["words"], words)
        self.assertEqual(set(fused[0]["ocr_engines"]), {"tesseract", "paddleocr"})
        self.assertEqual(info["output_regions"], 1)

    def test_conflicting_readings_are_flagged_not_silently_discarded(self):
        fused, info = fuse_ocr_regions({
            "tesseract": [row("المجلس", "tesseract", 75)],
            "paddleocr": [row("المجالس", "paddleocr", 0.76, (11, 10, 181, 40))],
        })
        self.assertEqual(len(fused), 1)
        self.assertTrue(fused[0]["ocr_review_required"])
        self.assertTrue(fused[0]["ocr_alternatives"])
        self.assertEqual(info["conflicting_regions"], 1)

    def test_positive_corroboration_requires_matching_text_from_distinct_engines(self):
        _, agreed = fuse_ocr_regions({
            "tesseract": [row("نص عربي واضح", "tesseract")],
            "paddleocr": [row("نص عربي واضح", "paddleocr", bbox=(11, 10, 181, 40))],
        })
        _, disagreed = fuse_ocr_regions({
            "tesseract": [row("قراءة أولى", "tesseract")],
            "paddleocr": [row("قراءة مختلفة تماماً", "paddleocr", bbox=(11, 10, 181, 40))],
        })
        self.assertEqual(agreed["corroborated_regions"], 1)
        self.assertEqual(disagreed["corroborated_regions"], 0)
        self.assertEqual(disagreed["conflicting_regions"], 1)

    def test_different_vertical_lines_are_not_merged(self):
        fused, _ = fuse_ocr_regions({
            "tesseract": [
                row("السطر الأول", "tesseract", bbox=(10, 10, 180, 40)),
                row("السطر الثاني", "tesseract", bbox=(10, 60, 180, 90)),
            ],
        })
        self.assertEqual(len(fused), 2)

    def test_confidence_free_nuqta_rows_get_neutral_fusion_weight(self):
        fused, _ = fuse_ocr_regions({
            "nuqta": [{
                "text": "قراءة عربية من محرك متخصص",
                "engine": "nuqta",
                "confidence_available": False,
                "bbox": [10, 10, 250, 45],
            }],
        })
        self.assertEqual(len(fused), 1)
        self.assertEqual(fused[0]["confidence"], 70.0)
        self.assertEqual(fused[0]["engine"], "nuqta")

    def test_candidates_without_geometry_are_preserved(self):
        fused, info = fuse_ocr_regions({
            "tesseract": [{"text": "نص بلا إحداثيات", "confidence": 80}],
            "paddleocr": [row("نص محدد", "paddleocr")],
        })
        self.assertEqual({item["text"] for item in fused}, {"نص بلا إحداثيات", "نص محدد"})
        self.assertEqual(info["unlocated_candidates_preserved"], 1)

    def test_same_text_in_separate_columns_is_not_merged(self):
        fused, _ = fuse_ocr_regions({
            "tesseract": [row("رقم", "tesseract", bbox=(10, 10, 60, 35))],
            "paddleocr": [row("رقم", "paddleocr", bbox=(350, 10, 400, 35))],
        })
        self.assertEqual(len(fused), 2)

    def test_quality_retry_keeps_all_specialist_candidates(self):
        fused, info = fuse_ocr_regions({
            "tesseract": [row("العنوان", "tesseract", bbox=(10, 10, 150, 35))],
            "paddleocr": [row("سطر من بادل", "paddleocr", bbox=(10, 55, 160, 80))],
            "surya": [row("سطر من سوريا", "surya", bbox=(10, 100, 170, 125))],
            "tesseract_retry": [row("العنوان", "tesseract_retry", bbox=(11, 10, 151, 35))],
        })
        self.assertEqual(len(fused), 3)
        self.assertEqual(
            {item["text"] for item in fused},
            {"العنوان", "سطر من بادل", "سطر من سوريا"},
        )
        self.assertEqual(info["input_lines"], 4)
        self.assertEqual(info["output_regions"], 3)

    def test_retry_of_same_engine_is_not_positive_cross_engine_corroboration(self):
        _, info = fuse_ocr_regions({
            "tesseract": [row("نص عربي متطابق", "tesseract")],
            "tesseract_retry": [
                row("نص عربي متطابق", "tesseract_retry", bbox=(11, 10, 181, 40))
            ],
        })
        self.assertEqual(info["corroborated_regions"], 0)


if __name__ == "__main__":
    unittest.main()

