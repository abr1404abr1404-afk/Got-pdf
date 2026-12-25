"""Conservative paragraph model assembled from imported native text spans.

This is an Alfalqi-owned analysis layer, not a PDF writer. Imported source text
remains read-only until a dedicated writer passes semantic and visual round-trip
validation. Geometry is in unrotated CropBox-local PDF points.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import math
import re
from typing import Iterable

from document_model import DocumentObject, DocumentSnapshot, Rect


@dataclass(frozen=True, slots=True)
class TextLine:
    line_id: str
    page_id: str
    span_ids: tuple[str, ...]
    text: str
    bounds: Rect
    direction: tuple[float, float]
    font_names: tuple[str, ...]
    font_sizes: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class TextParagraph:
    paragraph_id: str
    page_id: str
    line_ids: tuple[str, ...]
    span_ids: tuple[str, ...]
    text: str
    bounds: Rect
    editable: bool
    read_only_reason: str


def _stable_id(prefix: str, values: Iterable[str]) -> str:
    payload = json.dumps(list(values), ensure_ascii=False, separators=(",", ":"))
    return prefix + "_" + sha256(payload.encode("utf-8")).hexdigest()[:24]


def _union(rects: list[Rect]) -> Rect:
    return Rect(
        min(item.x0 for item in rects), min(item.y0 for item in rects),
        max(item.x1 for item in rects), max(item.y1 for item in rects),
    )


def _direction(item: DocumentObject) -> tuple[float, float]:
    value = item.metadata.get("text_direction", (1.0, 0.0))
    if not isinstance(value, (tuple, list)) or len(value) < 2:
        return (1.0, 0.0)
    x, y = float(value[0]), float(value[1])
    length = math.hypot(x, y)
    return (x / length, y / length) if length > 1e-9 else (1.0, 0.0)


def _same_line(a: DocumentObject, b: DocumentObject, tolerance: float) -> bool:
    da, db = _direction(a), _direction(b)
    if abs(da[0] - db[0]) > 0.08 or abs(da[1] - db[1]) > 0.08:
        return False
    overlap = max(0.0, min(a.bounds.y1, b.bounds.y1) - max(a.bounds.y0, b.bounds.y0))
    horizontal_gap = max(
        0.0, max(a.bounds.x0, b.bounds.x0) - min(a.bounds.x1, b.bounds.x1)
    )
    max_horizontal_gap = max(8.0, min(a.bounds.height, b.bounds.height) * 1.5)
    same_baseline = (
        overlap >= min(a.bounds.height, b.bounds.height) * 0.35
        or abs((a.bounds.y0 + a.bounds.y1) / 2 - (b.bounds.y0 + b.bounds.y1) / 2) <= tolerance
    )
    return same_baseline and horizontal_gap <= max_horizontal_gap


def _make_line(page_id: str, spans: list[DocumentObject]) -> TextLine:
    ordered = sorted(spans, key=lambda item: item.z_order)
    span_ids = tuple(item.object_id for item in ordered)
    direction = _direction(ordered[0])
    text = "".join((item.text or "") for item in ordered)
    return TextLine(
        line_id=_stable_id("line", (page_id, *span_ids)),
        page_id=page_id,
        span_ids=span_ids,
        text=text,
        bounds=_union([item.bounds for item in ordered]),
        direction=direction,
        font_names=tuple(str(item.metadata.get("font", "")) for item in ordered),
        font_sizes=tuple(float(item.metadata.get("font_size", 0.0)) for item in ordered),
    )


def build_text_paragraphs(
    snapshot: DocumentSnapshot,
    *,
    line_tolerance_points: float = 2.5,
    paragraph_gap_em: float = 0.9,
) -> tuple[TextParagraph, ...]:
    """Group native text spans into conservative lines and paragraphs.

    The function never changes the snapshot. Paragraphs remain read-only:
    grouping geometry is not sufficient evidence that original PDF text can be
    safely rewritten, especially for RTL, subset fonts, clipping or mixed runs.
    """
    for name, value in (
        ("line_tolerance_points", line_tolerance_points),
        ("paragraph_gap_em", paragraph_gap_em),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError(f"{name} must be a finite non-negative number.")

    result: list[TextParagraph] = []
    for page in snapshot.pages:
        spans = [
            item for item in snapshot.objects_on_page(page.page_id)
            if item.kind == "text" and item.text and item.text.strip()
        ]
        spans.sort(key=lambda item: (item.bounds.y0, item.bounds.x0, item.z_order))

        line_groups: list[list[DocumentObject]] = []
        for span in spans:
            candidates = [
                group for group in line_groups
                if _same_line(group[0], span, float(line_tolerance_points))
            ]
            if candidates:
                # Pick the closest baseline group; avoid joining separate columns.
                group = min(
                    candidates,
                    key=lambda g: abs(
                        (sum(x.bounds.y0 + x.bounds.y1 for x in g) / (2 * len(g)))
                        - (span.bounds.y0 + span.bounds.y1) / 2
                    ),
                )
                group.append(span)
            else:
                line_groups.append([span])

        lines = [_make_line(page.page_id, group) for group in line_groups]
        # Keep each horizontal column contiguous before grouping paragraphs. For
        # right-to-left writing directions, visit columns from right to left.
        lines.sort(key=lambda line: (
            -line.bounds.x1 if line.direction[0] < 0 else line.bounds.x0,
            line.bounds.y0,
        ))
        paragraph_groups: list[list[TextLine]] = []
        for line in lines:
            if not paragraph_groups:
                paragraph_groups.append([line])
                continue
            previous = paragraph_groups[-1][-1]
            median_height = max(1.0, sorted(
                [previous.bounds.height, line.bounds.height]
            )[0])
            gap = line.bounds.y0 - previous.bounds.y1
            horizontal_overlap = max(
                0.0, min(previous.bounds.x1, line.bounds.x1)
                - max(previous.bounds.x0, line.bounds.x0)
            )
            narrower_width = max(1.0, min(previous.bounds.width, line.bounds.width))
            same_direction = (
                abs(previous.direction[0] - line.direction[0]) <= 0.08
                and abs(previous.direction[1] - line.direction[1]) <= 0.08
            )
            if (
                same_direction
                and -line_tolerance_points <= gap <= paragraph_gap_em * median_height
                and horizontal_overlap / narrower_width >= 0.08
            ):
                paragraph_groups[-1].append(line)
            else:
                paragraph_groups.append([line])

        for group in paragraph_groups:
            line_ids = tuple(line.line_id for line in group)
            span_ids = tuple(span_id for line in group for span_id in line.span_ids)
            result.append(TextParagraph(
                paragraph_id=_stable_id("paragraph", (page.page_id, *line_ids)),
                page_id=page.page_id,
                line_ids=line_ids,
                span_ids=span_ids,
                text="\n".join(line.text for line in group),
                bounds=_union([line.bounds for line in group]),
                editable=False,
                read_only_reason=(
                    "Imported PDF text is read-only: paragraph reconstruction is "
                    "approximate and no validated source-content writer is enabled."
                ),
            ))
    return tuple(result)


def paragraph_native_editability_evidence(
    paragraph: TextParagraph,
    native_objects: Iterable[dict],
    *,
    page_number: int,
    page_width: float,
    page_height: float,
) -> dict:
    """Return conservative evidence for a single isolated native Latin span.

    A candidate is not marked editable. The operation descriptor is only a
    preflight hint; the native edit adapter must revalidate the source hash,
    text fingerprint, geometry, font reuse and overlap constraints at apply
    time. Multi-span paragraphs remain review-only.
    """
    base = {
        "candidate": False,
        "route": "manual_review",
        "reason": "يلزم فحص كل مقطع على حدة قبل السماح بتعديله.",
    }
    if len(paragraph.span_ids) != 1:
        base["reason"] = "تتكون الفقرة من عدة مقاطع نصية؛ لا يوجد مسار آمن موحد لها بعد."
        return base
    # The current native writer is deliberately restricted to ASCII/LTR.
    # Reject Arabic and mixed-script text here rather than relying on callers
    # to remember that the experimental writer cannot shape or reflow it.
    if not paragraph.text.isascii():
        base["reason"] = (
            "النص عربي أو متعدد اللغات؛ يلزم محرك تشكيل واتجاه RTL/LTR "
            "متحقق منه قبل اقتراح تحرير أصلي آلي."
        )
        return base
    if (
        isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1
        or not math.isfinite(float(page_width)) or not math.isfinite(float(page_height))
        or page_width <= 0 or page_height <= 0
    ):
        return base

    matches = [
        item for item in native_objects
        if isinstance(item, dict)
        and item.get("type") == "text"
        and item.get("page") == page_number
        and str(item.get("text", "")).strip() == paragraph.text.strip()
    ]
    if len(matches) != 1:
        base["reason"] = (
            "تعذر ربط الفقرة بمقطع أصلي واحد دون التباس؛ يلزم فحص يدوي."
            if matches else "لم يُعثر على تطابق وحيد مع فهرس النص الأصلي."
        )
        return base

    item = matches[0]
    editability = item.get("editability")
    if not isinstance(editability, dict) or editability.get("candidate") is not True:
        note = editability.get("note") if isinstance(editability, dict) else None
        base["reason"] = str(note or "لم يجتز المقطع فحوص الخطوط والتداخل الأولية.")
        return base

    object_id = str(item.get("id", ""))
    text_hash = str(item.get("text_hash", ""))
    rect = item.get("rect")
    if (
        item.get("truncated") is True
        or not re.fullmatch(rf"p{page_number}-text-[1-9][0-9]*", object_id)
        or not re.fullmatch(r"[0-9a-f]{64}", text_hash)
        or not isinstance(rect, (list, tuple)) or len(rect) != 4
    ):
        base["reason"] = "بيانات مرشح التحرير ناقصة أو غير صالحة؛ يلزم إعادة الفهرسة."
        return base
    try:
        normalized = [float(value) for value in rect]
        expected = [
            paragraph.bounds.x0 / page_width,
            paragraph.bounds.y0 / page_height,
            paragraph.bounds.x1 / page_width,
            paragraph.bounds.y1 / page_height,
        ]
    except (TypeError, ValueError, OverflowError):
        return base
    if (
        not all(math.isfinite(value) for value in normalized + expected)
        or any(abs(left - right) > 0.01 for left, right in zip(normalized, expected))
        or normalized[0] < 0 or normalized[1] < 0
        or normalized[2] > 1 or normalized[3] > 1
        or normalized[2] <= normalized[0] or normalized[3] <= normalized[1]
    ):
        base["reason"] = "حدود المقطع لا تطابق حدود الفقرة؛ لن يُقترح تعديل آلي."
        return base

    return {
        "candidate": True,
        "route": "native_text_candidate",
        "reason": str(editability.get("note") or "اجتاز المقطع فحوص المرشح الأولية."),
        "strategy": str(editability.get("strategy") or "native_pdf_text_object"),
        "preview_operation": {
            "action": "replace",
            "page": page_number,
            "object_id": object_id,
            "text_hash": text_hash,
            "rect": normalized,
        },
    }


__all__ = [
    "TextLine", "TextParagraph", "build_text_paragraphs",
    "paragraph_native_editability_evidence",
]
