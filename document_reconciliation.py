"""Conservative cross-engine reconciliation for Alfalqi document snapshots.

Only exact normalized text with compatible page identity and nearby geometry is
merged. Ambiguous or unmatched records remain separate; no source object is
made editable by reconciliation.
"""
from __future__ import annotations

from dataclasses import replace
import math
import re
import unicodedata

from document_model import DocumentObject, DocumentSnapshot, Rect


def _normalized_text(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", value)).strip()


def _intersection_over_union(a: Rect, b: Rect) -> float:
    width = max(0.0, min(a.x1, b.x1) - max(a.x0, b.x0))
    height = max(0.0, min(a.y1, b.y1) - max(a.y0, b.y0))
    intersection = width * height
    union = a.width * a.height + b.width * b.height - intersection
    return intersection / union if union > 0 else 0.0


def _center_distance(a: Rect, b: Rect) -> float:
    ax, ay = (a.x0 + a.x1) / 2, (a.y0 + a.y1) / 2
    bx, by = (b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2
    return math.hypot(ax - bx, ay - by)


MAX_MATCH_COMPARISONS = 250_000


def _validate_compatible(primary: DocumentSnapshot, secondary: DocumentSnapshot) -> None:
    if not primary.source_sha256 or primary.source_sha256 != secondary.source_sha256:
        raise ValueError("Snapshots must refer to the same source PDF SHA-256.")
    if primary.document_id != secondary.document_id:
        raise ValueError("Snapshots have different canonical document identifiers.")
    if len(primary.pages) != len(secondary.pages):
        raise ValueError("Snapshots have different page counts.")
    for left, right in zip(primary.pages, secondary.pages):
        if (
            left.page_id != right.page_id
            or left.index != right.index
            or left.rotation != right.rotation
            or abs(left.width - right.width) > 0.1
            or abs(left.height - right.height) > 0.1
        ):
            raise ValueError(f"Page geometry or identity differs at page {left.index + 1}.")


def reconcile_document_snapshots(
    primary: DocumentSnapshot,
    secondary: DocumentSnapshot,
    *,
    minimum_iou: float = 0.12,
    maximum_center_distance_factor: float = 0.55,
    preserve_unmatched_secondary: bool = True,
) -> DocumentSnapshot:
    """Merge corroborating secondary-engine references into a primary snapshot.

    The primary snapshot (normally PyMuPDF) owns object geometry and text.
    Secondary references (normally PDF.js) are added only for unique,
    exact-text candidates with sufficient geometric agreement.
    """
    if not 0 <= minimum_iou <= 1:
        raise ValueError("minimum_iou must be between 0 and 1.")
    if not 0 <= maximum_center_distance_factor <= 2:
        raise ValueError("maximum_center_distance_factor must be between 0 and 2.")
    _validate_compatible(primary, secondary)

    primary_text = [obj for obj in primary.objects if obj.kind == "text" and _normalized_text(obj.text)]
    secondary_text = [obj for obj in secondary.objects if obj.kind == "text" and _normalized_text(obj.text)]
    candidates: list[tuple[float, float, int, int]] = []
    primary_by_key: dict[tuple[str, str], list[tuple[int, DocumentObject]]] = {}
    secondary_by_key: dict[tuple[str, str], list[tuple[int, DocumentObject]]] = {}
    for index, item in enumerate(primary_text):
        primary_by_key.setdefault((item.page_id, _normalized_text(item.text)), []).append((index, item))
    for index, item in enumerate(secondary_text):
        secondary_by_key.setdefault((item.page_id, _normalized_text(item.text)), []).append((index, item))

    # Repeated identical strings can otherwise create a quadratic candidate
    # explosion. Treat oversized duplicate buckets as ambiguous, not as a guess.
    comparisons = 0
    for key, right_items in secondary_by_key.items():
        left_items = primary_by_key.get(key, ())
        bucket_cost = len(left_items) * len(right_items)
        if comparisons + bucket_cost > MAX_MATCH_COMPARISONS:
            continue
        comparisons += bucket_cost
        for secondary_index, right in right_items:
            for primary_index, left in left_items:
                iou = _intersection_over_union(left.bounds, right.bounds)
                distance = _center_distance(left.bounds, right.bounds)
                scale = max(1.0, left.bounds.height, right.bounds.height)
                if iou >= minimum_iou or distance <= scale * maximum_center_distance_factor:
                    # Higher IoU wins; near-identical centers break low-overlap ties.
                    score = iou + max(0.0, 1.0 - distance / (scale * 2)) * 0.05
                    candidates.append((score, distance, primary_index, secondary_index))

    # Keep only the two strongest alternatives for each endpoint. This
    # preserves the near-tie ambiguity rule without rescanning the entire
    # candidate graph for every edge (which was quadratic in candidate count).
    best_for_secondary: dict[int, list[tuple[float, int]]] = {}
    best_for_primary: dict[int, list[tuple[float, int]]] = {}

    def keep_best_two(
        table: dict[int, list[tuple[float, int]]],
        key: int,
        other_index: int,
        score: float,
    ) -> None:
        entries = table.setdefault(key, [])
        entries.append((score, other_index))
        entries.sort(key=lambda row: (-row[0], row[1]))
        del entries[2:]

    for score, _distance, primary_index, secondary_index in candidates:
        keep_best_two(best_for_secondary, secondary_index, primary_index, score)
        keep_best_two(best_for_primary, primary_index, secondary_index, score)

    def has_near_alternative(
        table: dict[int, list[tuple[float, int]]],
        key: int,
        selected_other: int,
        score: float,
    ) -> bool:
        best = table.get(key, [])
        alternative = best[0] if best and best[0][1] != selected_other else (
            best[1] if len(best) > 1 else None
        )
        return alternative is not None and alternative[0] >= score - 0.05

    candidates.sort(key=lambda row: (-row[0], row[1], row[2], row[3]))
    used_primary: set[int] = set()
    used_secondary: set[int] = set()
    matches: dict[int, int] = {}

    for score, _distance, primary_index, secondary_index in candidates:
        if primary_index in used_primary or secondary_index in used_secondary:
            continue
        # Refuse a near-tie: duplicate words/lines must not be merged by guesswork.
        if (
            has_near_alternative(best_for_secondary, secondary_index, primary_index, score)
            or has_near_alternative(best_for_primary, primary_index, secondary_index, score)
        ):
            continue
        matches[primary_index] = secondary_index
        used_primary.add(primary_index)
        used_secondary.add(secondary_index)

    primary_text_index_by_id = {
        item.object_id: index for index, item in enumerate(primary_text)
    }
    merged: list[DocumentObject] = []
    for index, item in enumerate(primary.objects):
        if item.kind != "text":
            merged.append(item)
            continue
        primary_index = primary_text_index_by_id.get(item.object_id)
        if primary_index is None or primary_index not in matches:
            merged.append(item)
            continue
        counterpart = secondary_text[matches[primary_index]]
        refs = tuple(dict.fromkeys(item.source_refs + counterpart.source_refs))
        metadata = dict(item.metadata)
        engines = list(metadata.get("reconciled_engines", []))
        for ref in counterpart.source_refs:
            if ref.engine not in engines:
                engines.append(ref.engine)
        metadata["reconciled_engines"] = engines
        merged.append(replace(item, source_refs=refs, metadata=metadata))

    matched_secondary_ids = {
        secondary_text[index].object_id for index in used_secondary
    }
    unmatched_secondary = tuple(
        obj for obj in secondary.objects
        if obj.object_id not in matched_secondary_ids
    )
    if preserve_unmatched_secondary:
        merged.extend(unmatched_secondary)

    metadata = dict(primary.metadata)
    metadata["reconciliation"] = {
        "strategy": "exact-normalized-text-and-geometry-v1",
        "primary_engine": "pymupdf",
        "secondary_engine": "pdfjs",
        "matched_text_objects": len(matches),
        "unmatched_secondary_objects": len(unmatched_secondary),
        "unmatched_secondary_preserved": bool(preserve_unmatched_secondary),
        "ambiguous_candidates_preserved": True,
    }
    return DocumentSnapshot(
        document_id=primary.document_id,
        revision=max(primary.revision, secondary.revision),
        pages=primary.pages,
        objects=tuple(merged),
        schema_version=primary.schema_version,
        source_sha256=primary.source_sha256,
        metadata=metadata,
    )


__all__ = ["reconcile_document_snapshots", "MAX_MATCH_COMPARISONS"]
