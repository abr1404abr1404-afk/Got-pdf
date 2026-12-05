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


def detect_handwritten_lines(image: Image.Image) -> list[tuple[int, int, int, int]]:
    """Experimental horizontal-projection segmenter; it does not claim layout-grade detection."""
    gray = np.asarray(image.convert("L"))
    height, width = gray.shape
    if height < 8 or width < 8:
        return []
    # Adaptive binarization handles uneven page illumination without aggressive sharpening.
    binary = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 11
    )
    # Bridge small gaps between Arabic word components on the same baseline.
    kernel_width = max(3, min(width // 20, int(round(width * 0.018))))
    joined = cv2.morphologyEx(
        binary, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_width, 1))
    )
    row_ink = np.count_nonzero(joined, axis=1)
    active = row_ink >= max(2, int(round(width * 0.0007)))
    gap_tolerance = max(2, min(8, int(round(height * 0.0025))))
    bands: list[list[int]] = []
    start = None
    last = None
    for y, is_active in enumerate(active.tolist()):
        if is_active:
            if start is None:
                start = y
            last = y
        elif start is not None and last is not None and y - last > gap_tolerance:
            bands.append([start, last + 1])
            start = last = None
    if start is not None and last is not None:
        bands.append([start, last + 1])

    boxes = []
    min_band_height = max(7, int(round(height * 0.004)))
    margin_y = max(2, int(round(height * 0.004)))
    margin_x = max(3, int(round(width * 0.006)))
    for y0, y1 in bands:
        if y1 - y0 < min_band_height:
            continue
        region = joined[y0:y1, :]
        columns = np.flatnonzero(np.count_nonzero(region, axis=0) > 0)
        if columns.size == 0:
            continue
        x0 = max(0, int(columns[0]) - margin_x)
        x1 = min(width, int(columns[-1]) + 1 + margin_x)
        top = max(0, y0 - margin_y)
        bottom = min(height, y1 + margin_y)
        if x1 - x0 >= 8 and bottom - top >= 8:
            boxes.append((x0, top, x1, bottom))
    return boxes[:MAX_LINES]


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
        boxes = detect_handwritten_lines(image)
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
