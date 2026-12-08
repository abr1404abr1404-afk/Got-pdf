import unittest
import numpy as np
from optional_ocr_workers import normalize_worker_rows, run_optional_ocr_worker

class OptionalOcrWorkerTests(unittest.TestCase):
    def test_normalizes_arabic_and_clips_boxes(self):
        rows = normalize_worker_rows({"lines":[{"text":"المجلس","confidence":0.91,"bbox":[-5,2,140,50]},
            {"text":"bad","confidence":80,"bbox":[10,10,10,20]}]}, "surya", 100, 80)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["text"], "المجلس")
        self.assertEqual(rows[0]["bbox"], [0,2,100,50])
        self.assertEqual(rows[0]["engine"], "surya")
        self.assertEqual(rows[0]["confidence"], 91.0)

    def test_normalizes_fractional_and_percentage_confidence(self):
        rows = normalize_worker_rows({"lines":[
            {"text":"أ","confidence":0.7266,"bbox":[0,0,10,10]},
            {"text":"ب","confidence":72.66,"bbox":[10,0,20,10]},
            {"text":"ج","confidence":120,"bbox":[20,0,30,10]},
        ]}, "paddleocr", 40, 20)
        self.assertEqual([row["confidence"] for row in rows], [72.66,72.66,100.0])

    def test_normalizes_muharaf_line_worker_response(self):
        rows = normalize_worker_rows({"lines":[
            {"text":"هذا سطر بخط اليد","confidence":0.84,"bbox":[12,8,188,42]},
        ]}, "muharaf", 200, 60)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["engine"], "muharaf")
        self.assertEqual(rows[0]["confidence"], 84.0)
        self.assertEqual(rows[0]["bbox"], [12,8,188,42])

    def test_missing_confidence_is_not_converted_to_zero(self):
        from ocr_quality import assess_ocr_quality

        rows = normalize_worker_rows({"lines": [{
            "text": "هذا نص عربي من محرك لا يقدم درجة ثقة",
            "bbox": [10, 10, 500, 90],
        }]}, "nuqta", 600, 800)
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["confidence_available"])
        self.assertNotIn("confidence", rows[0])

        quality = assess_ocr_quality(rows, 600, 800)
        self.assertFalse(quality["metrics"]["confidence_available"])
        self.assertIsNone(quality["metrics"]["mean_confidence"])
        self.assertNotIn("low_recognition_confidence", quality["warnings"])

    def test_explicit_worker_confidence_is_preserved(self):
        rows = normalize_worker_rows({"lines": [{
            "text": "سطر بثقة", "confidence": 0.91,
            "bbox": [10, 10, 200, 50],
        }]}, "worker", 600, 800)
        self.assertEqual(rows[0]["confidence"], 91.0)
        self.assertTrue(rows[0]["confidence_available"])

    def test_rejects_malformed_payload(self):
        self.assertEqual(normalize_worker_rows({"result":[]}, "easyocr", 20, 20), [])

    def test_requires_https(self):
        rows, error = run_optional_ocr_worker(np.zeros((20,20,3),dtype=np.uint8),
            "ara", "http://localhost:8000", engine="surya")
        self.assertEqual(rows, [])
        self.assertEqual(error, "worker_url_must_use_https")

    def test_unconfigured_worker_is_safe_noop(self):
        rows, error = run_optional_ocr_worker(np.zeros((20,20,3),dtype=np.uint8),
            "ara", "", engine="easyocr")
        self.assertEqual(rows, [])
        self.assertEqual(error, "not_configured")

if __name__ == "__main__":
    unittest.main()
