#!/usr/bin/env python3
"""Fail-closed structural and visual checks for a saved PDF text edit."""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import unicodedata
from pathlib import Path

import numpy as np
import pymupdf


def compact(value: str) -> str:
    value = unicodedata.normalize("NFKC", value)
    value = re.sub(r"[\u0640\u200B\u200E\u200F\u2060\uFEFF]", "", value)
    return "".join(ch for ch in value if not ch.isspace() and not unicodedata.combining(ch))


def text_spans(page) -> list[dict]:
    spans = []
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            spans.extend(line.get("spans", []))
    return spans


def _pymupdf_contains_expected(page, expected: str) -> bool:
    return compact(expected) in compact(page.get_text("text") or "")


def locate_edit_bounds(page, expected: str) -> pymupdf.Rect:
    expected_compact = compact(expected)
    candidates = []
    for span in text_spans(page):
        if expected_compact and expected_compact in compact(span.get("text", "")):
            candidates.append(pymupdf.Rect(span["bbox"]))
    if not candidates:
        candidates = [pymupdf.Rect(rect) for rect in page.search_for(expected)]
    if not candidates:
        raise ValueError("Could not locate the expected edited text in the saved PDF render.")
    bounds = candidates[0]
    for rect in candidates[1:]:
        bounds |= rect
    return bounds


def _pdfium_bounds(output_path: Path, page_index: int, page, expected: str):
    """Return a unique full-phrase PDFium match and its PyMuPDF-coordinate bounds.

    PDFium character boxes use a bottom-left origin. This conversion is deliberately
    limited to unrotated pages with a zero-origin CropBox identical to the MediaBox;
    unsupported geometry fails closed rather than guessing a pixel mask.
    """
    try:
        import pypdfium2
    except Exception as exc:  # pragma: no cover - dependency is pinned by requirements.txt
        raise ValueError("PDFium fallback is unavailable for exact-text verification.") from exc

    expected_compact = compact(expected)
    if not expected_compact:
        return False, None

    doc = pypdfium2.PdfDocument(str(output_path))
    try:
        pdf_page = doc[page_index]
        textpage = pdf_page.get_textpage()
        try:
            source_indexes = []
            normalized_chars = []
            char_count = int(textpage.count_chars())
            for index in range(char_count):
                fragment = textpage.get_text_range(index, 1) or ""
                for char in fragment:
                    normalized = compact(char)
                    normalized_chars.extend(normalized)
                    source_indexes.extend([index] * len(normalized))
            normalized_text = "".join(normalized_chars)
            starts = []
            offset = normalized_text.find(expected_compact)
            while offset >= 0:
                starts.append(offset)
                offset = normalized_text.find(expected_compact, offset + 1)
            if not starts:
                return False, None
            if len(starts) != 1:
                raise ValueError("The full expected phrase is ambiguous in PDFium text order.")

            start = starts[0]
            matched_indexes = sorted(set(source_indexes[start : start + len(expected_compact)]))
            boxes = []
            for index in matched_indexes:
                box = textpage.get_charbox(index)
                if box and len(box) == 4 and all(math.isfinite(float(v)) for v in box):
                    boxes.append(tuple(float(v) for v in box))
            if not boxes:
                raise ValueError("PDFium found the full phrase but returned no character geometry.")

            if page.rotation != 0:
                raise ValueError("PDFium bounds fallback supports only unrotated pages.")
            media = page.mediabox
            crop = page.cropbox
            if any(abs(a - b) > 0.1 for a, b in zip(media, crop)):
                raise ValueError("PDFium bounds fallback cannot safely map a cropped page.")
            if abs(media.x0) > 0.1 or abs(media.y0) > 0.1:
                raise ValueError("PDFium bounds fallback requires a zero-origin page box.")
            if abs(float(pdf_page.get_width()) - page.rect.width) > 0.1 or abs(
                float(pdf_page.get_height()) - page.rect.height
            ) > 0.1:
                raise ValueError("PDFium and PyMuPDF page dimensions do not align.")

            x0 = min(box[0] for box in boxes)
            bottom = min(box[1] for box in boxes)
            x1 = max(box[2] for box in boxes)
            top = max(box[3] for box in boxes)
            bounds = pymupdf.Rect(x0, page.rect.height - top, x1, page.rect.height - bottom)
            bounds &= page.rect
            if bounds.is_empty or bounds.is_infinite:
                raise ValueError("PDFium phrase bounds are invalid after coordinate conversion.")
            return True, bounds
        finally:
            textpage.close()
            pdf_page.close()
    finally:
        doc.close()


