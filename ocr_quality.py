"""Heuristic OCR quality diagnostics; scores are review signals, not accuracy claims."""
from __future__ import annotations

import math
import re
import unicodedata
from typing import Any


def _finite_confidence(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    return max(0.0, min(100.0, number))


def _suspicious_character(char: str) -> bool:
    # Keep Arabic joining controls and ordinary whitespace; flag characters
    # that commonly indicate decoding/OCR corruption rather than script choice.
    if char in "\t\n\r":
        return False
    category = unicodedata.category(char)
    return char == "\ufffd" or category in {"Cc", "Cs", "Co", "Cn"}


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
    arabic_count = sum(
        unicodedata.category(char).startswith("L")
        and "ARABIC" in unicodedata.name(char, "")
        for char in compact
    )
    arabic_ratio = arabic_count / max(1, char_count)
    suspicious_count = sum(_suspicious_character(char) for char in text)
    suspicious_ratio = suspicious_count / max(1, len(text))

    word_confidences = [
        confidence
        for row in rows
        for word in row.get("words", [])
        if word.get("confidence_available", row.get("confidence_available", True)) is not False
        and (confidence := _finite_confidence(word.get("confidence"))) is not None
    ]
    if not word_confidences:
        word_confidences = [
            confidence
            for row in rows
            if row.get("confidence_available", True) is not False
            and (confidence := _finite_confidence(row.get("confidence"))) is not None
        ]
    confidence_available = bool(word_confidences)
    confidence_reported = any(
        "confidence" in row
        or any("confidence" in word for word in row.get("words", []))
        for row in rows
    )
    mean_confidence = (
        sum(word_confidences) / len(word_confidences)
        if confidence_available else (0.0 if confidence_reported else None)
    )

    page_area = float(width * height)
    box_area = 0.0
    for row in rows:
        box = row.get("bbox") or []
        if len(box) != 4:
            continue
        try:
            x0, y0, x1, y1 = (float(value) for value in box)
        except (TypeError, ValueError, OverflowError):
            continue
        if not all(math.isfinite(value) for value in (x0, y0, x1, y1)):
            continue
        box_area += max(0.0, x1 - x0) * max(0.0, y1 - y0)
    box_coverage = min(1.0, box_area / page_area)

    # Weighted heuristic: it is intentionally not a calibrated probability.
    confidence_signal = mean_confidence if confidence_available else (70.0 if compact else 0.0)
    text_signal = min(100.0, char_count / 160.0 * 100.0)
    line_signal = min(100.0, len(rows) / 8.0 * 100.0)
    geometry_signal = min(100.0, box_coverage / 0.25 * 100.0)
    corruption_penalty = min(20.0, suspicious_ratio * 200.0)
    # A fused line can look confident even when independent OCR engines disagree.
    # Treat unresolved alternatives as an explicit review signal, not as ground-truth
    # error or as evidence that one engine is correct.
    disagreement_count = sum(bool(row.get("ocr_review_required")) for row in rows)
    disagreement_ratio = disagreement_count / max(1, len(rows))
    disagreement_penalty = min(15.0, disagreement_ratio * 30.0)
    score = round(max(0.0,
        confidence_signal * 0.50
        + text_signal * 0.20
        + line_signal * 0.15
        + geometry_signal * 0.15
        - corruption_penalty
        - disagreement_penalty
    ), 1)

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
    if suspicious_count >= 2 and suspicious_ratio >= 0.01:
        warnings.append("suspicious_characters_detected")
    if disagreement_count:
        warnings.append("cross_engine_disagreement")

    return {
        "score": score,
        "score_type": "heuristic_review_signal_not_accuracy",
        "review_recommended": bool(warnings) or score < 55.0,
        "warnings": warnings,
        "metrics": {
            "line_count": len(rows),
            "character_count": char_count,
            "mean_confidence": round(mean_confidence, 1) if mean_confidence is not None else None,
            "confidence_available": confidence_available,
            "arabic_character_ratio": round(arabic_ratio, 3),
            "bbox_coverage_ratio": round(box_coverage, 4),
            "suspicious_character_count": suspicious_count,
            "suspicious_character_ratio": round(suspicious_ratio, 4),
            "cross_engine_disagreement_count": disagreement_count,
            "cross_engine_disagreement_ratio": round(disagreement_ratio, 4),
            "cross_engine_disagreement_penalty": round(disagreement_penalty, 1),
        },
    }


def should_retry_ocr_quality(assessment: dict[str, Any], timed_out: bool = False) -> bool:
    """Allow one alternate-preprocessing pass for weak results; never retry timeouts."""
    if timed_out or not isinstance(assessment, dict):
        return False
    warnings = set(assessment.get("warnings", []))
    return bool(warnings.intersection({
        "no_text_detected", "low_recognition_confidence",
        "very_little_text", "arabic_script_not_detected",
        "very_low_page_coverage",
    }))



def has_weak_retry_spatial_corroboration(fusion_info: dict[str, Any] | None) -> bool:
    """Reject retry fusion dominated by isolated regions with almost no positive cross-engine text agreement.

    This is a conservative regression guard, not an OCR accuracy estimator. It
    targets pathological page-level fragmentation: nearly every input detection
    survives as a separate output region, while very few regions have similar
    text independently returned by distinct OCR engines. Conflicts are not
    treated as positive corroboration.
    """
    if not isinstance(fusion_info, dict):
        return False
    try:
        input_lines = int(fusion_info.get("input_lines", 0))
        output_regions = int(fusion_info.get("output_regions", 0))
        corroborated = int(fusion_info.get("corroborated_regions", 0))
    except (TypeError, ValueError, OverflowError):
        return False
    # Older diagnostic payloads do not expose positive agreement. Do not infer
    # corroboration from conflicting_regions: disagreement is not support.
    if "corroborated_regions" not in fusion_info:
        return False
    if input_lines < 100 or output_regions < 100 or input_lines <= 0:
        return False
    output_ratio = output_regions / input_lines
    corroboration_ratio = corroborated / max(1, output_regions)
    return output_ratio >= 0.90 and corroboration_ratio <= 0.03
