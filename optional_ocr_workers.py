"""Clients for independently hosted optional OCR engines."""
from __future__ import annotations
from typing import Any
import cv2
import httpx
import numpy as np

def _normalize_confidence(value: Any) -> float:
    """Normalize common OCR confidence conventions (0..1 or 0..100) to percent."""
    confidence = float(value)
    if 0.0 <= confidence <= 1.0:
        confidence *= 100.0
    return max(0.0, min(100.0, confidence))

def normalize_worker_rows(payload: Any, engine: str, width: int, height: int) -> list[dict]:
    if not isinstance(payload, dict) or not isinstance(payload.get("lines"), list):
        return []
    rows = []
    for item in payload["lines"][:5000]:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        box = item.get("bbox")
        try:
            if not text or not isinstance(box, (list, tuple)) or len(box) != 4:
                continue
            x0, y0, x1, y1 = (int(round(float(v))) for v in box)
            raw_confidence = item.get("confidence")
            confidence = _normalize_confidence(raw_confidence) if raw_confidence is not None else None
        except (TypeError, ValueError, OverflowError):
            continue
        x0, x1 = max(0, min(width, x0)), max(0, min(width, x1))
        y0, y1 = max(0, min(height, y0)), max(0, min(height, y1))
        if x1 <= x0 or y1 <= y0:
            continue
        row = {
            "text": text,
            "bbox": [x0, y0, x1, y1],
            "engine": engine,
            "confidence_available": confidence is not None,
        }
        if confidence is not None:
            row["confidence"] = confidence
        rows.append(row)
    return rows

def run_optional_ocr_worker(image: np.ndarray, language: str, base_url: str, api_key: str = "", engine: str = "optional", timeout_seconds: int = 45) -> tuple[list[dict], str | None]:
    url = str(base_url or "").strip().rstrip("/")
    if not url:
        return [], "not_configured"
    if not url.startswith("https://"):
        return [], "worker_url_must_use_https"
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        return [], "image_encode_failed"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    timeout = httpx.Timeout(float(timeout_seconds), connect=min(8.0, float(timeout_seconds)))
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            response = client.post(url + "/api/ocr/image", files={"file": ("page.png", encoded.tobytes(), "image/png")}, data={"language": language, "engine": engine}, headers=headers)
            response.raise_for_status()
            payload = response.json()
        rows = normalize_worker_rows(payload, engine, image.shape[1], image.shape[0])
        return rows, None if rows else "worker_returned_no_valid_text"
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        return [], f"{engine}_worker_unavailable: {str(exc)[:240]}"