def inspect(source_path: Path, output_path: Path, expected: str, page_index: int = 0) -> dict:
    if not expected.strip():
        raise ValueError("Expected edited text must not be empty.")
    with pymupdf.open(source_path) as source, pymupdf.open(output_path) as output:
        if source.is_repaired or output.is_repaired:
            raise ValueError("Source or saved PDF required implicit repair when opened.")
        if source.page_count != output.page_count:
            raise ValueError(
                f"Page count changed: {source.page_count} -> {output.page_count}."
            )
        if not 0 <= page_index < output.page_count:
            raise ValueError("Target page is outside the PDF.")
        for index in range(source.page_count):
            before_page = source.load_page(index)
            after_page = output.load_page(index)
            if before_page.rotation != after_page.rotation:
                raise ValueError(f"Page {index + 1} rotation changed.")
            for name in ("rect", "mediabox", "cropbox"):
                before_box = getattr(before_page, name)
                after_box = getattr(after_page, name)
                if any(abs(a - b) > 0.1 for a, b in zip(before_box, after_box)):
                    raise ValueError(f"Page {index + 1} {name} changed.")

        source_page = source.load_page(page_index)
        output_page = output.load_page(page_index)
        pymupdf_match = _pymupdf_contains_expected(output_page, expected)
        pdfium_match = False
        pdfium_bounds = None
        bounds_engine = "pymupdf"
        if pymupdf_match:
            try:
                edited_bounds = locate_edit_bounds(output_page, expected)
            except ValueError:
                pdfium_match, pdfium_bounds = _pdfium_bounds(
                    output_path, page_index, output_page, expected
                )
                if not pdfium_match:
                    raise ValueError("Could not locate the full expected phrase in either engine.")
                edited_bounds = pdfium_bounds
                bounds_engine = "pdfium"
            text_engine = "pymupdf"
        else:
            pdfium_match, pdfium_bounds = _pdfium_bounds(
                output_path, page_index, output_page, expected
            )
            if not pdfium_match:
                raise ValueError("Expected edited text is not searchable after reopening.")
            edited_bounds = pdfium_bounds
            text_engine = "pdfium"
            bounds_engine = "pdfium"

        mask_bounds = edited_bounds + (-24, -24, 24, 24)
        mask_bounds &= output_page.rect
        matrix = pymupdf.Matrix(2, 2)
        before_pix = source_page.get_pixmap(matrix=matrix, alpha=False)
        after_pix = output_page.get_pixmap(matrix=matrix, alpha=False)
        if (before_pix.width, before_pix.height, before_pix.n) != (
            after_pix.width, after_pix.height, after_pix.n
        ):
            raise ValueError("Rendered page dimensions changed.")

        before = np.frombuffer(before_pix.samples, dtype=np.uint8).reshape(
            before_pix.height, before_pix.width, before_pix.n
        )[:, :, :3].astype(np.int16)
        after = np.frombuffer(after_pix.samples, dtype=np.uint8).reshape(
            after_pix.height, after_pix.width, after_pix.n
        )[:, :, :3].astype(np.int16)
        mask = np.ones((before_pix.height, before_pix.width), dtype=bool)
        x0 = max(0, math.floor(mask_bounds.x0 * 2))
        x1 = min(before_pix.width, math.ceil(mask_bounds.x1 * 2))
        y0 = max(0, math.floor(mask_bounds.y0 * 2))
        y1 = min(before_pix.height, math.ceil(mask_bounds.y1 * 2))
        mask[y0:y1, x0:x1] = False
        pixel_diff = np.max(np.abs(before - after), axis=2)
        outside = pixel_diff[mask]
        if outside.size == 0:
            raise ValueError("The selected edit region masks the entire page; no integrity check remains.")
        mean_diff = float(outside.mean())
        changed_ratio = float((outside > 8).mean())
        changed_inside_count = int((pixel_diff[~mask] > 8).sum())
        result = {
            "result": "pass",
            "pages": source.page_count,
            "page_index": page_index,
            "repaired": False,
            "expected_text_searchable": True,
            "text_search_engine": text_engine,
            "edit_bounds_engine": bounds_engine,
            "page_geometry_preserved": True,
            "edit_bounds_points": [round(value, 3) for value in edited_bounds],
            "masked_bounds_pixels": [x0, y0, x1, y1],
            "outside_mean_abs_diff": mean_diff,
            "outside_changed_pixel_ratio": changed_ratio,
            "outside_pixel_count": int(outside.size),
            "changed_pixels_inside_edit_region": changed_inside_count,
            "saved_bytes": output_path.stat().st_size,
        }
        if changed_inside_count <= 2:
            result["result"] = "fail"
            raise ValueError(
                "The saved edit has searchable text but no verified visible change: "
                + json.dumps(result, ensure_ascii=False)
            )
        # A 0.1% cap is tight enough to catch a stray rendered text line while
        # allowing tiny antialiasing noise outside the deliberately masked area.
        if mean_diff >= 2.5 or changed_ratio >= 0.001:
            result["result"] = "fail"
            raise ValueError(
                "Pixels outside the edited paragraph exceeded the integrity gate: "
                + json.dumps(result, ensure_ascii=False)
            )
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("expected_text")
    parser.add_argument("--page-index", type=int, default=0)
    args = parser.parse_args()
    try:
        result = inspect(args.source, args.output, args.expected_text, args.page_index)
    except Exception as exc:
        print(json.dumps({"result": "fail", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
