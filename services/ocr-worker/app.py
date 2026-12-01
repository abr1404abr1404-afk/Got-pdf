from __future__ import annotations
import hmac
import io
import os
import threading
from typing import Any

import numpy as np
from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError

ENGINE = os.getenv("OCR_ENGINE", "easyocr").strip().lower()
API_KEY = os.getenv("OCR_WORKER_API_KEY", "").strip()
MAX_UPLOAD_BYTES = min(20_000_000, max(1_000_000, int(os.getenv("OCR_WORKER_MAX_BYTES", "12000000"))))
MAX_PIXELS = min(24_000_000, max(1_000_000, int(os.getenv("OCR_WORKER_MAX_PIXELS", "18000000"))))
MAX_CONCURRENCY = min(2, max(1, int(os.getenv("OCR_WORKER_CONCURRENCY", "1"))))
app = FastAPI(title=f"Got-pdf {ENGINE} OCR worker", version="1.0.0")
_lock = threading.Lock()
_semaphore = threading.BoundedSemaphore(MAX_CONCURRENCY)
_model: Any = None

def _load_model():
    global _model
    with _lock:
        if _model is not None:
            return _model
        if ENGINE == "easyocr":
            import easyocr
            _model = easyocr.Reader(["ar", "en"], gpu=os.getenv("OCR_GPU", "false").lower() == "true")
        elif ENGINE == "surya":
            from surya.detection import DetectionPredictor
            from surya.recognition import RecognitionPredictor
            _model = (DetectionPredictor(), RecognitionPredictor())
        else:
            raise RuntimeError("OCR_ENGINE must be easyocr or surya")
        return _model

def _bbox(points, width: int, height: int) -> list[int] | None:
    try:
        xs = [float(p[0]) for p in points]
        ys = [float(p[1]) for p in points]
        x0, x1 = max(0, int(min(xs))), min(width, int(max(xs)))
        y0, y1 = max(0, int(min(ys))), min(height, int(max(ys)))
        if x1 <= x0 or y1 <= y0:
            return None
        return [x0, y0, x1, y1]
    except (TypeError, ValueError, IndexError):
        return None

def _easyocr(image: Image.Image, model) -> list[dict]:
    raw = model.readtext(np.asarray(image.convert("RGB")), detail=1, paragraph=False)
    rows = []
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) < 3:
            continue
        box = _bbox(item[0], image.width, image.height)
        text = str(item[1] or "").strip()
        if box and text:
            rows.append({"text": text, "confidence": round(float(item[2]) * 100, 2), "bbox": box})
    return rows

def _surya(image: Image.Image, model) -> list[dict]:
    detection_predictor, recognition_predictor = model
    predictions = recognition_predictor([image.convert("RGB")], task_names=["ocr_with_boxes"], det_predictor=detection_predictor)
    if not predictions:
        return []
    prediction = predictions[0]
    lines = getattr(prediction, "text_lines", []) or []
    rows = []
    for line in lines:
        text = str(getattr(line, "text", "") or "").strip()
        polygon = getattr(line, "polygon", None)
        box = _bbox(polygon, image.width, image.height) if polygon else None
        confidence = getattr(line, "confidence", 0.0)
        if box and text:
            try:
                confidence = float(confidence) * 100 if float(confidence) <= 1 else float(confidence)
            except (TypeError, ValueError):
                confidence = 0.0
            rows.append({"text": text, "confidence": round(max(0, min(100, confidence)), 2), "bbox": box})
    return rows

@app.get("/api/health")
def health():
    return {"ok": True, "engine": ENGINE, "model_loaded": _model is not None}

@app.post("/api/ocr/image")
async def ocr_image(file: UploadFile = File(...), language: str = "ara+eng", engine: str | None = None, authorization: str | None = Header(default=None)):
    if not API_KEY:
        raise HTTPException(503, "OCR worker authentication is not configured")
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(supplied, API_KEY):
        raise HTTPException(401, "Invalid worker credentials")
    if engine and engine.lower() != ENGINE:
        raise HTTPException(400, "Requested engine does not match this worker")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Image exceeds worker upload limit")
    try:
        image = Image.open(io.BytesIO(content)).convert("RGB")
        image.load()
    except (UnidentifiedImageError, OSError, ValueError):
        raise HTTPException(400, "Unsupported or invalid image")
    if image.width * image.height > MAX_PIXELS:
        raise HTTPException(413, "Image dimensions exceed worker limit")
    if not _semaphore.acquire(blocking=False):
        raise HTTPException(429, "OCR worker is busy; retry later")
    try:
        model = _load_model()
        rows = _easyocr(image, model) if ENGINE == "easyocr" else _surya(image, model)
        return {"engine": ENGINE, "lines": rows}
    except Exception as exc:
        raise HTTPException(503, f"OCR model unavailable: {type(exc).__name__}")
    finally:
        _semaphore.release()
