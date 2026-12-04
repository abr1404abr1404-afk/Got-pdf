import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from PIL import Image
import app

class FakeEasyReader:
    def readtext(self, image, detail=1, paragraph=False):
        return [([[1, 2], [40, 2], [40, 18], [1, 18]], "المجلس", 0.93)]

class FakePaddleOCR:
    def predict(self, image):
        payload = {"res": {
            "rec_texts": ["المجلس"],
            "rec_boxes": [[1, 2, 40, 18]],
            "rec_scores": [0.91],
        }}
        return [SimpleNamespace(json=payload)]

class FakeSuryaPredictor:
    def __call__(self, images):
        block = SimpleNamespace(label="Text", html="<div>المجلس</div>", polygon=[[2, 3], [80, 3], [80, 25], [2, 25]], bbox=[2, 3, 80, 25], confidence=0.91)
        return [SimpleNamespace(blocks=[block])]

class WorkerServiceTests(unittest.TestCase):
    def test_worker_rejects_missing_and_wrong_bearer_credentials(self):
        image = io.BytesIO()
        Image.new("RGB", (12, 12), "white").save(image, format="PNG")
        payload = {"file": ("page.png", image.getvalue(), "image/png")}
        with patch.object(app, "API_KEY", "worker-test-secret"):
            client = TestClient(app.app)
            self.assertEqual(client.post("/api/ocr/image", files=payload).status_code, 401)
            self.assertEqual(
                client.post(
                    "/api/ocr/image", files=payload,
                    headers={"Authorization": "Bearer incorrect"},
                ).status_code,
                401,
            )

    def test_worker_health_reports_engine_and_auth_configuration(self):
        with patch.object(app, "ENGINE", "paddleocr"), patch.object(app, "API_KEY", "worker-test-secret"):
            response = TestClient(app.app).get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["engine"], "paddleocr")
        self.assertTrue(response.json()["authenticated"])
        self.assertFalse(response.json()["model_loaded"])

    def test_easyocr_output_matches_gotpdf_contract(self):
        rows = app._easyocr(Image.new("RGB", (100, 40), "white"), FakeEasyReader())
        self.assertEqual(rows[0]["text"], "المجلس")
        self.assertEqual(rows[0]["bbox"], [1, 2, 40, 18])
        self.assertAlmostEqual(rows[0]["confidence"], 93.0)

    def test_paddleocr_ppocrv5_output_matches_gotpdf_contract(self):
        rows = app._paddleocr(Image.new("RGB", (100, 40), "white"), FakePaddleOCR())
        self.assertEqual(rows[0]["text"], "المجلس")
        self.assertEqual(rows[0]["bbox"], [1, 2, 40, 18])
        self.assertAlmostEqual(rows[0]["confidence"], 91.0)

    def test_surya_v2_blocks_become_plain_text_rows(self):
        rows = app._surya(Image.new("RGB", (100, 40), "white"), (object(), FakeSuryaPredictor()))
        self.assertEqual(rows[0]["text"], "المجلس")
        self.assertEqual(rows[0]["bbox"], [2, 3, 80, 25])
        self.assertAlmostEqual(rows[0]["confidence"], 91.0)

    def test_surya_skips_non_text_visual_blocks(self):
        predictor = lambda images: [SimpleNamespace(blocks=[SimpleNamespace(label="Picture", html="<div>caption</div>", polygon=[[1,1],[20,1],[20,20],[1,20]], confidence=.9)])]
        rows = app._surya(Image.new("RGB", (40, 40), "white"), (object(), predictor))
        self.assertEqual(rows, [])

    def test_html_is_converted_to_plain_text(self):
        self.assertEqual(app._plain_text("<p>المجلس</p><p>الثاني</p>"), "المجلس الثاني")

    def test_bbox_is_clipped_to_image(self):
        self.assertEqual(app._bbox([[-5, -5], [110, -5], [110, 60], [-5, 60]], 100, 50), [0, 0, 100, 50])

if __name__ == "__main__":
    unittest.main()
