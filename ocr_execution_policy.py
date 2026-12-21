"""Execution policy for keeping document OCR on the local free backend by default."""
from __future__ import annotations

import os


def _as_bool(value: object, default: bool = False) -> bool:
    if value is None:
        return default
    normalized = str(value).strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off", ""}:
        return False
    return default


def local_ocr_only_enabled(value: object | None = None) -> bool:
    """Default to local-only; remote OCR requires an explicit environment opt-out."""
    raw = os.getenv("OCR_LOCAL_ONLY") if value is None else value
    return _as_bool(raw, default=True)
