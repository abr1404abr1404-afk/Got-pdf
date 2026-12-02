"""Heuristic OCR quality diagnostics; scores are review signals, not accuracy claims."""
from __future__ import annotations

import re
from typing import Any


def assess_ocr_quality(
    rows: list[dict[str, Any]],
    image_width: int,
    image_height: int,
    expected_arabic: bool = True,
) -> dict[str, Any]:
    """Summarize OCR completeness signals and explain when human review is prudent."""
    width, height = max(1, int(image_width)), max(1, int(image_height))
    text = " ".join(str(row.get("text", "")) for row in rows).strip()
    compact = re.sub(r"\s+", "", text)
    char_count = len(compact)
    arabic_count = sum("\u0600" <= char <= "\u06ff" for char in compact)
    arabic_ratio = arabic_count / max(1, char_count)

    # Some engines (including full-page Arabic models) do not expose calibrated
    # confidence. An explicit confidence_available=False must not be converted
    # into a zero-confidence failure signal.
    word_confidences = [
        float(word.get("confidence", 0))
        for row in rows
        for word in row.get("words", [])
        if word.get("confidence") is not None
        and word.get("confidence_available", row.get("confidence_available", True)) is not False
    ]
    if not word_confidences:
        word_confidences = [
            float(row.get("confidence", 0))
            for row in rows
            if row.get("confidence") is not None
            and row.get("confidence_available", True) is not False
        ]
    confidence_available = bool(word_confidences)
    mean_confidence = (
        sum(max(0.0, min(100.0, value)) for value in word_confidences)
        / len(word_confidences)
        if confidence_available else 0.0
    )

    page_area = float(width * height)
    box_area = 0.0
    for row in rows:
        box = row.get("bbox") or []
        if len(box) != 4:
            continue
        try:
            x0, y0, x1, y1 = (float(value) for value in box)
        except (TypeError, ValueError):
            continue
        box_area += max(0.0, x1 - x0) * max(0.0, y1 - y0)
    box_coverage = min(1.0, box_area / page_area)

    # Weighted heuristic: it is intentionally not a calibrated probability.
    # Neutral contribution when confidence is not supplied; never invent a
    # confidence value or warn that the engine scored zero.
    confidence_signal = mean_confidence if confidence_available else (70.0 if compact else 0.0)
    text_signal = min(100.0, char_count / 160.0 * 100.0)
    line_signal = min(100.0, len(rows) / 8.0 * 100.0)
    geometry_signal = min(100.0, box_coverage / 0.25 * 100.0)
    score = round(
        confidence_signal * 0.50
        + text_signal * 0.20
        + line_signal * 0.15
        + geometry_signal * 0.15,
        1,
    )

    warnings: list[str] = []
    if not compact:
        warnings.append("no_text_detected")
    if confidence_available and mean_confidence < 55.0:
        warnings.append("low_recognition_confidence")
    if char_count < 12:
        warnings.append("very_little_text")
    if expected_arabic and char_count >= 12 and arabic_ratio < 0.08:
        warnings.append("arabic_script_not_detected")
    if rows and box_coverage < 0.001:
        warnings.append("very_low_page_coverage")

    return {
        "score": score,
        "score_type": "heuristic_review_signal_not_accuracy",
        "review_recommended": bool(warnings) or score < 55.0,
        "warnings": warnings,
        "metrics": {
            "line_count": len(rows),
            "character_count": char_count,
            "mean_confidence": round(mean_confidence, 1) if confidence_available else None,
            "confidence_available": confidence_available,
            "arabic_character_ratio": round(arabic_ratio, 3),
            "bbox_coverage_ratio": round(box_coverage, 4),
        },
    }


def should_retry_ocr_quality(assessment: dict[str, Any], timed_out: bool = False) -> bool:
    """Allow one bounded alternate pass for weak or disagreeing candidates.

    Engine disagreement is not proof that either candidate is wrong, but it is
    evidence that the first pass is ambiguous. The retry is only a comparison
    candidate; the caller must preserve the original and request review when
    the texts materially differ. Timed-out pages are never retried.
    """
    if timed_out or not isinstance(assessment, dict):
        return False
    warnings = set(assessment.get("warnings", []))
    return bool(warnings.intersection({
        "no_text_detected", "low_recognition_confidence",
        "very_little_text", "arabic_script_not_detected",
        "very_low_page_coverage", "engine_disagreement",
        "engine_consensus_outlier", "retry_text_disagreement",
    }))
