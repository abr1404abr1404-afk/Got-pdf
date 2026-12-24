"""Create a verified, invisible OCR text layer over raster PDF pages.

Adds searchable text without changing the visible page image. This is an OCR
layer, not recovery of original editable PDF text.
"""
from __future__ import annotations
from hashlib import sha256
from pathlib import Path
import re
from typing import Any
import pymupdf
from pdf_integrity import validate_pdf_preservation

MAX_OCR_ITEMS = 20_000
MAX_TEXT_CHARS = 500_000

def _normalized(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()

def add_verified_ocr_text_layer(original_pdf: bytes, *, page_index: int,
                                words: list[dict[str, Any]], font_path: str) -> dict[str, Any]:
    """Add invisible OCR text; all boxes use PDF page-point coordinates."""
    if not isinstance(original_pdf, (bytes, bytearray)) or not original_pdf:
        raise ValueError("original_pdf must be non-empty PDF bytes")
    if not isinstance(words, list) or not words or len(words) > MAX_OCR_ITEMS:
        raise ValueError("words must contain between 1 and 20000 OCR items")
    prepared, expected_parts = [], []
    for index, item in enumerate(words):
        if not isinstance(item, dict) or set(item) != {"text", "bbox"}:
            raise ValueError(f"OCR item {index} must contain exactly text and bbox")
        text = item["text"]
        bbox = item["bbox"]
        if not isinstance(text, str) or not text.strip() or len(text) > 2000:
            raise ValueError(f"OCR item {index} has empty or oversized text")
        if (not isinstance(bbox, (list, tuple)) or len(bbox) != 4 or
            any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in bbox)):
            raise ValueError(f"OCR item {index} has invalid bbox")
        rect = pymupdf.Rect(*[float(v) for v in bbox])
        if not all(abs(float(v)) < 1e7 for v in bbox) or rect.is_empty or not rect.is_valid:
            raise ValueError(f"OCR item {index} has invalid geometry")
        prepared.append((text, rect))
        expected_parts.append(text)
    font = Path(font_path) if isinstance(font_path, str) else None
    if font is None or not font.is_file():
        raise ValueError("font_path must reference an existing local font file")
    expected = " ".join(expected_parts)
    if len(expected) > MAX_TEXT_CHARS:
        raise ValueError("OCR text exceeds the 500000-character limit")
    original = bytes(original_pdf)
    doc = pymupdf.open(stream=original, filetype="pdf")
    try:
        if doc.needs_pass:
            raise ValueError("password-protected PDFs are not supported")
        if isinstance(page_index, bool) or not isinstance(page_index, int) or not 0 <= page_index < doc.page_count:
            raise ValueError("page_index is outside the document")
        page = doc[page_index]
        for text, rect in prepared:
            if not page.rect.contains(rect):
                raise ValueError("OCR word bbox must be fully inside the page")
            # Fit the invisible text to both the supplied box width and
            # height.  A height-only font size can overflow long words even
            # when the caller supplies a generous rectangle.
            font_metrics = pymupdf.Font(fontfile=str(font))
            width_at_one_point = max(font_metrics.text_length(text, fontsize=1), 0.01)
            fitted_size = min(
                72.0,
                rect.height * 0.62,
                (rect.width * 0.90) / width_at_one_point,
            )
            if fitted_size < 4:
                raise ValueError("OCR text does not fit its supplied bounding box")
            inserted = page.insert_textbox(
                rect, text, fontfile=str(font),
                fontsize=fitted_size,
                align=pymupdf.TEXT_ALIGN_RIGHT, render_mode=3, overlay=True,
            )
            if inserted < 0:
                raise ValueError("OCR text does not fit its supplied bounding box")
        output = doc.tobytes(garbage=4, deflate=True, clean=True)
    finally:
        doc.close()
    check = pymupdf.open(stream=output, filetype="pdf")
    try:
        extracted = check[page_index].get_text("text", sort=False)
    finally:
        check.close()
    normalized_actual = _normalized(extracted)
    cursor = 0
    for token in expected_parts:
        token_norm = _normalized(token)
        found = normalized_actual.find(token_norm, cursor)
        if found < 0:
            raise ValueError("OCR text layer failed round-trip extraction verification")
        cursor = found + len(token_norm)
    preservation = validate_pdf_preservation(
        original, output, allow_pages={"fonts": [page_index + 1]}
    )
    if not preservation.get("valid", False):
        raise ValueError("PDF structural preservation validation failed")
    return {
        "pdf_bytes": output,
        "source_pdf_sha256": sha256(original).hexdigest(),
        "output_pdf_sha256": sha256(output).hexdigest(),
        "page_index": page_index,
        "ocr_items": len(prepared),
        "verified_text_chars": len(expected),
        "round_trip_extraction_verified": True,
        "visible_page_image_preserved_by_design": True,
        "operation": "invisible_ocr_text_layer",
        "edit_class": "searchable_ocr_layer_not_native_text_edit",
        "preservation": preservation,
        "limitations": [
            "OCR recognition accuracy and confidence are not evaluated by this writer.",
            "The added text is invisible OCR text, not the original PDF text objects.",
            "Text order follows caller-supplied word order and may need reading-order correction.",
            "The local font must contain required glyphs; unsupported glyphs fail round-trip verification.",
        ],
    }
