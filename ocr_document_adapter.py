"""Read-only adapter that imports OCR lines into Alfalqi's canonical document model.

OCR coordinates arrive in rendered-image pixels. This adapter converts them to
unrotated CropBox-local PDF points, retains word-level evidence as metadata,
and never grants edit permission to recognized text.
"""
from __future__ import annotations

from hashlib import sha256
from itertools import islice
import json
import math
import re
from typing import Any, Iterable
from uuid import NAMESPACE_URL, uuid5

from document_model import (
    DocumentObject,
    DocumentPage,
    DocumentSnapshot,
    EngineObjectRef,
    Rect,
    stable_object_id,
)

MAX_PAGES = 500
MAX_LINES = 50_000
MAX_WORDS_PER_LINE = 1_000
MAX_WORDS_PER_DOCUMENT = 250_000
MAX_TEXT_CHARS = 10_000
MAX_TEXT_CHARS_PER_DOCUMENT = 5_000_000
SUPPORTED_ENGINES = {
    "tesseract", "paddleocr", "easyocr", "surya", "paddleocr_vl", "alfalqi", "pymupdf"
}


def _finite_positive(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite positive number.")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be a finite positive number.") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be a finite positive number.")
    return number


def _digest(value: Any) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    )
    return sha256(encoded.encode("utf-8")).hexdigest()


def _engine_name(value: Any, fallback: Any = None) -> str:
    aliases = {
        "native-pdf-text": "pymupdf",
        "pdf-text": "pymupdf",
        "hybrid": "alfalqi",
        "region_fusion": "alfalqi",
        "ensemble": "alfalqi",
        "tesseract_retry": "tesseract",
    }
    for candidate in (value, fallback):
        name = str(candidate or "").strip().lower()
        if name in aliases:
            return aliases[name]
        if name in SUPPORTED_ENGINES:
            return name
    return "alfalqi"


