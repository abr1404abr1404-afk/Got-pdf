from __future__ import annotations

import hmac
import io
import os
import sys
import threading
from typing import Any

import cv2
import numpy as np
import torch
from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from huggingface_hub import snapshot_download
from PIL import Image, UnidentifiedImageError

MODEL_ID = os.getenv("MUHARAF_MODEL_ID", "sdkv2/muharaf-arabic-ocr").strip()
API_KEY = os.getenv("OCR_WORKER_API_KEY", "").strip()
MAX_UPLOAD_BYTES = min(20_000_000, max(1_000_000, int(os.getenv("OCR_WORKER_MAX_BYTES", "12000000"))))
MAX_PIXELS = min(24_000_000, max(1_000_000, int(os.getenv("OCR_WORKER_MAX_PIXELS", "18000000"))))
MAX_LINES = min(250, max(1, int(os.getenv("MUHARAF_MAX_LINES", "120"))))
MAX_CONCURRENCY = min(2, max(1, int(os.getenv("OCR_WORKER_CONCURRENCY", "1"))))
torch.set_num_threads(min(2, max(1, int(os.getenv("TORCH_NUM_THREADS", "2")))))

app = FastAPI(title="Got-pdf Muharaf Arabic handwriting worker", version="0.1.0-experimental")
_model_lock = threading.Lock()
_semaphore = threading.BoundedSemaphore(MAX_CONCURRENCY)
_model: Any = None
_charset: Any = None
_model_error: str | None = None


def _load_model():
    global _model, _charset, _model_error
    with _model_lock:
        if _model is not None:
            return _model, _charset
        try:
            local = snapshot_download(
                repo_id=MODEL_ID,
                allow_patterns=[
                    "submission_code/*.py",
                    "models/ctc_backbone/model.pt",
                    "models/ctc_backbone/config.json",
                ],
            )
            if local not in sys.path:
                sys.path.insert(0, local)
            from submission_code.torch_models import load_ctc_backbone
            model, charset, _ = load_ctc_backbone(os.path.join(local, "models/ctc_backbone/model.pt"))
            model.eval()
            _model, _charset = model, charset
            _model_error = None
            return _model, _charset
        except Exception as exc:
            _model_error = type(exc).__name__
            raise


from line_segmentation import detect_handwritten_lines
def _recognise(model, charset, crop: Image.Image) -> str:
    from submission_code.torch_models import recognise_line
    with torch.inference_mode():
        result = recognise_line(model, charset, crop.convert("L"))
    if isinstance(result, (tuple, list)):
        result = result[0] if result else ""
    return " ".join(str(result or "").split())


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "engine": "muharaf",
        "model_loaded": _model is not None,
        "authenticated": bool(API_KEY),
        "line_detector": "opencv_horizontal_projection_experimental",
        "model_error": _model_error,
    }


@app.post("/api/ocr/image")
async def ocr_image(file: UploadFile = File(...), authorization: str | None = Header(default=None)):
    if not API_KEY:
        raise HTTPException(503, "OCR worker authentication is not configured")
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(supplied, API_KEY):
        raise HTTPException(401, "Invalid worker credentials")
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
        boxes = detect_handwritten_lines(image, max_lines=MAX_LINES)
        if not boxes:
            return {"engine": "muharaf", "lines": [], "diagnostics": {"line_count": 0, "detector": "opencv_horizontal_projection_experimental"}}
        model, charset = _load_model()
        rows = []
        for x0, y0, x1, y1 in boxes:
            crop = image.crop((x0, y0, x1, y1))
            text = _recognise(model, charset, crop)
            if text:
                # Muharaf's public helper exposes text only; confidence is deliberately 0
                # rather than fabricating a probability from an uncalibrated score.
                rows.append({"text": text, "confidence": 0.0, "bbox": [x0, y0, x1, y1]})
        return {
            "engine": "muharaf",
            "lines": rows,
            "diagnostics": {
                "line_count": len(boxes),
                "recognised_line_count": len(rows),
                "detector": "opencv_horizontal_projection_experimental",
                "recognizer": "sdkv2/muharaf-arabic-ocr_backbone_greedy",
                "confidence_calibrated": False,
            },
        }
    except Exception as exc:
        raise HTTPException(503, f"Muharaf OCR unavailable: {type(exc).__name__}")
    finally:
        _semaphore.release()
