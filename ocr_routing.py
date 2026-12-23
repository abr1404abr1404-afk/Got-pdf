"""Conservative per-page OCR routing based on measurable page characteristics.

This module deliberately avoids claiming handwriting recognition from visual
heuristics. It selects a bounded OCR strategy; engine quality is still measured
by the benchmark suite and human review.
"""
from __future__ import annotations

import math
from typing import Any, Iterable


def _finite_float(value: Any, default: float = 0.0) -> float:
    """Convert untrusted feature values without allowing NaN/inf into routing."""
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def _bounded_float(value: Any, lower: float, upper: float, default: float = 0.0) -> float:
    return max(lower, min(upper, _finite_float(value, default)))


def _nonnegative_int(value: Any, default: int = 0) -> int:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(number):
        return default
    return max(0, int(number))


def measure_central_gutter(
    projection: Iterable[float],
    center_start: float = 0.35,
    center_end: float = 0.65,
    window_fraction: float = 0.04,
) -> float:
    """Measure a sustained low-ink central band, not a single whitespace gap."""
    # A malformed projection cannot safely establish a whitespace gutter.
    # Fail closed instead of converting invalid samples to zero ink, which could
    # fabricate a two-column layout and change OCR segmentation.
    raw_values = list(projection)
    values = [_finite_float(value, default=float("nan")) for value in raw_values]
    if any(not math.isfinite(value) for value in values):
        return 0.0
    values = [max(0.0, min(1.0, value)) for value in values]
    if len(values) < 12:
        return 0.0
    start = max(0, min(len(values), int(len(values) * center_start)))
    end = max(start, min(len(values), int(len(values) * center_end)))
    center = values[start:end]
    window = max(3, int(round(len(values) * window_fraction)))
    if len(center) < window:
        return 0.0

    prefix = [0.0]
    for value in center:
        prefix.append(prefix[-1] + value)
    lowest_mean = min(
        (prefix[index + window] - prefix[index]) / window
        for index in range(len(center) - window + 1)
    )
    page_mean = sum(values) / len(values)
    if page_mean <= 0.01:
        return 0.0
    return max(0.0, min(1.0, 1.0 - lowest_mean / page_mean))


def classify_page_features(features: dict[str, Any]) -> dict[str, Any]:
    """Classify a rendered page from normalized, inexpensive image features."""
    # Feature dictionaries may come from image-analysis adapters; treat malformed
    # and non-finite measurements conservatively rather than crashing page OCR.
    ink_ratio = _bounded_float(features.get("ink_ratio", 0.0), 0.0, 1.0)
    contrast = _bounded_float(features.get("contrast", 0.0), 0.0, 255.0)
    component_count = _nonnegative_int(features.get("component_count", 0))
    width = max(1, _nonnegative_int(features.get("width", 1), 1))
    height = max(1, _nonnegative_int(features.get("height", 1), 1))
    column_gutter = _bounded_float(features.get("column_gutter", 0.0), 0.0, 1.0)

    if contrast < 32 or ink_ratio < 0.002 or ink_ratio > 0.48:
        kind = "low_quality_scan"
        psm = 11
        strategy = "enhanced_sparse"
    elif column_gutter >= 0.72:
        kind = "multi_column_or_layout_complex"
        psm = 11
        strategy = "layout_aware"
    elif ink_ratio < 0.035 or component_count < 90:
        kind = "sparse_or_decorative"
        psm = 11
        strategy = "sparse_text"
    else:
        kind = "printed_dense"
        psm = 6
        strategy = "standard_block"

    return {
        "document_type": kind,
        "strategy": strategy,
        "tesseract_psm": psm,
        "features": {
            "ink_ratio": round(ink_ratio, 4),
            "contrast": round(contrast, 2),
            "component_count": component_count,
            "aspect_ratio": round(width / height, 4),
            "column_gutter": round(column_gutter, 3),
        },
        "handwriting_detected": False,
        "preserve_strokes": strategy_preserves_strokes(strategy),
        "handwriting_note": "لا يمكن تأكيد الخط اليدوي من هذه المؤشرات وحدها؛ تُستخدم المعالجة المحافظة على تفاصيل الحبر عند انخفاض الثقة.",
    }


def should_try_paddle_fallback(
    mode: str,
    paddle_available: bool,
    paddle_already_attempted: bool,
    tesseract_rows: list[dict],
    mean_confidence: float,
    threshold: float = 50.0,
) -> bool:
    """Run Paddle once when hybrid Tesseract output is absent or notably weak."""
    if str(mode or "").strip().lower() != "hybrid":
        return False
    if not paddle_available or paddle_already_attempted:
        return False
    if not tesseract_rows:
        return True
    try:
        confidence = float(mean_confidence)
        raw_cutoff = float(threshold)
    except (TypeError, ValueError, OverflowError):
        return True
    if not math.isfinite(confidence) or not math.isfinite(raw_cutoff):
        return True
    confidence = max(0.0, min(100.0, confidence))
    cutoff = max(0.0, min(100.0, raw_cutoff))
    return confidence < cutoff


def strategy_preserves_strokes(strategy: str) -> bool:
    """Avoid destructive thresholding on sparse/decorative or poor-quality pages."""
    return str(strategy or "").strip().lower() in {"sparse_text", "enhanced_sparse"}


def choose_available_engines(
    profile: dict[str, Any], available_engines: list[str]
) -> dict[str, Any]:
    """Choose only installed/configured engines; never invent an unavailable engine."""
    available = list(dict.fromkeys(str(x).lower() for x in available_engines if x))
    preferred = ["paddleocr", "tesseract"] if profile["strategy"] in {
        "enhanced_sparse", "sparse_text", "layout_aware"
    } else ["tesseract", "paddleocr"]
    selected = [name for name in preferred if name in available]
    # Clean, dense printed pages use the measured lightweight baseline first.
    # Difficult layouts keep an ensemble when both engines are configured.
    if profile["strategy"] == "standard_block" and "tesseract" in available:
        selected = ["tesseract"]
    # If only one engine is installed, keep the service usable.
    if not selected:
        selected = available[:1]
    return {
        "primary": selected[0] if selected else "none",
        "candidates": selected,
        "ensemble": len(selected) > 1,
        "selection_basis": "availability_and_page_profile",
    }


def should_route_nuqta(
    language: str,
    configured: bool,
    all_pages: bool,
    has_primary_text: bool,
    primary_confidence: float,
    difficult_layout: bool = False,
) -> bool:
    """Use the Arabic specialist only when configured and recovery is warranted."""
    value = str(language or "ara").strip().lower()
    is_arabic = value in {"ar", "ara", "arabic"} or "ara" in value
    if not configured or not is_arabic:
        return False
    if all_pages:
        return True
    confidence = _finite_float(primary_confidence, default=0.0)
    return bool(not has_primary_text or confidence < 72.0 or difficult_layout)
