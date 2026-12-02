"""Conservative arbitration between OCR candidates.

All scores are heuristic review signals, not calibrated accuracy estimates.
Engines that are only benchmarked are reported honestly and never selected.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any


def _normalize(text: str) -> str:
    value = re.sub(r"\s+", "", str(text or ""))
    value = value.replace("ـ", "")
    return "".join(char for char in value if unicodedata.category(char) != "Mn")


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



def retry_text_similarity(primary_rows: list[dict[str, Any]], retry_rows: list[dict[str, Any]]) -> float:
    """Measure whether an alternate OCR pass is close enough for heuristic comparison."""
    primary = _normalize(_candidate_text(primary_rows))
    retry = _normalize(_candidate_text(retry_rows))
    if not primary or not retry:
        return 0.0
    return round(difflib.SequenceMatcher(None, primary, retry).ratio(), 3)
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
    independent = [name for name in usable if name != "ensemble"]
    pairwise_agreement: dict[str, float] = {}
    agreement_by_engine: dict[str, float] = {}
    for index, left_name in enumerate(independent):
        left_text = _normalize(_candidate_text(usable[left_name]))
        for right_name in independent[index + 1:]:
            right_text = _normalize(_candidate_text(usable[right_name]))
            ratio = round(difflib.SequenceMatcher(None, left_text, right_text).ratio(), 3)
            pairwise_agreement[left_name + "|" + right_name] = ratio
    for name in independent:
        values = [value for pair, value in pairwise_agreement.items() if name in pair.split("|")]
        agreement_by_engine[name] = round(sum(values) / len(values), 3) if values else 1.0
    agreement = min(pairwise_agreement.values()) if pairwise_agreement else None
    agreement_threshold = 0.55 if len(independent) == 2 else 0.65
    outlier_engines = []
    if len(independent) >= 3:
        ordered_agreement = sorted(agreement_by_engine.values())
        median_agreement = ordered_agreement[len(ordered_agreement) // 2]
        outlier_engines = [
            name for name, value in agreement_by_engine.items()
            if value < median_agreement - 0.15
        ]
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
    disagreement = agreement is not None and agreement < agreement_threshold
    return usable[selected], {
        "selected": selected,
        "scores": {name: item["score"] for name, item in signals.items()},
        "agreement": agreement,
        "pairwise_agreement": pairwise_agreement,
        "agreement_by_engine": agreement_by_engine,
        "outlier_engines": outlier_engines,
        "agreement_threshold": agreement_threshold,
        "review_recommended": bool(disagreement or outlier_engines or any(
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
        "nuqta": "arabic_specialist_remote_candidate",
        "surya": "optional_remote_candidate",
        "easyocr": "optional_remote_candidate",
        "paddleocr_vl": "advanced_layout_analysis",
    }
    report = {}
    for name, role in known_roles.items():
        status = dict(statuses.get(name, {}))
        status["role"] = status.get("role") or role
        status["available"] = bool(status.get("available", False))
        report[name] = status
    return report
