"""Strict JSON boundary for browser-produced canonical PDF snapshots.

Browser data is untrusted: this codec accepts only bounded PDF.js-originated
records, binds them to the uploaded file hash, and always forces imported
objects to remain read-only.
"""
from __future__ import annotations

import json
import re
from typing import Any

from document_model import (
    DocumentObject, DocumentPage, DocumentSnapshot, EngineObjectRef, Rect,
)

MAX_BROWSER_SNAPSHOT_BYTES = 5 * 1024 * 1024
MAX_BROWSER_OBJECTS = 50000
MAX_BROWSER_PAGES = 500
MAX_TEXT_CHARS = 200000


def snapshot_from_browser_dict(
    payload: Any,
    *,
    expected_source_sha256: str,
    max_pages: int = MAX_BROWSER_PAGES,
) -> DocumentSnapshot:
    """Validate a PDF.js snapshot and bind it to the exact uploaded PDF bytes."""
    if not isinstance(payload, dict):
        raise ValueError("Browser snapshot must be a JSON object.")
    if not isinstance(max_pages, int) or isinstance(max_pages, bool) or not 1 <= max_pages <= MAX_BROWSER_PAGES:
        raise ValueError(f"max_pages must be an integer between 1 and {MAX_BROWSER_PAGES}.")
    if not isinstance(expected_source_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_source_sha256):
        raise ValueError("expected_source_sha256 must be a lowercase SHA-256 hex digest.")
    try:
        encoded_size = len(json.dumps(
            payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode("utf-8"))
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError("Browser snapshot contains unsupported JSON values.") from exc

    revision = payload.get("revision", 0)
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
        raise ValueError("Browser snapshot revision must be a non-negative integer.")
    schema_version = payload.get("schema_version", "1.0")
    if schema_version != "1.0":
        raise ValueError("Browser snapshot schema_version must be '1.0'.")

    def require_metadata(value: Any, name: str) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise ValueError(f"{name} must be a JSON object.")
        if any(not isinstance(key, str) for key in value):
            raise ValueError(f"{name} keys must be strings.")
        return value

    def require_rect(value: Any, name: str) -> Rect:
        if not isinstance(value, dict) or set(value) != {"x0", "y0", "x1", "y1"}:
            raise ValueError(f"{name} must contain exactly x0, y0, x1, and y1.")
        for coordinate in value.values():
            if isinstance(coordinate, bool) or not isinstance(coordinate, (int, float)):
                raise ValueError(f"{name} coordinates must be finite numbers.")
        return Rect(**value)
    if encoded_size > MAX_BROWSER_SNAPSHOT_BYTES:
        raise ValueError("Browser snapshot exceeds the 5 MB inspection limit.")
    if payload.get("source_sha256") != expected_source_sha256:
        raise ValueError("Browser snapshot source SHA-256 does not match the uploaded PDF.")
    raw_pages = payload.get("pages")
    raw_objects = payload.get("objects", [])
    if not isinstance(raw_pages, list) or not 1 <= len(raw_pages) <= min(max_pages, MAX_BROWSER_PAGES):
        raise ValueError("Browser snapshot page count is outside the allowed range.")
    if not isinstance(raw_objects, list) or len(raw_objects) > MAX_BROWSER_OBJECTS:
        raise ValueError("Browser snapshot object count exceeds the inspection limit.")

    pages = []
    for index, row in enumerate(raw_pages):
        if not isinstance(row, dict) or row.get("index") != index:
            raise ValueError("Browser snapshot pages must have contiguous zero-based indexes.")
        page_index = row.get("index")
        if not isinstance(page_index, int) or isinstance(page_index, bool) or page_index != index:
            raise ValueError("Browser snapshot pages must have contiguous zero-based integer indexes.")
        for field in ("width", "height"):
            value = row.get(field)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"Browser page {field} must be a finite number.")
        rotation = row.get("rotation", 0)
        if not isinstance(rotation, int) or isinstance(rotation, bool):
            raise ValueError("Browser page rotation must be an integer.")
        crop = row.get("crop_box")
        if crop is not None and not isinstance(crop, dict):
            raise ValueError("Browser page crop_box must be a rectangle or null.")
        crop_box = require_rect(crop, "Browser page crop_box") if crop is not None else None
        pages.append(DocumentPage(
            page_id=row.get("page_id"),
            index=page_index,
            width=row.get("width"),
            height=row.get("height"),
            rotation=rotation,
            crop_box=crop_box,
            metadata=require_metadata(row.get("metadata", {}), "Browser page metadata"),
        ))

    pages_by_id = {page.page_id: page for page in pages}
    objects = []
    for row in raw_objects:
        if not isinstance(row, dict):
            raise ValueError("Every browser object must be a JSON object.")
        editable = row.get("editable", False)
        if not isinstance(editable, bool):
            raise ValueError("Browser object editable flag must be boolean.")
        if editable:
            raise ValueError("Browser inspection cannot mark imported objects editable.")
        if row.get("kind") != "text":
            raise ValueError("This PDF.js adapter may submit text objects only.")
        raw_refs = row.get("source_refs", [])
        if not isinstance(raw_refs, list) or not raw_refs or len(raw_refs) > 8:
            raise ValueError("Each browser object must contain 1 to 8 source references.")
        refs = []
        for ref in raw_refs:
            if not isinstance(ref, dict) or ref.get("engine") != "pdfjs":
                raise ValueError("Browser snapshot may contain only PDF.js source references.")
            refs.append(EngineObjectRef(
                engine="pdfjs",
                source_id=ref.get("source_id"),
                fingerprint=ref.get("fingerprint"),
            ))
        bounds = require_rect(row.get("bounds"), "Browser object bounds")
        text = row.get("text")
        if text is not None and (not isinstance(text, str) or len(text) > MAX_TEXT_CHARS):
            raise ValueError("Browser text exceeds the per-object limit.")
        z_order = row.get("z_order", 0)
        if not isinstance(z_order, int) or isinstance(z_order, bool):
            raise ValueError("Browser object z_order must be an integer.")
        confidence = row.get("confidence")
        if confidence is not None and (
            isinstance(confidence, bool) or not isinstance(confidence, (int, float))
        ):
            raise ValueError("Browser object confidence must be a number or null.")
        object_metadata = require_metadata(row.get("metadata", {}), "Browser object metadata")
        object_bounds = bounds
        page = pages_by_id.get(row.get("page_id"))
        if page is None:
            raise ValueError("Browser object refers to an unknown page.")
        page_bounds = page.crop_box or Rect(0, 0, page.width, page.height)
        if not page_bounds.contains(object_bounds, tolerance=1.0):
            raise ValueError("Browser text bounds fall outside the page geometry.")
        objects.append(DocumentObject(
            object_id=row.get("object_id"),
            page_id=row.get("page_id"),
            kind=row.get("kind"),
            bounds=object_bounds,
            source_refs=tuple(refs),
            text=text,
            z_order=z_order,
            editable=False,
            confidence=confidence,
            metadata=object_metadata,
        ))

    return DocumentSnapshot(
        document_id=payload.get("document_id"),
        revision=revision,
        pages=tuple(pages),
        objects=tuple(objects),
        schema_version=schema_version,
        source_sha256=expected_source_sha256,
        metadata={"browser_import": "pdfjs", "read_only": True},
    )


__all__ = ["snapshot_from_browser_dict", "MAX_BROWSER_SNAPSHOT_BYTES"]
