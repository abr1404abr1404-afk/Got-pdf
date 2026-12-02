import unittest

import numpy as np

from tools.ocr_preprocessing_benchmark import build_variants, extract_surya_lines, extract_nuqta_text, extract_nuqta_lines, summarize, recommend_category_winners


class FakeOCR:
    @staticmethod
    def _preprocess(image):
        return image.copy()


class OCRPreprocessingBenchmarkTests(unittest.TestCase):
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

    def test_nuqta_text_adapter_accepts_dict_and_result_objects(self):
        class Result:
            text = "  المجلس العربي  "

        self.assertEqual(extract_nuqta_text({"text": " نص عربي "}), "نص عربي")
        self.assertEqual(extract_nuqta_text(Result()), "المجلس العربي")
        self.assertEqual(extract_nuqta_text({"text": ""}), "")
    def test_nuqta_line_adapter_preserves_text_and_original_boxes(self):
        class Line:
            text = "السطر العربي"
            bbox = [10.4, 20.6, 300.2, 55.8]

        class Page:
            lines = [Line()]

        class Result:
            pages = [Page()]

        rows = extract_nuqta_lines(Result())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["text"], "السطر العربي")
        self.assertEqual(rows[0]["bbox"], [10, 21, 300, 56])
        self.assertFalse(rows[0]["confidence_available"])
        self.assertEqual(rows[0]["engine"], "nuqta-lines")

    def test_nuqta_line_adapter_ignores_missing_boxes_and_empty_lines(self):
        result = {"pages": [{"lines": [
            {"text": "بدون صندوق", "bbox": None},
            {"text": "", "bbox": [1, 2, 3, 4]},
            {"text": "صحيح", "bbox": [1, 2, 3, 4]},
        ]}]}
        rows = extract_nuqta_lines(result)
        self.assertEqual([row["text"] for row in rows], ["صحيح"])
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
