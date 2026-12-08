"""Optional Arabic-first Nuqta OCR worker.

Deploy separately from the lightweight PDF API on a machine with enough RAM/CPU
(or a GPU). The Got-pdf API calls this worker using the optional OCR worker
contract: POST /api/ocr/image -> {"lines":[{"text":...,"bbox":[x0,y0,x1,y1]}]}.
"""
from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from PIL import Image, ImageOps

MAX_UPLOAD_BYTES = min(20 * 1024 * 1024, max(1024, int(os.getenv("NUQTA_MAX_UPLOAD_BYTES", str(12 * 1024 * 1024)))))
MAX_IMAGE_PIXELS = min(20_000_000, max(100_000, int(os.getenv("NUQTA_MAX_IMAGE_PIXELS", "12000000"))))
MODEL_NAME = os.getenv("NUQTA_MODEL", "nuqta-0.8b").strip()
WORKER_API_KEY = os.getenv("NUQTA_WORKER_API_KEY", "").strip()

app = FastAPI(title="Got-pdf Arabic Nuqta OCR worker", version="1.0.0")
_model: Any = None
_model_lock = threading.Lock()


def _get_model():
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                from nuqta import OCR
                _model = OCR(MODEL_NAME)
    return _model


def _read_lines(result: Any) -> list[dict]:
    pages = result.get("pages", []) if isinstance(result, dict) else getattr(result, "pages", [])
    output = []
    for page in pages or []:
        lines = page.get("lines", []) if isinstance(page, dict) else getattr(page, "lines", [])
        for line in lines or []:
            if isinstance(line, dict):
                text, bbox = line.get("text", ""), line.get("bbox")
            else:
                text, bbox = getattr(line, "text", ""), getattr(line, "bbox", None)
            text = str(text or "").strip()
            if not text or bbox is None or len(bbox) != 4:
                continue
            try:
                x0, y0, x1, y1 = (int(round(float(value))) for value in bbox)
            except (TypeError, ValueError, OverflowError):
                continue
            if x1 > x0 and y1 > y0:
                output.append({"text": text, "bbox": [x0, y0, x1, y1]})
    return output


@app.get("/api/health")
def health():
    return {"ok": True, "engine": "nuqta", "model": MODEL_NAME, "model_loaded": _model is not None}


@app.post("/api/ocr/image")
async def recognize_image(file: UploadFile = File(...), language: str = "ara",
                          authorization: str | None = Header(default=None)):
    if not WORKER_API_KEY:
        raise HTTPException(503, "NUQTA_WORKER_API_KEY is not configured")
    if authorization != "Bearer " + WORKER_API_KEY:
        raise HTTPException(401, "Invalid worker credentials")
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if not raw or len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Image is empty or exceeds the upload limit")
    try:
        import io
        with Image.open(io.BytesIO(raw)) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
            width, height = image.size
            if width * height > MAX_IMAGE_PIXELS:
                raise HTTPException(413, "Image dimensions exceed the processing limit")
            with tempfile.TemporaryDirectory(prefix="gotpdf-nuqta-") as directory:
                image_path = Path(directory) / "page.png"
                image.save(image_path, format="PNG")
                model = _get_model()
                try:
                    from nuqta import read_lines
                    result = read_lines(model, [str(image_path)])[0]
                    rows = _read_lines(result)
                except (ImportError, AttributeError, NotImplementedError):
                    rows = []
                if not rows:
                    result = model.read(str(image_path), mode="as-written")
                    # Some Nuqta builds include line geometry in the full-page
                    # response even when the optional layout helper is absent.
                    rows = _read_lines(result)
                    if not rows:
                        text = result.get("text", "") if isinstance(result, dict) else getattr(result, "text", "")
                        text = str(text or "").strip()
                        if text:
                            rows = [{"text": text, "bbox": [0, 0, width, height]}]
        return {"engine": "nuqta", "model": MODEL_NAME, "lines": rows}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, "Nuqta OCR failed: " + str(exc)[:240]) from exc
