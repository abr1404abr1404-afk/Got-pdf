import io
import os
import sys
from pathlib import Path

os.environ.setdefault("PADDLE_WORKER_API_KEY", "ci-test-secret")
sys.path.insert(0, str(Path(__file__).resolve().parent / "paddle-worker"))

from fastapi.testclient import TestClient
import app as worker


client = TestClient(worker.app)
AUTH = {"Authorization": "Bearer ci-test-secret"}


def test_health_reports_lazy_model_state():
    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["model_loaded"] is (worker._model is not None)
    assert payload["model_status"] in {"cold", "loading", "ready", "error"}
    assert payload["api_key_configured"] is True


def test_warmup_requires_bearer_authentication():
    assert client.post("/api/warmup").status_code == 401


def test_warmup_loads_and_reports_ready_model(monkeypatch):
    def fake_get_model():
        worker._model = object()
        worker._model_status = "ready"
        worker._model_error = None
        worker._model_loaded_at = "2026-01-01T00:00:00+00:00"
        return worker._model

    monkeypatch.setattr(worker, "_get_model", fake_get_model)
    response = client.post("/api/warmup", headers=AUTH)
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["model_loaded"] is True
    assert payload["model_status"] == "ready"
    assert payload["warmup_seconds"] >= 0


def test_image_ocr_route_requires_authentication():
    from PIL import Image
    image = io.BytesIO()
    Image.new("RGB", (24, 24), "white").save(image, format="PNG")
    response = client.post(
        "/api/ocr/image",
        files={"file": ("sample.png", image.getvalue(), "image/png")},
        data={"language": "ara"},
    )
    assert response.status_code == 401


def test_image_ocr_route_returns_worker_contract(monkeypatch):
    from PIL import Image
    monkeypatch.setattr(worker, "_recognize", lambda _image: [{
        "text": "اختبار عربي", "confidence": 98.5,
        "bbox": [1, 2, 20, 12], "engine": "paddleocr-pp-ocrv5-ar",
    }])
    image = io.BytesIO()
    Image.new("RGB", (24, 24), "white").save(image, format="PNG")
    response = client.post(
        "/api/ocr/image",
        headers=AUTH,
        files={"file": ("sample.png", image.getvalue(), "image/png")},
        data={"language": "ara"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["engine"] == "PaddleOCR PP-OCRv5 Arabic"
    assert payload["image_width"] == 24
    assert payload["lines"][0]["text"] == "اختبار عربي"
