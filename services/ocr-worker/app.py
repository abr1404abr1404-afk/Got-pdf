from __future__ import annotations
import hmac
import html
from html.parser import HTMLParser
import io
import os
import threading
from typing import Any

import numpy as np
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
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
        elif ENGINE == "paddleocr":
            from paddleocr import PaddleOCR
            _model = PaddleOCR(
                ocr_version="PP-OCRv5", lang="ar", device="cpu",
                enable_mkldnn=False, cpu_threads=2,
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
            )
        elif ENGINE == "surya":
            # Surya 2.x delegates inference to a separately hosted vLLM/llama.cpp backend.
            if not os.getenv("SURYA_INFERENCE_URL", "").strip():
                raise RuntimeError("SURYA_INFERENCE_URL must point to a running Surya inference backend")
            from surya import SuryaInferenceManager, RecognitionPredictor
            manager = SuryaInferenceManager()
            _model = (manager, RecognitionPredictor(manager))
        else:
            raise RuntimeError("OCR_ENGINE must be paddleocr, easyocr, or surya")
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

class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        if data and data.strip():
            self.parts.append(data.strip())


def _plain_text(value: str) -> str:
    parser = _TextExtractor()
    try:
        parser.feed(html.unescape(value))
        parser.close()
        return " ".join(parser.parts)
    except Exception:
        return html.unescape(value)


def _paddleocr(image: Image.Image, model) -> list[dict]:
    """Convert PaddleOCR PP-OCRv5 prediction objects to the worker line contract."""
    predictions = model.predict(np.asarray(image.convert("RGB")))
    rows = []
    for prediction in predictions or []:
        payload = getattr(prediction, "json", None)
        if callable(payload):
            payload = payload()
        if not isinstance(payload, dict):
            continue
        data = payload.get("res", payload)
        if not isinstance(data, dict):
            continue
        texts = data.get("rec_texts") or []
        boxes = data.get("rec_boxes") or data.get("rec_polys") or []
        scores = data.get("rec_scores") or []
        for index, raw_text in enumerate(texts):
            text = str(raw_text or "").strip()
            if not text:
                continue
            raw_box = boxes[index] if index < len(boxes) else []
            try:
                coords = np.asarray(raw_box, dtype=float).reshape(-1).tolist()
                if len(coords) >= 8:
                    points = [[coords[i], coords[i + 1]] for i in range(0, 8, 2)]
                    box = _bbox(points, image.width, image.height)
                elif len(coords) >= 4:
                    x0, y0, x1, y1 = coords[:4]
                    box = _bbox([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], image.width, image.height)
                else:
                    box = None
                confidence = float(scores[index]) if index < len(scores) else 0.0
                if confidence <= 1.0:
                    confidence *= 100.0
            except (TypeError, ValueError, OverflowError):
                continue
            if box:
                rows.append({
                    "text": text,
                    "confidence": round(max(0.0, min(100.0, confidence)), 2),
                    "bbox": box,
                })
    return rows


def _surya(image: Image.Image, model) -> list[dict]:
    _, recognition_predictor = model
    predictions = recognition_predictor([image.convert("RGB")])
    if not predictions:
        return []
    blocks = getattr(predictions[0], "blocks", []) or []
    rows = []
    for block in blocks:
        label = str(getattr(block, "label", "Text") or "Text").lower()
        if label in {"picture", "figure", "diagram", "image"}:
            continue
        raw_text = getattr(block, "text", None) or getattr(block, "html", "")
        text = _plain_text(str(raw_text or "")).strip()
        polygon = getattr(block, "polygon", None)
        box_value = polygon if polygon else getattr(block, "bbox", None)
        if box_value and len(box_value) == 4 and not isinstance(box_value[0], (list, tuple)):
            x0, y0, x1, y1 = box_value
            box = _bbox([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], image.width, image.height)
        else:
            box = _bbox(box_value, image.width, image.height) if box_value else None
        confidence = getattr(block, "confidence", 0.0)
        try:
            confidence = float(confidence) * 100 if float(confidence) <= 1 else float(confidence)
        except (TypeError, ValueError):
            confidence = 0.0
        if box and text:
            rows.append({"text": text, "confidence": round(max(0, min(100, confidence)), 2), "bbox": box})
    return rows


@app.get("/api/health")
def health():
    return {"ok": True, "engine": ENGINE, "model_loaded": _model is not None,
            "authenticated": bool(API_KEY)}

@app.post("/api/ocr/image")
async def ocr_image(file: UploadFile = File(...), language: str = Form("ara+eng"), engine: str | None = Form(default=None), authorization: str | None = Header(default=None)):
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
        with Image.open(io.BytesIO(content)) as source:
            if source.width * source.height > MAX_PIXELS:
                raise HTTPException(413, "Image dimensions exceed worker limit")
            image = source.convert("RGB")
            image.load()
    except (UnidentifiedImageError, OSError, ValueError):
        raise HTTPException(400, "Unsupported or invalid image")
    if not _semaphore.acquire(blocking=False):
        raise HTTPException(429, "OCR worker is busy; retry later")
    try:
        model = _load_model()
        if ENGINE == "easyocr":
            rows = _easyocr(image, model)
        elif ENGINE == "paddleocr":
            rows = _paddleocr(image, model)
        else:
            rows = _surya(image, model)
        return {"engine": ENGINE, "lines": rows}
    except Exception as exc:
        raise HTTPException(503, f"OCR model unavailable: {type(exc).__name__}")
    finally:
        _semaphore.release()
