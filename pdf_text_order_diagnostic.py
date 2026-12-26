"""Read-only PDF text-order diagnostics for PyMuPDF and PDFium.

This module compares extracted Unicode and per-character geometry. It does not
rewrite PDFs, infer logical reading order, normalize presentation forms, or
claim that either engine's extraction order is authoritative.
"""
from __future__ import annotations

import importlib
from typing import Any

import pymupdf


MAX_DIAGNOSTIC_CHARS_PER_PAGE = 5_000
MAX_DIAGNOSTIC_TEXT_PER_PAGE = 12_000


def _round_box(box: Any) -> list[float] | None:
    if box is None:
        return None
    try:
        return [round(float(value), 3) for value in box]
    except (TypeError, ValueError):
        return None


def _char_record(char: str, bbox: Any, index: int) -> dict[str, Any]:
    return {
        "index": index,
        "text": char,
        "codepoint": f"U+{ord(char):04X}" if len(char) == 1 else None,
        "bbox": _round_box(bbox),
    }


def _pymupdf_page(page: Any) -> dict[str, Any]:
    text = page.get_text("text", sort=False)
    raw = page.get_text("rawdict", sort=False)
    chars: list[dict[str, Any]] = []
    for block in raw.get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                for item in span.get("chars", []):
                    value = item.get("c", "")
                    if value:
                        chars.append(_char_record(value, item.get("bbox"), len(chars)))
                        if len(chars) >= MAX_DIAGNOSTIC_CHARS_PER_PAGE:
                            break
                if len(chars) >= MAX_DIAGNOSTIC_CHARS_PER_PAGE:
                    break
            if len(chars) >= MAX_DIAGNOSTIC_CHARS_PER_PAGE:
                break
        if len(chars) >= MAX_DIAGNOSTIC_CHARS_PER_PAGE:
            break
    return {
        "text": text[:MAX_DIAGNOSTIC_TEXT_PER_PAGE],
        "text_truncated": len(text) > MAX_DIAGNOSTIC_TEXT_PER_PAGE,
        "_comparison_text": text,
        "characters": chars,
        "character_trace_truncated": len(chars) >= MAX_DIAGNOSTIC_CHARS_PER_PAGE,
    }


def _pdfium_page(page: Any, pdfium: Any) -> dict[str, Any]:
    textpage = page.get_textpage()
    try:
        text = textpage.get_text_range()
        count = min(int(textpage.count_chars()), MAX_DIAGNOSTIC_CHARS_PER_PAGE)
        chars: list[dict[str, Any]] = []
        for index in range(count):
            value = textpage.get_text_range(index, 1)
            if not value:
                continue
            try:
                bbox = textpage.get_charbox(index)
            except Exception:
                bbox = None
            for char in value:
                chars.append(_char_record(char, bbox, len(chars)))
        return {
            "text": text[:MAX_DIAGNOSTIC_TEXT_PER_PAGE],
            "text_truncated": len(text) > MAX_DIAGNOSTIC_TEXT_PER_PAGE,
            "_comparison_text": text,
            "characters": chars,
            "character_trace_truncated": int(textpage.count_chars()) > count,
        }
    finally:
        textpage.close()


def _first_difference(left: str, right: str) -> dict[str, Any] | None:
    for index, (a, b) in enumerate(zip(left, right)):
        if a != b:
            return {
                "index": index,
                "pymupdf": f"U+{ord(a):04X}",
                "pdfium": f"U+{ord(b):04X}",
            }
    if len(left) != len(right):
        return {
            "index": min(len(left), len(right)),
            "pymupdf": f"U+{ord(left[len(right)]):04X}" if len(left) > len(right) else None,
            "pdfium": f"U+{ord(right[len(left)]):04X}" if len(right) > len(left) else None,
        }
    return None


def diagnose_pdf_text_order(pdf_bytes: bytes, max_pages: int = 12) -> dict[str, Any]:
    """Compare PyMuPDF/PDFium text and character traces, without changing bytes."""
    if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("Input must be PDF bytes with a valid PDF header.")
    if not isinstance(max_pages, int) or isinstance(max_pages, bool) or not 1 <= max_pages <= 50:
        raise ValueError("max_pages must be an integer from 1 to 50.")

    try:
        pdfium = importlib.import_module("pypdfium2")
    except Exception as exc:
        pdfium = None
        pdfium_error = f"PDFium is unavailable: {type(exc).__name__}"
    else:
        pdfium_error = None

    try:
        mupdf_doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError("PyMuPDF could not open this PDF.") from exc

    pages: list[dict[str, Any]] = []
    try:
        total_pages = len(mupdf_doc)
        if total_pages > max_pages:
            raise ValueError(f"PDF has {total_pages} pages; diagnostic limit is {max_pages}.")
        pdfium_doc = None
        if pdfium is not None:
            try:
                pdfium_doc = pdfium.PdfDocument(pdf_bytes)
            except Exception as exc:
                pdfium_error = f"PDFium could not open this PDF: {type(exc).__name__}"

        try:
            for page_index in range(total_pages):
                mupdf_data = _pymupdf_page(mupdf_doc[page_index])
                pdfium_data = None
                if pdfium_doc is not None:
                    try:
                        pdfium_page = pdfium_doc[page_index]
                        try:
                            pdfium_data = _pdfium_page(pdfium_page, pdfium)
                        finally:
                            pdfium_page.close()
                    except Exception as exc:
                        pdfium_error = f"PDFium failed on page {page_index + 1}: {type(exc).__name__}"
                mupdf_text = mupdf_data.pop("_comparison_text")
                pdfium_text = (
                    pdfium_data.pop("_comparison_text") if pdfium_data else None
                )
                pages.append({
                    "page": page_index + 1,
                    "pymupdf": mupdf_data,
                    "pdfium": pdfium_data,
                    "comparison": {
                        "exact_text_match": (
                            mupdf_text == pdfium_text if pdfium_text is not None else None
                        ),
                        "first_codepoint_difference": (
                            _first_difference(mupdf_text, pdfium_text)
                            if pdfium_text is not None else None
                        ),
                    },
                })
        finally:
            if pdfium_doc is not None:
                pdfium_doc.close()
    finally:
        mupdf_doc.close()

    return {
        "schema_version": 1,
        "mode": "read_only_text_order_diagnostic",
        "pdf_modified": False,
        "unicode_normalization_applied": False,
        "logical_order_claimed": False,
        "engines": {
            "pymupdf": {"available": True, "version": getattr(pymupdf, "VersionBind", None)},
            "pdfium": {"available": pdfium is not None and pdfium_error is None, "error": pdfium_error},
        },
        "page_count": len(pages),
        "pages": pages,
    }