def _confidence(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number < 0 or number > 100:
        return None
    # OCR APIs in this repository use 0..100. Some optional workers return
    # normalized 0..1 scores; retain those without scaling them twice.
    return number if number <= 1 else number / 100.0


def _pixel_rect(box: Any, image_width: float, image_height: float) -> Rect | None:
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    values = []
    for value in box:
        if isinstance(value, bool):
            return None
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if not math.isfinite(number):
            return None
        values.append(number)
    x0, y0, x1, y1 = values
    x0, x1 = max(0.0, min(image_width, x0)), max(0.0, min(image_width, x1))
    y0, y1 = max(0.0, min(image_height, y0)), max(0.0, min(image_height, y1))
    if x1 <= x0 or y1 <= y0:
        return None
    return Rect(x0, y0, x1, y1)


def _unrotate_rect(rect: Rect, page_width: float, page_height: float, rotation: int) -> Rect:
    """Map rendered-page points back to unrotated CropBox-local PDF points."""
    if rotation == 0:
        values = (rect.x0, rect.y0, rect.x1, rect.y1)
    elif rotation == 90:
        values = (rect.y0, page_height - rect.x1, rect.y1, page_height - rect.x0)
    elif rotation == 180:
        values = (
            page_width - rect.x1, page_height - rect.y1,
            page_width - rect.x0, page_height - rect.y0,
        )
    else:  # 270
        values = (page_width - rect.y1, rect.x0, page_width - rect.y0, rect.x1)

    x0, y0, x1, y1 = values
    x0 = max(0.0, min(page_width, x0))
    x1 = max(0.0, min(page_width, x1))
    y0 = max(0.0, min(page_height, y0))
    y1 = max(0.0, min(page_height, y1))
    if x1 <= x0 or y1 <= y0:
        raise ValueError("OCR geometry falls outside the canonical page bounds.")
    return Rect(x0, y0, x1, y1)


def _to_page_rect(
    box: Any,
    *,
    image_width: float,
    image_height: float,
    render_width_points: float,
    render_height_points: float,
    page_width_points: float,
    page_height_points: float,
    rotation: int,
) -> Rect | None:
    pixels = _pixel_rect(box, image_width, image_height)
    if pixels is None:
        return None
    rendered = Rect(
        pixels.x0 * render_width_points / image_width,
        pixels.y0 * render_height_points / image_height,
        pixels.x1 * render_width_points / image_width,
        pixels.y1 * render_height_points / image_height,
    )
    try:
        return _unrotate_rect(rendered, page_width_points, page_height_points, rotation)
    except ValueError:
        return None


def _page_uuid(document_id: str, page_index: int) -> str:
    return str(uuid5(NAMESPACE_URL, f"alfqi:{document_id}:page:{page_index}"))


def ocr_pages_to_snapshot(
    pages: Iterable[dict[str, Any]],
    *,
    source_sha256: str,
    revision: int = 0,
) -> DocumentSnapshot:
    """Convert OCR results for a PDF into a deterministic, read-only snapshot.

    Each page entry uses the same fields returned by /api/ocr/pdf, plus
    crop_width_points, crop_height_points, and rotation. width_points and
    height_points describe the rendered (possibly rotated) page dimensions.
    """
    if not isinstance(source_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", source_sha256):
        raise ValueError("source_sha256 must be a 64-character lowercase SHA-256 digest.")
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
        raise ValueError("revision must be a non-negative integer.")

    # Bound iterator consumption before materializing input; a lazy or unbounded
    # page source must not bypass the document page limit during list conversion.
    page_rows = list(islice(iter(pages), MAX_PAGES + 1))
    if not page_rows or len(page_rows) > MAX_PAGES:
        raise ValueError(f"pages must contain between 1 and {MAX_PAGES} entries.")

    document_id = str(uuid5(NAMESPACE_URL, "alfaqi:pdf:sha256:" + source_sha256))
    document_pages: list[DocumentPage] = []
    objects: list[DocumentObject] = []
    skipped_lines = 0
    processed_lines = 0
    skipped_words = 0
    imported_words = 0
    imported_text_chars = 0
    skipped_text_chars = 0

    for expected_index, entry in enumerate(page_rows):
        if not isinstance(entry, dict):
            raise ValueError("Each OCR page entry must be an object.")
        page_number = entry.get("page", expected_index + 1)
        if isinstance(page_number, bool) or not isinstance(page_number, int) or page_number != expected_index + 1:
            raise ValueError("OCR page numbers must be contiguous and start at 1.")

        render_width = _finite_positive(entry.get("width_points"), "width_points")
        render_height = _finite_positive(entry.get("height_points"), "height_points")
        rotation = entry.get("rotation", 0)
        if isinstance(rotation, bool) or not isinstance(rotation, int) or rotation not in {0, 90, 180, 270}:
            raise ValueError("rotation must be one of 0, 90, 180, 270.")

        default_page_width = render_height if rotation in {90, 270} else render_width
        default_page_height = render_width if rotation in {90, 270} else render_height
        page_width = _finite_positive(entry.get("crop_width_points", default_page_width), "crop_width_points")
        page_height = _finite_positive(entry.get("crop_height_points", default_page_height), "crop_height_points")

        ocr = entry.get("ocr")
        if not isinstance(ocr, dict):
            raise ValueError("Each OCR page must include an OCR result object.")
        image_width = _finite_positive(ocr.get("image_width"), "image_width")
        image_height = _finite_positive(ocr.get("image_height"), "image_height")
        lines = ocr.get("lines", [])
        if not isinstance(lines, list):
            raise ValueError("OCR lines must be a list.")
        if len(lines) > MAX_LINES or processed_lines + len(lines) > MAX_LINES:
            raise ValueError(f"OCR output exceeds the {MAX_LINES}-line document limit.")
        processed_lines += len(lines)

        page_index = expected_index
        page_id = _page_uuid(document_id, page_index)
        page_metadata = {
            "source_engine": "ocr",
            "ocr_engine": str(ocr.get("engine") or "unknown"),
            "coordinate_space": "unrotated-cropbox-top-left-points",
            "render_width_points": render_width,
            "render_height_points": render_height,
            "image_width": image_width,
            "image_height": image_height,
            "quality_assessment": ocr.get("quality_assessment"),
            "layout": ocr.get("layout"),
            "engines": ocr.get("engines"),
            "rotation_mapping": "rendered_pixels_to_unrotated_cropbox",
        }
        document_pages.append(DocumentPage(
            page_id=page_id,
            index=page_index,
            width=page_width,
            height=page_height,
            rotation=rotation,
            crop_box=Rect(0, 0, page_width, page_height),
            metadata=page_metadata,
        ))

        root_engine = _engine_name(ocr.get("engine"))
        for line_index, line in enumerate(lines):
            if not isinstance(line, dict):
                skipped_lines += 1
                continue
            text = str(line.get("text") or "").strip()
            if not text:
                skipped_lines += 1
                continue
            if len(text) > MAX_TEXT_CHARS:
                skipped_lines += 1
                skipped_text_chars += len(text)
                continue
            if imported_text_chars + len(text) > MAX_TEXT_CHARS_PER_DOCUMENT:
                skipped_lines += 1
                skipped_text_chars += len(text)
                continue
            bounds = _to_page_rect(
                line.get("bbox"),
                image_width=image_width,
                image_height=image_height,
                render_width_points=render_width,
                render_height_points=render_height,
                page_width_points=page_width,
                page_height_points=page_height,
                rotation=rotation,
            )
            if bounds is None:
                skipped_lines += 1
                continue
            imported_text_chars += len(text)

            line_engine = _engine_name(line.get("engine"), root_engine)
            raw_words = line.get("words", [])
            word_metadata: list[dict[str, Any]] = []
            if isinstance(raw_words, list):
                line_word_limit = min(
                    MAX_WORDS_PER_LINE,
                    max(0, MAX_WORDS_PER_DOCUMENT - imported_words),
                )
                selected_words = raw_words[:line_word_limit]
                skipped_words += max(0, len(raw_words) - len(selected_words))
                for word_index, word in enumerate(selected_words):
                    if not isinstance(word, dict):
                        skipped_words += 1
                        continue
                    word_text = str(word.get("text") or "").strip()
                    if not word_text:
                        skipped_words += 1
                        continue
                    word_bounds = _to_page_rect(
                        word.get("bbox"),
                        image_width=image_width,
                        image_height=image_height,
                        render_width_points=render_width,
                        render_height_points=render_height,
                        page_width_points=page_width,
                        page_height_points=page_height,
                        rotation=rotation,
                    )
                    if word_bounds is None:
                        skipped_words += 1
                        continue
                    if len(word_text) > MAX_TEXT_CHARS:
                        skipped_words += 1
                        skipped_text_chars += len(word_text)
                        continue
                    if imported_text_chars + len(word_text) > MAX_TEXT_CHARS_PER_DOCUMENT:
                        skipped_words += 1
                        skipped_text_chars += len(word_text)
                        continue
                    imported_text_chars += len(word_text)
                    word_metadata.append({
                        "index": word_index,
                        "text": word_text,
                        "bounds": word_bounds.to_dict(),
                        "confidence": _confidence(word.get("confidence")),
                    })
                    imported_words += 1

            layout = ocr.get("layout")
            layout_direction = layout.get("direction") if isinstance(layout, dict) else None
            metadata = {
                "source_engine": line_engine,
                "source_line_index": line_index,
                "reading_order": line.get("reading_order", line_index),
                "direction": line.get("direction") or layout_direction,
                "column": line.get("column"),
                "region": line.get("region"),
                "words": word_metadata,
                "visual_style": line.get("visual_style"),
                "engine_selection": ocr.get("engine_selection"),
                "provenance_note": "OCR recognition evidence; not native PDF text.",
            }
            confidence = _confidence(line.get("confidence"))
            fingerprint = _digest({
                "text": text,
                "bounds": bounds.to_dict(),
                "confidence": confidence,
                "engine": line_engine,
                "words": word_metadata,
            })
            source_ref = EngineObjectRef(
                line_engine,
                f"page:{page_index}/line:{line_index}",
                fingerprint,
            )
            objects.append(DocumentObject(
                object_id=stable_object_id(document_id, page_id, source_ref),
                page_id=page_id,
                kind="text",
                bounds=bounds,
                source_refs=(source_ref,),
                text=text,
                z_order=len(objects),
                editable=False,
                confidence=confidence,
                metadata=metadata,
            ))

    return DocumentSnapshot(
        document_id=document_id,
        revision=revision,
        pages=tuple(document_pages),
        objects=tuple(objects),
        source_sha256=source_sha256,
        metadata={
            "import_engine": "ocr",
            "source_type": "pdf",
            "read_only": True,
            "ocr_adapter_version": "1.0",
            "skipped_lines": skipped_lines,
            "imported_words": imported_words,
            "skipped_words": skipped_words,
            "imported_text_chars": imported_text_chars,
            "skipped_text_chars": skipped_text_chars,
        },
    )


__all__ = ["ocr_pages_to_snapshot"]
