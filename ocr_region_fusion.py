"""Geometry-aware fusion of OCR line candidates from multiple engines.

Confidence values are review signals, not calibrated probabilities. The fusion
keeps unique lines, resolves only spatially corresponding candidates, and
retains alternatives whenever engines disagree.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any


def _confidence(row: dict[str, Any]) -> float:
    if row.get("confidence_available") is False:
        return 70.0  # neutral ranking signal; this worker does not expose calibrated confidence
    try:
        value = float(row.get("confidence", 0) or 0)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    if 0.0 <= value <= 1.0:
        value *= 100.0
    return max(0.0, min(100.0, value))


def _box(row: dict[str, Any]) -> tuple[float, float, float, float] | None:
    box = row.get("bbox")
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    try:
        x0, y0, x1, y1 = (float(value) for value in box)
    except (TypeError, ValueError, OverflowError):
        return None
    if x1 <= x0 or y1 <= y0:
        return None
    return x0, y0, x1, y1


def _overlap(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
    ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    intersection = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return intersection / max(1.0, min(area_a, area_b))


def _normalized_text(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"[\Wـ]+", "", text, flags=re.UNICODE)


def _similarity(a: Any, b: Any) -> float:
    left, right = _normalized_text(a), _normalized_text(b)
    if not left or not right:
        return 0.0
    return difflib.SequenceMatcher(None, left, right).ratio()


def _engine_family(value: Any) -> str:
    """Normalize retry labels so one OCR engine cannot corroborate itself."""
    name = re.sub(r"[-_:](?:quality[-_:]?)?retry(?:[-_:].*)?$", "", str(value or "").strip().lower())
    aliases = {
        "paddle": "paddleocr",
        "paddle-ocr": "paddleocr",
        "tesseract-ocr": "tesseract",
    }
    return aliases.get(name, name or "unknown")


def _arabic_ratio(text: str) -> float:
    letters = [ch for ch in text if unicodedata.category(ch).startswith("L")]
    if not letters:
        return 0.0
    arabic = sum("ARABIC" in unicodedata.name(ch, "") for ch in letters)
    return arabic / len(letters)


def _quality(row: dict[str, Any]) -> float:
    text = str(row.get("text", "")).strip()
    confidence = _confidence(row)
    # Confidence is deliberately bounded in influence. A slightly longer,
    # script-consistent reading can win a close tie, but length alone cannot.
    script = _arabic_ratio(text)
    completeness = min(1.0, len(_normalized_text(text)) / 24.0)
    return confidence * 0.72 + script * 12.0 + completeness * 8.0


def _same_region(a: dict[str, Any], b: dict[str, Any]) -> bool:
    box_a, box_b = _box(a), _box(b)
    if box_a is None or box_b is None:
        return False
    overlap = _overlap(box_a, box_b)
    center_a = (box_a[1] + box_a[3]) / 2.0
    center_b = (box_b[1] + box_b[3]) / 2.0
    height = max(1.0, min(box_a[3] - box_a[1], box_b[3] - box_b[1]))
    vertical_match = abs(center_a - center_b) <= max(5.0, height * 0.45)
    return overlap >= 0.42 and vertical_match


def fuse_ocr_regions(
    candidates: dict[str, list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fuse candidate rows by spatial region, preserving alternatives and unique lines."""
    entries: list[dict[str, Any]] = []
    unlocated: list[dict[str, Any]] = []
    for engine, rows in candidates.items():
        if not isinstance(rows, list):
            continue
        for source in rows:
            if not isinstance(source, dict) or not str(source.get("text", "")).strip():
                continue
            row = dict(source)
            row.setdefault("engine", engine)
            if _box(row) is None:
                # Some adapters provide text before geometry; retain it as an
                # unlocated candidate rather than silently discarding content.
                unlocated.append(row)
                continue
            entries.append(row)

    # Build small spatial clusters. A row may join a cluster only when it
    # corresponds to an existing line geometrically; text-only matches never merge.
    clusters: list[list[dict[str, Any]]] = []
    for row in sorted(entries, key=lambda item: (_box(item)[1], _box(item)[0])):
        matching = [
            cluster for cluster in clusters
            if any(_same_region(row, member) for member in cluster)
        ]
        if not matching:
            clusters.append([row])
        else:
            target = matching[0]
            target.append(row)
            # Merge clusters bridged by this candidate, without losing rows.
            for extra in matching[1:]:
                target.extend(extra)
                clusters.remove(extra)

    fused: list[dict[str, Any]] = []
    conflict_count = 0
    duplicate_count = 0
    corroborated_count = 0
    for cluster in clusters:
        # Repeated detections from the same engine can occur after tiled retries;
        # collapse only near-identical text in the same region.
        compact: list[dict[str, Any]] = []
        for row in sorted(cluster, key=_quality, reverse=True):
            duplicate = next(
                (item for item in compact
                 if str(item.get("engine")) == str(row.get("engine"))
                 and _similarity(item.get("text"), row.get("text")) >= 0.82),
                None,
            )
            if duplicate is None:
                compact.append(row)
            else:
                duplicate_count += 1
        winner = max(compact, key=_quality)
        result = dict(winner)
        # Count positive corroboration only when different engines return
        # substantially similar text for the same spatial region. A disagreement
        # is useful review metadata, but it is not evidence of agreement.
        corroborated = any(
            _engine_family(left.get("engine", "unknown"))
            != _engine_family(right.get("engine", "unknown"))
            and _similarity(left.get("text"), right.get("text")) >= 0.82
            for index, left in enumerate(compact)
            for right in compact[index + 1:]
        )
        if corroborated:
            corroborated_count += 1
        engines = sorted({str(item.get("engine", "unknown")) for item in compact})
        result["ocr_engines"] = engines
        distinct = []
        for item in compact:
            text = str(item.get("text", "")).strip()
            if text and all(_similarity(text, prior) < 0.96 for prior in distinct):
                distinct.append(text)
        if len(distinct) > 1:
            conflict_count += 1
            result["ocr_review_required"] = True
            result["ocr_alternatives"] = [
                {"text": item.get("text", ""), "engine": item.get("engine", ""),
                 "confidence": round(_confidence(item), 2)}
                for item in sorted(compact, key=_quality, reverse=True)
                if _similarity(item.get("text"), result.get("text")) < 0.999
            ][:4]
        if not result.get("words"):
            word_source = next((item for item in compact if item.get("words")), None)
            if word_source:
                result["words"] = word_source["words"]
        result["confidence"] = round(_confidence(winner), 2)
        fused.append(result)

    fused.sort(key=lambda row: (
        (_box(row) or (0, 0, 0, 0))[1],
        (_box(row) or (0, 0, 0, 0))[0],
    ))
    fused.extend(unlocated)
    return fused, {
        "input_lines": len(entries) + len(unlocated),
        "output_regions": len(fused),
        "unlocated_candidates_preserved": len(unlocated),
        "duplicate_candidates_removed": duplicate_count,
        "conflicting_regions": conflict_count,
        "corroborated_regions": corroborated_count,
        "unique_lines_preserved": sum(1 for row in fused if len(row.get("ocr_engines", [])) == 1),
        "score_type": "geometry_and_heuristic_review_signal",
    }
