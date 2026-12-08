"""Explainable document layout analysis for OCR line boxes.

The module preserves OCR's original line array and adds an explicit reading-order
index so clients can render/reconstruct multi-column pages without losing provenance.
"""
from __future__ import annotations

from collections import Counter
from statistics import median
import unicodedata
from typing import Any


def _valid_box(item: dict[str, Any], width: int, height: int) -> list[float] | None:
    box = item.get("bbox")
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    try:
        x0, y0, x1, y1 = (float(value) for value in box)
    except (TypeError, ValueError):
        return None
    if x1 <= x0 or y1 <= y0:
        return None
    x0, x1 = sorted((max(0.0, min(float(width), x0)), max(0.0, min(float(width), x1))))
    y0, y1 = sorted((max(0.0, min(float(height), y0)), max(0.0, min(float(height), y1))))
    return [x0, y0, x1, y1] if x1 > x0 and y1 > y0 else None


def _direction(text: str) -> tuple[str, float]:
    """Count Unicode strong-direction characters, including Arabic extensions."""
    rtl = 0
    ltr = 0
    for char in str(text or ""):
        bidi = unicodedata.bidirectional(char)
        if bidi in {"R", "AL"}:
            rtl += 1
        elif bidi == "L":
            ltr += 1
    total = rtl + ltr
    if not total:
        return "unknown", 0.0
    return ("rtl" if rtl >= ltr else "ltr"), abs(rtl - ltr) / total


def _find_columns(
    lines: list[dict[str, Any]], width: int
) -> tuple[list[list[int]], float | None]:
    """Find a strong vertical whitespace gutter; return columns and gutter center."""
    all_indices = list(range(len(lines)))
    if len(lines) < 4 or width < 100:
        return [all_indices], None
    eligible = []
    for index, line in enumerate(lines):
        x0, _, x1, _ = line["_box"]
        if x1 - x0 <= width * 0.72:
            eligible.append((index, x0, x1))
    if len(eligible) < 4:
        return [all_indices], None
    occupancy = [0] * width
    for _, x0, x1 in eligible:
        left, right = max(0, int(x0)), min(width, int(x1 + 0.999))
        for x in range(left, right):
            occupancy[x] += 1
    min_gap = max(24, int(width * 0.055))
    best = None
    start = None
    for x, count in enumerate(occupancy + [1]):
        if count == 0 and start is None:
            start = x
        elif count != 0 and start is not None:
            if x - start >= min_gap:
                candidate = (x - start, start, x)
                if best is None or candidate[0] > best[0]:
                    best = candidate
            start = None
    if best is None:
        return [all_indices], None
    _, gap_start, gap_end = best
    split = (gap_start + gap_end) / 2
    left, right = [], []
    for index, line in enumerate(lines):
        x0, _, x1, _ = line["_box"]
        if x1 <= split:
            left.append(index)
        elif x0 >= split:
            right.append(index)
        # Lines crossing the gutter are page-spanning blocks, not column members.
    if len(left) < 2 or len(right) < 2:
        return [all_indices], None
    return [left, right], split


