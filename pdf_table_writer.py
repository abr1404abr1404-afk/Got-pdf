"""Experimental, conservative writer for replacing text in an existing PDF table cell.

Only isolated cells on unpainted white backgrounds are supported. The writer
preserves vector graphics (including table rules), rejects intersecting images
or drawings, and never modifies the caller's input bytes. Arabic-only text is
shaped by PyMuPDF's Story/HTML path with an explicitly supplied local font.
Mixed-script, empty, ambiguous, or non-fitting cells remain manual-review only.

This adapter is intentionally not wired into the UI or production API yet.
"""
from __future__ import annotations

import html
import os
import re
from statistics import median
from typing import Any

import fitz


_ARABIC_RE = re.compile(r"[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_MIN_INSET = 2.0
_MIN_FONT_SIZE = 6.0
_MAX_FONT_SIZE = 18.0


class TableCellWriteError(ValueError):
    """Raised when a table cell cannot be rewritten without guessing."""


def _rect(values: Any, name: str) -> fitz.Rect:
    try:
        result = fitz.Rect(values)
    except Exception as exc:
        raise TableCellWriteError(f"{name} must be a valid rectangle.") from exc
    if not all(map(lambda value: value == value and abs(value) != float("inf"), result)):
        raise TableCellWriteError(f"{name} coordinates must be finite.")
    if result.is_empty or result.is_infinite:
        raise TableCellWriteError(f"{name} must have positive area.")
    return result


def _spans(page: fitz.Page) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    data = page.get_text("dict")
    for block in data.get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = str(span.get("text", ""))
                if text.strip():
                    result.append({
                        "text": text,
                        "bbox": fitz.Rect(span["bbox"]),
                        "size": float(span.get("size", 10.0)),
                    })
    return result


def _intersects(a: fitz.Rect, b: fitz.Rect) -> bool:
    intersection = a & b
    return not intersection.is_empty and not intersection.is_infinite


def _script(text: str) -> str:
    has_arabic = bool(_ARABIC_RE.search(text))
    has_latin = bool(_LATIN_RE.search(text))
    if has_arabic and has_latin:
        return "mixed"
    return "arabic" if has_arabic else "latin"


def _verify_font(font_path: str, text: str) -> None:
    if not isinstance(font_path, str) or not font_path or not os.path.isfile(font_path):
        raise TableCellWriteError("A local font file is required.")
    try:
        font = fitz.Font(fontfile=font_path)
        missing = [char for char in text if not char.isspace() and font.has_glyph(ord(char)) == 0]
    except Exception as exc:
        raise TableCellWriteError("The selected local font could not be inspected.") from exc
    if missing:
        raise TableCellWriteError("The selected font does not contain every character in the replacement text.")


def _verify_pixels_outside_cell(
    source_pdf: bytes, output_pdf: bytes, page_number: int, cell: fitz.Rect,
) -> None:
    """Reject any rendered change outside the selected cell on every page.

    Rendering is intentionally capped per page: unusually large pages are
    sent to manual review rather than consuming unbounded memory. Pages are
    compared sequentially so memory use does not grow with document length.
    """
    try:
        before_doc = fitz.open(stream=source_pdf, filetype="pdf")
        after_doc = fitz.open(stream=output_pdf, filetype="pdf")
        try:
            if before_doc.page_count != after_doc.page_count:
                raise TableCellWriteError("Round-trip validation detected a page-count change.")
            if not isinstance(page_number, int) or not 0 <= page_number < before_doc.page_count:
                raise TableCellWriteError("Pixel validation page number is outside the document.")
            for index in range(before_doc.page_count):
                before_page = before_doc[index]
                after_page = after_doc[index]
                before_pix = before_page.get_pixmap(matrix=fitz.Matrix(1, 1), alpha=False)
                after_pix = after_page.get_pixmap(matrix=fitz.Matrix(1, 1), alpha=False)
                if (before_pix.width, before_pix.height, before_pix.n) != (
                    after_pix.width, after_pix.height, after_pix.n
                ):
                    raise TableCellWriteError("Rendered page dimensions changed; manual review is required.")
                if before_pix.width * before_pix.height > 20_000_000:
                    raise TableCellWriteError(
                        "Page is too large for bounded pixel verification; manual review is required."
                    )
                channels = before_pix.n
                row_bytes = before_pix.width * channels
                if index == page_number:
                    x0 = max(0, int(cell.x0 - before_page.rect.x0))
                    y0 = max(0, int(cell.y0 - before_page.rect.y0))
                    x1 = min(before_pix.width, int(cell.x1 - before_page.rect.x0 + 0.999999))
                    y1 = min(before_pix.height, int(cell.y1 - before_page.rect.y0 + 0.999999))
                else:
                    x0, y0, x1, y1 = 0, 0, 0, 0
                before_samples = memoryview(before_pix.samples)
                after_samples = memoryview(after_pix.samples)
                for y in range(before_pix.height):
                    row_start = y * row_bytes
                    if y < y0 or y >= y1:
                        if before_samples[row_start:row_start + row_bytes] != after_samples[row_start:row_start + row_bytes]:
                            raise TableCellWriteError(
                                "Pixel validation detected a visible change outside the selected cell."
                            )
                        continue
                    left_end = row_start + x0 * channels
                    right_start = row_start + x1 * channels
                    if before_samples[row_start:left_end] != after_samples[row_start:left_end] or (
                        before_samples[right_start:row_start + row_bytes]
                        != after_samples[right_start:row_start + row_bytes]
                    ):
                        raise TableCellWriteError(
                            "Pixel validation detected a visible change outside the selected cell."
                        )
        finally:
            before_doc.close()
            after_doc.close()
    except TableCellWriteError:
        raise
    except Exception as exc:
        raise TableCellWriteError("Rendered pixel validation could not be completed safely.") from exc


def replace_existing_table_cell_text(
    source_pdf: bytes,
    *,
    page_number: int,
    cell_bbox: tuple[float, float, float, float] | list[float],
    replacement_text: str,
    font_path: str,
    source_strategy: str = "lines",
    confirm_layout: bool = False,
) -> dict[str, Any]:
    """Return a new PDF with one existing cell's text replaced.

    Coordinates use PyMuPDF page coordinates (points, top-left origin).
    This is a deliberately narrow experimental route: caller confirmation is
    mandatory, the cell must already contain text, and no layout is inferred.
    """
    if confirm_layout is not True:
        raise TableCellWriteError("Explicit layout confirmation is required.")
    if source_strategy != "lines":
        raise TableCellWriteError("Only line-detected bordered tables are supported.")
    if not isinstance(source_pdf, bytes) or not source_pdf.startswith(b"%PDF-"):
        raise TableCellWriteError("A valid PDF byte stream is required.")
    if not isinstance(replacement_text, str) or not replacement_text.strip():
        raise TableCellWriteError("Replacement text must not be empty.")
    if len(replacement_text) > 10_000:
        raise TableCellWriteError("Replacement text exceeds the cell limit.")
    if not isinstance(page_number, int) or isinstance(page_number, bool) or page_number < 0:
        raise TableCellWriteError("page_number must be a non-negative integer.")

    script = _script(replacement_text)
    if script == "mixed":
        raise TableCellWriteError("Mixed Arabic/Latin replacement requires manual review.")
    _verify_font(font_path, replacement_text)

    try:
        document = fitz.open(stream=source_pdf, filetype="pdf")
    except Exception as exc:
        raise TableCellWriteError("The PDF could not be opened.") from exc
    try:
        if document.needs_pass:
            raise TableCellWriteError("Password-protected PDFs are not supported.")
        if page_number >= document.page_count:
            raise TableCellWriteError("page_number is outside the document.")
        page = document[page_number]
        cell = _rect(cell_bbox, "cell_bbox")
        page_rect = page.rect
        if not page_rect.contains(cell):
            raise TableCellWriteError("The cell must lie entirely inside the page.")
        if cell.width <= 2 * _MIN_INSET or cell.height <= 2 * _MIN_INSET:
            raise TableCellWriteError("The cell is too small for a safe inset.")

        # Keep a small margin so the redaction cannot erase the table borders.
        target = fitz.Rect(
            cell.x0 + _MIN_INSET, cell.y0 + _MIN_INSET,
            cell.x1 - _MIN_INSET, cell.y1 - _MIN_INSET,
        )

        before_spans = _spans(page)
        intersecting = [span for span in before_spans if _intersects(span["bbox"], target)]
        if not intersecting:
            raise TableCellWriteError("The selected cell contains no existing text to replace.")
        if any(not target.contains(span["bbox"]) for span in intersecting):
            raise TableCellWriteError("Text crosses the cell's safe inset; manual review is required.")

        # Do not paint over images or other vector artwork inside the cell.
        for xref in page.get_images(full=True):
            for image_rect in page.get_image_rects(xref[0]):
                if _intersects(fitz.Rect(image_rect), target):
                    raise TableCellWriteError("An image intersects the cell; manual review is required.")
        for drawing in page.get_drawings():
            drawing_rect = drawing.get("rect")
            if drawing_rect and _intersects(fitz.Rect(drawing_rect), target):
                raise TableCellWriteError("Vector artwork intersects the cell; manual review is required.")

        # Restrict this first writer to plain white page cells. A background
        # image/fill cannot be reconstructed safely by a text-only replacement.
        font_size = min(_MAX_FONT_SIZE, max(_MIN_FONT_SIZE, median(
            span["size"] for span in intersecting
        )))
        _verify_font(font_path, replacement_text)

        font_name = "TableCellLocalFont"
        font_file = os.path.basename(font_path)
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,180}", font_file):
            raise TableCellWriteError("The selected font filename is not supported.")
        archive = fitz.Archive(os.path.dirname(os.path.abspath(font_path)))
        css = (
            f"@font-face {{ font-family: {font_name}; src: url('{font_file}'); }}\n"
            f"p {{ font-family: {font_name}; font-size: {font_size:.2f}pt; "
            "line-height: 1.15; margin: 0; padding: 0; }}"
        )
        direction = "rtl" if script == "arabic" else "ltr"
        alignment = "right" if script == "arabic" else "left"
        markup = (
            f'<p dir="{direction}" style="text-align:{alignment}">'
            f"{html.escape(replacement_text)}"
            "</p>"
        )

        page.add_redact_annot(target, fill=(1, 1, 1), cross_out=False)
        # images=0 and graphics=0 preserve existing images and vector graphics;
        # text=0 removes only text intersecting the explicit cell inset.
        page.apply_redactions(images=0, graphics=0, text=0)
        spare_height, scale = page.insert_htmlbox(
            target, markup, css=css, archive=archive, scale_low=1.0,
        )
        if spare_height < 0 or scale < 0.999:
            raise TableCellWriteError("Replacement text does not fit without shrinking; manual review is required.")

        output = document.tobytes(garbage=4, deflate=True)
    finally:
        document.close()

    # Verify visible pixels outside the selected cell before trusting text
    # extraction. If bounded rendering cannot prove this, reject the output.
    _verify_pixels_outside_cell(source_pdf, output, page_number, cell)

    # Re-open the produced bytes and verify that text outside the cell is
    # unchanged and that the target cell contains extractable replacement text.
    try:
        check = fitz.open(stream=output, filetype="pdf")
        try:
            check_page = check[page_number]
            after_spans = _spans(check_page)
            outside_before = sorted(
                (span["text"], tuple(round(v, 2) for v in span["bbox"]))
                for span in before_spans if not _intersects(span["bbox"], target)
            )
            outside_after = sorted(
                (span["text"], tuple(round(v, 2) for v in span["bbox"]))
                for span in after_spans if not _intersects(span["bbox"], target)
            )
            if outside_before != outside_after:
                raise TableCellWriteError("Round-trip validation detected changes outside the selected cell.")
            target_spans = [span for span in after_spans if _intersects(span["bbox"], target)]
            if not target_spans or not any(span["text"].strip() for span in target_spans):
                raise TableCellWriteError("Round-trip validation could not find replacement text in the cell.")
            if script == "latin" and not any(replacement_text in span["text"] for span in target_spans):
                raise TableCellWriteError("Round-trip text extraction did not match the replacement.")
        finally:
            check.close()
    except TableCellWriteError:
        raise
    except Exception as exc:
        raise TableCellWriteError("The saved PDF failed round-trip validation.") from exc

    return {
        "pdf_bytes": output,
        "page_number": page_number,
        "cell_bbox": tuple(float(value) for value in cell),
        "script": script,
        "font_size": float(font_size),
        "source_modified": False,
        "review_required": True,
        "validation": "reopened; outside-cell text unchanged; replacement text present",
    }


__all__ = ["TableCellWriteError", "replace_existing_table_cell_text"]
