"""Fail-closed writer for staged edits to single-image raster PDF pages.

This is an image-page replacement, not native PDF text editing. The original
PDF bytes are never modified; the function returns a new PDF only after
reopening it and checking structural preservation.
"""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from typing import Any

import numpy as np
import pymupdf
from PIL import Image

from image_cleanup import validate_staged_text_replacement
from pdf_integrity import validate_pdf_preservation


def _single_page_image(doc: pymupdf.Document, page_index: int):
    if isinstance(page_index, bool) or not isinstance(page_index, int):
        raise ValueError("page_index must be an integer")
    if not 0 <= page_index < doc.page_count:
        raise ValueError("page_index is outside the document")
    page = doc[page_index]
    images = page.get_images(full=True)
    xrefs = sorted({int(item[0]) for item in images if item and int(item[0]) > 0})
    if len(xrefs) != 1:
        raise ValueError("page must contain exactly one unique embedded image")
    xref = xrefs[0]
    pix = pymupdf.Pixmap(doc, xref)
    if pix.n not in (1, 3, 4):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    if pix.n == 4:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    samples = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 1:
        rgb = np.repeat(samples, 3, axis=2)
    elif pix.n == 3:
        rgb = samples
    else:
        raise ValueError("embedded image colorspace cannot be normalized safely")
    bgr = np.ascontiguousarray(rgb[:, :, ::-1])
    return page, xref, bgr


def write_staged_raster_replacement(
    original_pdf: bytes,
    *,
    page_index: int,
    source_image_bgr: np.ndarray,
    stage: dict[str, Any],
) -> dict[str, Any]:
    """Write a validated staged replacement into a new PDF byte buffer.

    Scope is intentionally narrow: one page, one unique embedded raster image,
    exact source-pixel match, and unchanged image dimensions. Native text,
    vector artwork, multi-image pages, and shared/ambiguous image layouts fail
    closed rather than being flattened or silently altered.
    """
    if not isinstance(original_pdf, (bytes, bytearray)) or not original_pdf:
        raise ValueError("original_pdf must be non-empty PDF bytes")
    if not isinstance(source_image_bgr, np.ndarray):
        raise ValueError("source_image_bgr must be a numpy image")
    validation = validate_staged_text_replacement(stage, source_image_bgr)
    original = bytes(original_pdf)
    doc = pymupdf.open(stream=original, filetype="pdf")
    try:
        if doc.needs_pass:
            raise ValueError("password-protected PDFs are not supported")
        page, xref, embedded_bgr = _single_page_image(doc, page_index)
        if embedded_bgr.shape != source_image_bgr.shape or not np.array_equal(embedded_bgr, source_image_bgr):
            raise ValueError("source image does not exactly match the selected PDF page image")
        candidate = stage["candidate_image"]
        if candidate.shape != embedded_bgr.shape:
            raise ValueError("replacement image dimensions must match the embedded image")
        rgb = np.ascontiguousarray(candidate[:, :, ::-1])
        encoded = BytesIO()
        Image.fromarray(rgb, mode="RGB").save(encoded, format="PNG")
        # Page.replace_image accepts encoded image bytes directly.  Avoid
        # constructing Pixmap from a stream: that constructor is not available
        # across the PyMuPDF versions supported by CI.
        page.replace_image(xref, stream=encoded.getvalue())
        output = doc.tobytes(garbage=4, deflate=True, clean=True)
    finally:
        doc.close()

    # Reopen and independently validate the written artifact.
    check = pymupdf.open(stream=output, filetype="pdf")
    try:
        if check.page_count <= page_index:
            raise ValueError("written PDF lost the edited page")
        _, _, reopened_bgr = _single_page_image(check, page_index)
        if not np.array_equal(reopened_bgr, candidate):
            raise ValueError("written PDF image does not match the staged replacement")
    finally:
        check.close()

    preservation = validate_pdf_preservation(
        original, output, allow_pages={"images": [page_index + 1]}
    )
    if not preservation.get("valid", False):
        raise ValueError("PDF structural preservation validation failed")
    return {
        "pdf_bytes": output,
        "source_pdf_sha256": sha256(original).hexdigest(),
        "output_pdf_sha256": sha256(output).hexdigest(),
        "source_image_sha256": validation["source_sha256"],
        "candidate_image_sha256": validation["candidate_sha256"],
        "page_index": page_index,
        "operation": "raster_page_image_replacement",
        "edit_class": "image_replacement_not_native_text_edit",
        "preservation": preservation,
        "persisted": True,
        "limitations": [
            "This replaces a raster image; it does not create editable native PDF text.",
            "Pages with multiple unique images or mixed vector/text content are rejected.",
            "Text in the replacement remains pixels unless a separate OCR text layer is added.",
        ],
    }