def analyze_layout(
    lines: list[dict[str, Any]], width: int, height: int,
    tables: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return layout metadata, preserving original OCR line order and content."""
    width, height = max(1, int(width)), max(1, int(height))
    prepared = []
    for index, source in enumerate(lines or []):
        if not isinstance(source, dict):
            continue
        box = _valid_box(source, width, height)
        if box is None:
            continue
        item = dict(source)
        item["_box"] = box
        item["_index"] = index
        item["direction"], item["direction_confidence"] = _direction(str(item.get("text", "")))
        prepared.append(item)

    # Page direction describes the extracted text as a whole, not only
    # geometrically located spans. OCR rows without boxes still contribute.
    text_directions = [
        _direction(str(source.get("text", "")))[0]
        for source in (lines or [])
        if isinstance(source, dict)
    ]
    directions = [direction for direction in text_directions if direction != "unknown"]
    rtl_count, ltr_count = directions.count("rtl"), directions.count("ltr")
    page_direction = "rtl" if rtl_count >= ltr_count and rtl_count else ("ltr" if ltr_count else "unknown")
    direction_confidence = max(rtl_count, ltr_count) / len(directions) if directions else 0.0

    columns, split = _find_columns(prepared, width)
    if len(columns) == 2:
        columns.sort(
            key=lambda group: min(prepared[i]["_box"][0] for i in group),
            reverse=page_direction == "rtl",
        )
    column_ids: dict[int, int] = {}
    for column_id, group in enumerate(columns, start=1):
        for index in group:
            column_ids[index] = column_id

    spanning = []
    if split is not None:
        spanning = [
            i for i, item in enumerate(prepared)
            if item["_box"][0] < split < item["_box"][2]
        ]
    # Full-width blocks can divide a page into multiple reading zones. Keep
    # each zone's columns together, but emit spanning headings at their actual
    # vertical position rather than moving every non-title block to the end.
    def column_zone_indices(zone_indices: list[int]) -> list[int]:
        ordered_zone: list[int] = []
        for group in columns:
            members = [i for i in group if i in zone_indices]
            ordered_zone.extend(sorted(
                members,
                key=lambda i: (
                    prepared[i]["_box"][1],
                    -prepared[i]["_box"][0] if page_direction == "rtl" else prepared[i]["_box"][0],
                ),
            ))
        return ordered_zone

    reading_indices: list[int] = []
    interstitial_spanning = False
    if split is not None and spanning:
        spans = sorted(spanning, key=lambda i: (prepared[i]["_box"][1], prepared[i]["_box"][0]))
        column_indices = {i for group in columns for i in group}
        previous_bottom = float("-inf")
        column_top = min((prepared[i]["_box"][1] for i in column_indices), default=0.0)
        column_bottom = max((prepared[i]["_box"][3] for i in column_indices), default=0.0)
        for span_index in spans:
            span_box = prepared[span_index]["_box"]
            zone = [
                i for i in column_indices
                if previous_bottom <= (prepared[i]["_box"][1] + prepared[i]["_box"][3]) / 2
                < span_box[1]
            ]
            reading_indices.extend(column_zone_indices(zone))
            reading_indices.append(span_index)
            if span_box[1] > column_top + 1 and span_box[3] < column_bottom - 1:
                interstitial_spanning = True
            previous_bottom = max(previous_bottom, span_box[3])
        tail_zone = [
            i for i in column_indices
            if (prepared[i]["_box"][1] + prepared[i]["_box"][3]) / 2 >= previous_bottom
        ]
        reading_indices.extend(column_zone_indices(tail_zone))
    else:
        reading_indices = sorted(spanning, key=lambda i: prepared[i]["_box"][1])
        for group in columns:
            reading_indices.extend(sorted(
                group,
                key=lambda i: (
                    prepared[i]["_box"][1],
                    -prepared[i]["_box"][0] if page_direction == "rtl" else prepared[i]["_box"][0],
                ),
            ))
    # Keep the original line array intact, including text rows without usable
    # geometry. Such rows cannot participate in geometric ordering, so append
    # them after located rows in stable source order and label them explicitly.
    valid_reading_indices = [prepared[i]["_index"] for i in reading_indices]
    valid_source_indices = {item["_index"] for item in prepared}
    invalid_indices = [
        index for index, source in enumerate(lines or [])
        if isinstance(source, dict) and index not in valid_source_indices
    ]
    full_reading_order = valid_reading_indices + invalid_indices
    reading_rank = {source_index: rank + 1 for rank, source_index in enumerate(full_reading_order)}

    heights = [item["_box"][3] - item["_box"][1] for item in prepared]
    typical_height = median(heights) if heights else 1.0
    table_boxes = [table.get("bbox") for table in (tables or []) if isinstance(table, dict)]
    enriched_by_index: dict[int, dict[str, Any]] = {}
    regions = []
    for item in prepared:
        x0, y0, x1, y1 = item["_box"]
        line_height = y1 - y0
        center_x, center_y = (x0 + x1) / 2, (y0 + y1) / 2
        in_table = any(
            isinstance(box, (list, tuple)) and len(box) == 4
            and box[0] <= center_x <= box[2] and box[1] <= center_y <= box[3]
            for box in table_boxes
        )
        text = str(item.get("text", "")).strip()
        if in_table:
            region, confidence = "table", 0.92
        elif item["_index"] in spanning and len(text) <= 120:
            region, confidence = "heading", 0.7
        elif line_height >= typical_height * 1.15 and len(text) <= 100:
            region, confidence = "heading", min(0.9, 0.62 + (line_height / typical_height - 1.15) * 0.3)
        elif y0 >= height * 0.88:
            region, confidence = "footer", 0.72
        elif y1 <= height * 0.12 and len(text) <= 90:
            region, confidence = "header", 0.68
        else:
            region, confidence = "body", 0.66
        clean = {key: value for key, value in item.items() if not key.startswith("_")}
        clean.update({
            "region": region,
            "region_confidence": round(float(confidence), 3),
            "column": 0 if item["_index"] in spanning else column_ids.get(item["_index"], 1),
            "reading_order": reading_rank[item["_index"]],
        })
        enriched_by_index[item["_index"]] = clean
        regions.append(region)

    for index in invalid_indices:
        source = lines[index]
        clean = dict(source)
        direction, confidence = _direction(str(clean.get("text", "")))
        clean.update({
            "direction": direction,
            "direction_confidence": round(confidence, 3),
            "region": "unclassified",
            "region_confidence": 0.0,
            "column": 0,
            "reading_order": reading_rank[index],
        })
        enriched_by_index[index] = clean
        regions.append("unclassified")

    # Preserve source-array order for API compatibility. Consumers use the
    # explicit reading_order permutation to reconstruct the actual sequence.
    enriched = [enriched_by_index[index] for index in sorted(enriched_by_index)]
    return {
        "direction": page_direction,
        "direction_confidence": round(direction_confidence, 3),
        "column_count": len(columns),
        "interstitial_spanning": interstitial_spanning,
        "regions": dict(Counter(regions)),
        "reading_order": full_reading_order,
        "lines": enriched,
        "analysis": "heuristic",
    }


def attach_table_regions(result: dict[str, Any], tables: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Re-apply layout labels after table detection, preserving OCR response schema."""
    if not isinstance(result, dict):
        return result
    try:
        width, height = int(result.get("image_width", 0)), int(result.get("image_height", 0))
    except (TypeError, ValueError):
        return result
    if width < 1 or height < 1:
        return result
    layout = analyze_layout(result.get("lines") or [], width, height, tables=tables or [])
    enriched = dict(result)
    enriched["lines"] = layout["lines"]
    enriched["layout"] = {key: value for key, value in layout.items() if key != "lines"}
    return enriched
