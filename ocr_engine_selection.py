"""Conservative arbitration between OCR candidates.

All scores are heuristic review signals, not calibrated accuracy estimates.
Engines that are only benchmarked are reported honestly and never selected.
"""
from __future__ import annotations

import difflib
import re
from typing import Any


def _normalize(text: str) -> str:
    value = re.sub(r"\s+", "", str(text or ""))
    return value.replace("ـ", "")


def _candidate_text(rows: list[dict[str, Any]]) -> str:
    return " ".join(str(row.get("text", "")) for row in rows if row.get("text"))


def _candidate_signal(rows: list[dict[str, Any]], width: int, height: int,
                      expected_arabic: bool) -> dict[str, Any]:
    from ocr_quality import assess_ocr_quality

    assessment = assess_ocr_quality(rows, width, height, expected_arabic)
    warnings = assessment.get("warnings", [])
    # Penalize explicit failure signals; do not treat confidence as truth.
    penalty = min(45.0, len(warnings) * 9.0)
    return {
        "score": round(float(assessment.get("score", 0.0)) - penalty, 1),
        "quality": assessment,
        "warning_penalty": penalty,
    }


def select_ocr_candidate(candidates: dict[str, list[dict[str, Any]]],
                         width: int, height: int,
                         expected_arabic: bool = True) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Select a candidate using completeness signals and inter-engine agreement.

    The ensemble is preferred on near-ties because it can retain lines omitted by
    either engine. Large disagreement is surfaced for human review.
    """
    usable = {
        str(name): rows for name, rows in candidates.items()
        if isinstance(rows, list) and rows
    }
    if not usable:
        return [], {
            "selected": "none", "scores": {}, "agreement": None,
            "review_recommended": True, "reason": "no_engine_returned_text",
            "score_type": "heuristic_review_signal_not_accuracy",
        }

    signals = {
        name: _candidate_signal(rows, width, height, expected_arabic)
        for name, rows in usable.items()
    }
    agreement = None
    independent = [name for name in ("tesseract", "paddleocr") if name in usable]
    if len(independent) == 2:
        left, right = (_normalize(_candidate_text(usable[name])) for name in independent)
        agreement = round(difflib.SequenceMatcher(None, left, right).ratio(), 3)

    best_single = max(
        (name for name in usable if name != "ensemble"),
        key=lambda name: signals[name]["score"],
        default=None,
    )
    selected = best_single or max(usable, key=lambda name: signals[name]["score"])
    reason = "highest_candidate_review_signal"
    if "ensemble" in usable:
        best_score = signals[selected]["score"]
        ensemble_score = signals["ensemble"]["score"]
        if ensemble_score >= best_score - 4.0:
            selected = "ensemble"
            reason = "ensemble_preserves_complementary_lines"
    if len(usable) == 1:
        reason = "only_available_candidate"
    disagreement = agreement is not None and agreement < 0.55
    return usable[selected], {
        "selected": selected,
        "scores": {name: item["score"] for name, item in signals.items()},
        "agreement": agreement,
        "review_recommended": bool(disagreement or any(
            item["quality"].get("review_recommended") for item in signals.values()
        )),
        "reason": "engine_disagreement_requires_review" if disagreement else reason,
        "score_type": "heuristic_review_signal_not_accuracy",
    }


def engine_capability_report(statuses: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Expose only real runtime availability; benchmark-only engines stay unavailable."""
    known_roles = {
        "tesseract": "production_default",
        "paddleocr": "optional_hybrid_candidate",
        "surya": "optional_remote_candidate",
        "easyocr": "optional_remote_candidate",
        "nuqta": "arabic_specialist_remote_candidate",
        "paddleocr_vl": "advanced_layout_analysis",
    }
    report = {}
    for name, role in known_roles.items():
        status = dict(statuses.get(name, {}))
        status["role"] = status.get("role") or role
        status["available"] = bool(status.get("available", False))
        report[name] = status
    return report
