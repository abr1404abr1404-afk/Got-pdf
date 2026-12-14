#!/usr/bin/env python3
"""Exercise both Word export paths on a real public Arabic legal PDF."""
from __future__ import annotations

import io
import math
import json
import os
import re
import subprocess
import tempfile
import unicodedata
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pymupdf
from docx import Document
from docx.oxml.table import CT_Tbl
from docx.oxml.ns import qn
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from fastapi.testclient import TestClient

from document_export import create_docx
from pdf_to_docx import analyze_pdf_docx_quality, create_ocr_docx
import main

ROOT = Path("tests/e2e")
FIXTURE = ROOT / "fixtures" / "real-dubai-law.pdf"
OUT = ROOT / "artifacts"
OUT.mkdir(parents=True, exist_ok=True)


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFC", value or "")
    value = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", value)
    return re.sub(r"\s+", "", value)


def cer(reference: str, actual: str) -> float | None:
    a, b = normalize(reference), normalize(actual)
    if not a:
        return None
    prev = list(range(len(b) + 1))
    for i, char_a in enumerate(a, 1):
        cur = [i]
        for j, char_b in enumerate(b, 1):
            cur.append(min(cur[-1] + 1, prev[j] + 1, prev[j - 1] + (char_a != char_b)))
        prev = cur
    return round(prev[-1] / len(a), 4)


def merge_native_same_baseline(lines: list[dict]) -> list[dict]:
    """Join PDF text fragments sharing one baseline without merging separate columns."""
    groups: list[dict] = []
    for line in sorted(lines, key=lambda item: (
        float((item.get("bbox") or [0, 0, 0, 0])[1]),
        float((item.get("bbox") or [0, 0, 0, 0])[0]),
    )):
        box = line.get("bbox") or [0, 0, 0, 0]
        x0, y0, x1, y1 = [float(value) for value in box]
        best = None
        for group in groups:
            if group["column"] != line.get("column", 1) or group["region"] != line.get("region"):
                continue
            overlap = max(0.0, min(y1, group["y1"]) - max(y0, group["y0"]))
            min_height = max(1.0, min(y1 - y0, group["y1"] - group["y0"]))
            center_gap = abs((y0 + y1) / 2 - group["center_y"])
            if overlap / min_height >= 0.55 or center_gap <= max(2.0, min_height * 0.22):
                best = group
                break
        if best is None:
            groups.append({
                "items": [line], "x0": x0, "y0": y0, "x1": x1, "y1": y1,
                "center_y": (y0 + y1) / 2,
                "column": line.get("column", 1), "region": line.get("region"),
            })
        else:
            best["items"].append(line)
            best["x0"] = min(best["x0"], x0)
            best["y0"] = min(best["y0"], y0)
            best["x1"] = max(best["x1"], x1)
            best["y1"] = max(best["y1"], y1)
            best["center_y"] = (best["y0"] + best["y1"]) / 2
    merged = []
    for group in groups:
        ordered = sorted(group["items"], key=lambda item: float((item.get("bbox") or [0, 0, 0, 0])[0]), reverse=True)
        text = " ".join(str(item.get("text", "")).strip() for item in ordered).strip()
        if not text:
            continue
        item = dict(ordered[0])
        item["text"] = text
        item["bbox"] = [round(group["x0"]), round(group["y0"]), round(group["x1"]), round(group["y1"])]
        item["reading_order"] = min(int(value.get("reading_order", 0) or 0) for value in ordered)
        merged.append(item)
    return sorted(merged, key=lambda item: int(item.get("reading_order", 0) or 0))


def render_docx_metrics(data: bytes, source_page: pymupdf.Page) -> dict:
    """Round-trip DOCX through LibreOffice and measure page count and physical size."""
    with tempfile.TemporaryDirectory(prefix="alfalqi-docx-render-") as temp:
        root = Path(temp)
        input_path = root / "candidate.docx"
        output_dir = root / "out"
        profile = root / "lo-profile"
        output_dir.mkdir()
        input_path.write_bytes(data)
        result = subprocess.run(
            ["libreoffice", f"-env:UserInstallation={profile.as_uri()}",
             "--headless", "--convert-to", "pdf", "--outdir", str(output_dir), str(input_path)],
            capture_output=True, text=True, timeout=90, check=False,
        )
        pdf_path = output_dir / "candidate.pdf"
        if result.returncode != 0 or not pdf_path.is_file():
            return {"status": "render_failed", "returncode": result.returncode,
                    "stderr": (result.stderr or result.stdout)[-1200:]}
        rendered = pymupdf.open(pdf_path)
        try:
            first = rendered[0]
            width_error = abs(first.rect.width - source_page.rect.width) / source_page.rect.width * 100
            height_error = abs(first.rect.height - source_page.rect.height) / source_page.rect.height * 100
            return {
                "status": "rendered", "page_count": rendered.page_count,
                "first_page_width_pt": round(first.rect.width, 2),
                "first_page_height_pt": round(first.rect.height, 2),
                "source_page_width_pt": round(source_page.rect.width, 2),
                "source_page_height_pt": round(source_page.rect.height, 2),
                "width_error_percent": round(width_error, 2),
                "height_error_percent": round(height_error, 2),
                "rendered_text_chars": len(first.get_text("text") or ""),
            }
        finally:
            rendered.close()


def read_docx(data: bytes) -> tuple[str, int, int]:
    document = Document(io.BytesIO(data))
    paragraphs = [p.text for p in document.paragraphs if p.text.strip()]
    text = "\n".join(paragraphs)
    return text, len(paragraphs), len(document.inline_shapes)


def docx_structure_metrics(data: bytes, reference: str) -> dict:
    """Measure editable structure and reading sequence, not only text presence."""
    document = Document(io.BytesIO(data))
    paragraphs = [p for p in document.paragraphs if p.text.strip()]
    ordered_blocks = []
    all_paragraphs = []
    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            paragraph = Paragraph(child, document)
            if paragraph.text.strip():
                ordered_blocks.append(paragraph.text)
                all_paragraphs.append(paragraph)
        elif isinstance(child, CT_Tbl):
            table = Table(child, document)
            for row in table.rows:
                bidi_element = table._tbl.tblPr.find(qn("w:bidiVisual"))
                bidi_value = (
                    bidi_element.get(qn("w:val"), "1").strip().lower()
                    if bidi_element is not None else "0"
                )
                bidi_visual = bidi_element is not None and bidi_value not in {"0", "false", "off"}
                cells = reversed(row.cells) if bidi_visual else row.cells
                for cell in cells:
                    for paragraph in cell.paragraphs:
                        if paragraph.text.strip():
                            ordered_blocks.append(paragraph.text)
                            all_paragraphs.append(paragraph)
    ordered_text = "\n".join(ordered_blocks)
    rtl_paragraphs = 0
    rtl_runs = 0
    font_sizes = []
    for paragraph in all_paragraphs:
        p_pr = paragraph._p.pPr
        bidi = p_pr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}bidi") if p_pr is not None else None
        if bidi is not None:
            rtl_paragraphs += 1
        for run in paragraph.runs:
            r_pr = run._r.rPr
            rtl = r_pr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}rtl") if r_pr is not None else None
            if rtl is not None:
                rtl_runs += 1
            if run.font.size is not None:
                font_sizes.append(round(run.font.size.pt, 2))
    tables = [{
        "rows": len(table.rows),
        "columns": len(table.columns),
    } for table in document.tables]
    sequence_error = cer(reference, ordered_text)
    return {
        "nonempty_paragraphs": len(paragraphs),
        "ordered_content_blocks": len(ordered_blocks),
        "tables": tables,
        "table_count": len(tables),
        "inline_images": len(document.inline_shapes),
        "rtl_paragraphs": rtl_paragraphs,
        "rtl_runs": rtl_runs,
        "font_size_min_pt": min(font_sizes) if font_sizes else None,
        "font_size_max_pt": max(font_sizes) if font_sizes else None,
        "reading_sequence_cer": sequence_error,
        "reading_sequence_order_preserved": sequence_error is not None and sequence_error <= 0.10,
    }


if not FIXTURE.is_file():
    raise SystemExit(f"Real PDF fixture not found: {FIXTURE}")

source = pymupdf.open(FIXTURE)
if source.page_count < 1:
    raise SystemExit("Real PDF has no pages.")
primary_page_index = next(
    (
        index for index in range(source.page_count)
        if len(normalize(source[index].get_text("text") or "")) >= 100
    ),
    None,
)
if primary_page_index is None:
    raise SystemExit("Real PDF has no page with sufficient selectable reference text.")
source_page = source[primary_page_index]
reference = source_page.get_text("text") or ""

# Limit the live test to one authentic page while preserving its original structure.
one_page = pymupdf.open()
one_page.insert_pdf(source, from_page=primary_page_index, to_page=primary_page_index)
native_pdf = one_page.tobytes()
one_page.close()

# Button 1: "تحويل PDF إلى Word بالتنسيق" -> /api/convert/pdf-to-docx
with TestClient(main.app) as client:
    native_response = client.post(
        "/api/convert/pdf-to-docx",
        files={"file": ("real-dubai-law-page1.pdf", native_pdf, "application/pdf")},
    )
    if native_response.status_code != 200:
        raise SystemExit(f"Formatted PDF-to-Word API failed: {native_response.status_code} {native_response.text[:1000]}")
    native_docx = native_response.content
    native_engine = native_response.headers.get("X-Conversion-Engine", "unknown")
if not native_docx.startswith(b"PK"):
    raise SystemExit("Formatted PDF-to-Word conversion did not produce a DOCX package.")
native_text, native_paragraphs, native_images = read_docx(native_docx)
native_structure = docx_structure_metrics(native_docx, reference)
if len(normalize(native_text)) < 30:
    raise SystemExit("Formatted PDF-to-Word output contains too little editable text.")
native_quality = analyze_pdf_docx_quality(native_pdf, native_docx)
(OUT / "real-dubai-law-formatted.docx").write_bytes(native_docx)

# Experimental alternative: rebuild a native text PDF from line geometry rather than pdf2docx.
# This is diagnostic only; the production route is not switched unless the candidate wins.
native_layout_result = main._native_pdf_page_result(source_page, main.OCR_DPI / 72.0)
native_layout_candidate = None
native_merged_candidate = None
if native_layout_result and native_layout_result.get("lines"):
    merged_lines = merge_native_same_baseline(native_layout_result["lines"])
    merged_bytes = create_ocr_docx([{
        "page": 1,
        "dpi": main.OCR_DPI,
        "page_width_pt": float(source_page.rect.width),
        "page_height_pt": float(source_page.rect.height),
        "direction": (native_layout_result.get("layout") or {}).get("direction", "rtl"),
        "lines": merged_lines,
    }])
    merged_text, merged_paragraphs, merged_images = read_docx(merged_bytes)
    native_merged_candidate = {
        "status": "candidate_generated",
        "output_bytes": len(merged_bytes),
        "editable_chars": len(merged_text),
        "paragraphs": merged_paragraphs,
        "images": merged_images,
        "quality": analyze_pdf_docx_quality(native_pdf, merged_bytes),
        "cer_vs_pdf_text": cer(reference, merged_text),
        "render": render_docx_metrics(merged_bytes, source_page),
    }
    (OUT / "real-dubai-law-native-merged-candidate.docx").write_bytes(merged_bytes)
    render_check = native_merged_candidate["render"]
    # Experimental candidate: report regressions without aborting the complete suite.
    native_merged_candidate["diagnostics"] = {
        "one_page_match": render_check.get("status") == "rendered" and render_check.get("page_count") == 1,
        "page_geometry_match": (
            render_check.get("status") == "rendered"
            and render_check.get("width_error_percent", 100) <= 0.5
            and render_check.get("height_error_percent", 100) <= 0.5
        ),
        "text_coverage_complete": native_merged_candidate["quality"].get("text_coverage_percent") == 100.0,
        "production_eligible": False,
    }
native_words_result = main._native_pdf_page_result_words(source_page, main.OCR_DPI / 72.0)
native_words_candidate = None
if native_words_result and native_words_result.get("lines"):
    native_words_bytes = create_ocr_docx([{
        "page": 1,
        "dpi": main.OCR_DPI,
        "page_width_pt": float(source_page.rect.width),
        "page_height_pt": float(source_page.rect.height),
        "direction": (native_words_result.get("layout") or {}).get("direction", "rtl"),
        "lines": native_words_result["lines"],
    }])
    native_words_text, native_words_paragraphs, native_words_images = read_docx(native_words_bytes)
    native_words_candidate = {
        "status": "candidate_generated",
        "output_bytes": len(native_words_bytes),
        "editable_chars": len(native_words_text),
        "paragraphs": native_words_paragraphs,
        "images": native_words_images,
        "quality": analyze_pdf_docx_quality(native_pdf, native_words_bytes),
        "cer_vs_pdf_text": cer(reference, native_words_text),
    }
    (OUT / "real-dubai-law-native-words-candidate.docx").write_bytes(native_words_bytes)
    (OUT / "real-dubai-law-native-words-lines.json").write_text(
        json.dumps({
            "layout": native_words_result.get("layout") or {},
            "lines": native_words_result.get("lines") or [],
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
if native_layout_result:
    (OUT / "real-dubai-law-native-layout-lines.json").write_text(
        json.dumps({
            "layout": native_layout_result.get("layout") or {},
            "lines": native_layout_result.get("lines") or [],
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
if native_layout_result and native_layout_result.get("lines"):
    native_layout_bytes = create_ocr_docx([{
        "page": 1,
        "dpi": main.OCR_DPI,
        "page_width_pt": float(source_page.rect.width),
        "page_height_pt": float(source_page.rect.height),
        "direction": (native_layout_result.get("layout") or {}).get("direction", "rtl"),
        "lines": native_layout_result["lines"],
    }])
    native_layout_text, native_layout_paragraphs, native_layout_images = read_docx(native_layout_bytes)
    native_layout_candidate = {
        "status": "candidate_generated",
        "output_bytes": len(native_layout_bytes),
        "editable_chars": len(native_layout_text),
        "paragraphs": native_layout_paragraphs,
        "images": native_layout_images,
        "quality": analyze_pdf_docx_quality(native_pdf, native_layout_bytes),
        "cer_vs_pdf_text": cer(reference, native_layout_text),
        "render": render_docx_metrics(native_layout_bytes, source_page),
    }
    (OUT / "real-dubai-law-native-layout-candidate.docx").write_bytes(native_layout_bytes)

# Button 2: "تصدير Word" -> /api/export/docx, using extracted PDF text.
with TestClient(main.app) as client:
    export_response = client.post(
        "/api/export/docx",
        json={"pages": [{"page": 1, "text": reference}]},
    )
    if export_response.status_code != 200:
        raise SystemExit(f"Text-to-Word API failed: {export_response.status_code} {export_response.text[:1000]}")
    text_export = export_response.content
export_text, export_paragraphs, export_images = read_docx(text_export)
if len(normalize(export_text)) < 30:
    raise SystemExit("Text-to-Word export did not produce editable text.")
(OUT / "real-dubai-law-text-export.docx").write_bytes(text_export)

# Also exercise the formatted converter's scanned-PDF fallback with a real raster page.
page = source_page
pix = page.get_pixmap(matrix=pymupdf.Matrix(2.5, 2.5), alpha=False)
scanned = pymupdf.open()
scan_page = scanned.new_page(width=page.rect.width, height=page.rect.height)
scan_page.insert_image(scan_page.rect, stream=pix.tobytes("png"))
scanned_pdf = scanned.tobytes()
scanned.close()
with TestClient(main.app) as client:
    scanned_response = client.post(
        "/api/convert/pdf-to-docx",
        files={"file": ("real-dubai-law-scanned.pdf", scanned_pdf, "application/pdf")},
    )
    if scanned_response.status_code != 200:
        raise SystemExit(f"Scanned PDF-to-Word API failed: {scanned_response.status_code} {scanned_response.text[:1000]}")
    scanned_docx = scanned_response.content
    scanned_engine = scanned_response.headers.get("X-Conversion-Engine", "unknown")
if not scanned_docx.startswith(b"PK"):
    raise SystemExit("Scanned-PDF OCR conversion did not produce a DOCX package.")
scanned_text, scanned_paragraphs, scanned_images = read_docx(scanned_docx)
scanned_structure = docx_structure_metrics(scanned_docx, reference)
scanned_render = render_docx_metrics(scanned_docx, source_page)
if len(normalize(scanned_text)) < 10:
    raise SystemExit("Scanned-PDF OCR-to-Word output contains too little editable text.")
(OUT / "real-dubai-law-scanned-ocr.docx").write_bytes(scanned_docx)

native_docx_render = render_docx_metrics(native_docx, source_page)

# Full-document experiment: opt in to the native editable layout only when every
# page is searchable, single-column, and free of detected tables/illustrations.
# Keep this diagnostic separate from the default production setting until the
# complete real PDF passes page-count and text-coverage gates.
# The converter API deliberately caps each request at 20 pages. For longer
# public fixtures, exercise the first bounded segment and label it as partial;
# never send an oversized request or describe the segment as a full-document pass.
full_experiment_page_count = min(source.page_count, 20)
full_experiment = pymupdf.open()
full_experiment.insert_pdf(
    source, from_page=0, to_page=full_experiment_page_count - 1
)
full_source_bytes = full_experiment.tobytes()
full_experiment.close()
full_reference = "\n".join(
    source[index].get_text("text") or ""
    for index in range(full_experiment_page_count)
)
full_page_gate_diagnostics = []
full_hybrid_diagnostics = []
full_hybrid_vector_total_bytes = 0
full_hybrid_image_total_bytes = 0
native_scale = main.OCR_DPI / 72.0
for page_index in range(full_experiment_page_count):
    page = source.load_page(page_index)
    page_result = main._native_pdf_page_result(page, native_scale)
    rejection_reasons = (
        ["native_text_unavailable"]
        if page_result is None
        else main._native_pdf_page_simple_rejection_reasons(page, page_result)
    )
    full_page_gate_diagnostics.append({
        "page": page_index + 1,
        "eligible": not rejection_reasons,
        "rejection_reasons": rejection_reasons,
        "column_count": (
            (page_result.get("layout") or {}).get("column_count")
            if page_result is not None else None
        ),
    })

    # Mirror the hybrid converter's vector and table gates and record the
    # precise reason an otherwise searchable page is rejected.
    vector_report = main.extract_pdf_vector_artwork(
        page, native_scale, full_hybrid_vector_total_bytes
    )
    full_hybrid_vector_total_bytes = vector_report["total_bytes"]
    hybrid_reason = None
    detected_table_count = 0
    table_detection_error = None
    table_detection_source = None
    if page_result is None:
        hybrid_reason = "native_text_unavailable"
    elif not vector_report["complete"] or vector_report["skipped_count"]:
        hybrid_reason = "vector_overlay:" + (
            vector_report.get("failure_reason") or "incomplete"
        )
    else:
        hybrid_reasons = [reason for reason in rejection_reasons if reason != "vector_drawings"]
        if any(reason not in {"detected_tables", "embedded_images"} for reason in hybrid_reasons):
            hybrid_reason = "unsupported_page_structure:" + ",".join(
                reason for reason in hybrid_reasons
                if reason not in {"detected_tables", "embedded_images"}
            )
    image_report = {"images": [], "exported_count": 0, "skipped_count": 0, "total_bytes": full_hybrid_image_total_bytes}
    image_placements = None
    if hybrid_reason is None:
        image_placements = main.count_pdf_image_placements(page)
        if image_placements is None:
            hybrid_reason = "embedded_image_placement_inspection_failed"
        else:
            image_report = main.extract_pdf_image_regions(
                page, native_scale, full_hybrid_image_total_bytes
            )
            if image_report["skipped_count"] or image_report["exported_count"] != image_placements:
                hybrid_reason = "embedded_image_extraction_incomplete"
            else:
                full_hybrid_image_total_bytes = image_report["total_bytes"]
    if hybrid_reason is None and "detected_tables" in rejection_reasons:
        try:
            native_tables = main._native_pdf_extract_tables(page, native_scale)
            detected_table_count = len(native_tables or [])
            if detected_table_count:
                table_detection_source = "pymupdf-native-table"
            else:
                render_width = max(1, math.ceil(page.rect.width * native_scale))
                render_height = max(1, math.ceil(page.rect.height * native_scale))
                main.validate_pixel_dimensions(render_width, render_height, main.MAX_RENDERED_PIXELS)
                pix = page.get_pixmap(matrix=main.pymupdf.Matrix(native_scale, native_scale), alpha=False)
                pixels = main.np.frombuffer(pix.samples, dtype=main.np.uint8).reshape(pix.height, pix.width, pix.n)
                if pix.n == 4:
                    rendered = main.cv2.cvtColor(pixels, main.cv2.COLOR_RGBA2BGR)
                else:
                    rendered = main.cv2.cvtColor(pixels, main.cv2.COLOR_RGB2BGR)
                detected_tables = main._detect_tables(rendered, page_result.get("lines") or [])
                detected_table_count = len(detected_tables or [])
                if detected_table_count:
                    table_detection_source = "opencv-raster-fallback"
            if not detected_table_count:
                hybrid_reason = "native_and_raster_table_detection_found_no_regions"
        except Exception as exc:
            table_detection_error = f"{type(exc).__name__}: {exc}"
            hybrid_reason = "table_detection_exception"
    full_hybrid_diagnostics.append({
        "page": page_index + 1,
        "hybrid_page_accepted": hybrid_reason is None,
        "hybrid_rejection_reason": hybrid_reason,
        "detected_table_count": detected_table_count,
        "table_detection_source": table_detection_source,
        "table_detection_error": table_detection_error,
        "vector_drawings_detected": vector_report["detected_count"],
        "vector_drawings_exported": vector_report["exported_count"],
        "vector_drawings_skipped": vector_report["skipped_count"],
        "vector_overlay_failure_reason": vector_report.get("failure_reason"),
        "image_placements_detected": image_placements,
        "image_regions_exported": image_report["exported_count"],
        "image_regions_skipped": image_report["skipped_count"],
    })
with patch.dict(os.environ, {"PDF_DOCX_HYBRID_NATIVE_PAGES": "true", "PDF_DOCX_NATIVE_SIMPLE_PAGES": "false"}):
    with TestClient(main.app) as client:
        full_response = client.post(
            "/api/convert/pdf-to-docx",
            files={"file": ("real-dubai-law-full.pdf", full_source_bytes, "application/pdf")},
        )
if full_response.status_code != 200:
    raise SystemExit(
        f"Full-document PDF-to-Word API failed: {full_response.status_code} {full_response.text[:1000]}"
    )
full_docx = full_response.content
if not full_docx.startswith(b"PK"):
    raise SystemExit("Full-document conversion did not produce a DOCX package.")
full_text, full_paragraphs, full_images = read_docx(full_docx)
full_quality = analyze_pdf_docx_quality(full_source_bytes, full_docx)
full_render = render_docx_metrics(full_docx, source_page)
full_structure = docx_structure_metrics(full_docx, full_reference)
(OUT / "real-dubai-law-full-document-candidate.docx").write_bytes(full_docx)
full_document_report = {
    # A full-document pass requires pagination, text completeness and reading order.
    # Keep a warning when any one of these gates fails; do not silently bless a
    # visually plausible DOCX whose text sequence is scrambled.
    "status": (
        "partial_page_limit"
        if source.page_count > full_experiment_page_count
        else "passed" if (
        full_quality.get("text_coverage_percent", 0) >= 95
        and full_quality.get("text_precision_percent", 0) >= 95
        and full_render.get("page_count") == source.page_count
        and sum(1 for item in full_hybrid_diagnostics if item["hybrid_page_accepted"]) == source.page_count
        and not any(not item["hybrid_page_accepted"] for item in full_hybrid_diagnostics)
        # The authentic source pages 12 and 13 are ordinary Arabic prose,
        # not tables. A correct converter must reject PyMuPDF's false positives.
        and full_quality.get("output_table_count", 0) == 0
        and all(
            next((item for item in full_hybrid_diagnostics if item["page"] == page_number), {}).get("hybrid_page_accepted") is True
            and next((item for item in full_hybrid_diagnostics if item["page"] == page_number), {}).get("detected_table_count", 0) == 0
            and next((item for item in full_hybrid_diagnostics if item["page"] == page_number), {}).get("table_detection_source") is None
            for page_number in (12, 13)
        )
        and full_structure.get("reading_sequence_order_preserved") is True
        and (full_structure.get("reading_sequence_cer") is not None)
        and full_structure.get("reading_sequence_cer") <= 0.10
    ) else "quality_warning"
    ),
    "requested_experiment": "native-hybrid-pages",
    "api_page_limit": 20,
    "tested_page_count": full_experiment_page_count,
    "partial_due_to_api_page_limit": source.page_count > full_experiment_page_count,
    "hybrid_native_pages_enabled": True,
    "engine": full_response.headers.get("X-Conversion-Engine", "unknown"),
    "source_page_count": source.page_count,
    "native_simple_page_gate": {
        "eligible_page_count": sum(1 for item in full_page_gate_diagnostics if item["eligible"]),
        "rejected_page_count": sum(1 for item in full_page_gate_diagnostics if not item["eligible"]),
        "pages": full_page_gate_diagnostics,
    },
    "hybrid_page_diagnostics": full_hybrid_diagnostics,
    "hybrid_rejected_pages": [
        item for item in full_hybrid_diagnostics if not item["hybrid_page_accepted"]
    ],
    "unexpected_table_detection_pages": [
        item for item in full_hybrid_diagnostics
        if item["page"] in (12, 13) and item["detected_table_count"] > 0
    ],
    "hybrid_accepted_page_count": sum(
        1 for item in full_hybrid_diagnostics if item["hybrid_page_accepted"]
    ),
    "output_page_count": full_render.get("page_count"),
    "page_count_match": full_render.get("page_count") == source.page_count,
    "editable_chars": len(full_text),
    "paragraphs": full_paragraphs,
    "images": full_images,
    "quality": full_quality,
    "reading_sequence_cer": full_structure.get("reading_sequence_cer"),
    "reading_sequence_order_preserved": full_structure.get("reading_sequence_order_preserved"),
    "render": full_render,
}

if full_document_report["status"] != "passed":
    # This is a fidelity experiment, not a conversion-availability assertion.
    # Keep conservative page-gate rejections and quality warnings in the artifact
    # without treating a safe fallback to pdf2docx as a broken CI conversion.
    full_document_report["quality_gate_diagnostics"] = {
        "quality": full_quality,
        "page_count": full_render.get("page_count"),
        "accepted_pages": full_document_report["hybrid_accepted_page_count"],
        "rejected_pages": full_document_report["hybrid_rejected_pages"],
        "reading_sequence_cer": full_structure.get("reading_sequence_cer"),
        "reading_sequence_order_preserved": full_structure.get("reading_sequence_order_preserved"),
        "tables": full_quality.get("output_table_count"),
        "page_12_13_table_candidates": [
            item for item in full_hybrid_diagnostics if item["page"] in (12, 13)
        ],
    }

if (ROOT / "fixtures" / "real-roads-buildings-arabic.pdf").is_file():
    # Validate a second, independent Arabic legal PDF across representative sections.
    # Sample the beginning, middle, and end rather than only adjacent opening pages.
    independent_path = ROOT / "fixtures" / "real-roads-buildings-arabic.pdf"
    if not independent_path.is_file():
        raise SystemExit("Independent Arabic PDF fixture not found")
    independent_source = pymupdf.open(independent_path)
    independent_source_page_count = independent_source.page_count
    if independent_source_page_count < 3:
        raise SystemExit("Independent Arabic PDF fixture needs at least three pages")
    independent_page_indices = sorted({
        0,
        1,
        2,
        independent_source_page_count // 2,
        independent_source_page_count - 1,
    })
    independent_pages = len(independent_page_indices)
    independent_reference_parts = [
        independent_source[index].get_text("text") or ""
        for index in independent_page_indices
    ]
    independent_reference = "\n".join(independent_reference_parts)
    if len(normalize(independent_reference)) < 300:
        raise SystemExit("Independent Arabic PDF has insufficient selectable reference text")
    independent_subset = pymupdf.open()
    for page_index in independent_page_indices:
        independent_subset.insert_pdf(
            independent_source, from_page=page_index, to_page=page_index
        )
    independent_pdf_bytes = independent_subset.tobytes()
    independent_subset.close()
    with TestClient(main.app) as client:
        independent_response = client.post(
            "/api/convert/pdf-to-docx",
            files={
                "file": (
                    "real-roads-buildings-arabic-selected-pages.pdf",
                    independent_pdf_bytes,
                    "application/pdf",
                )
            },
        )
    if independent_response.status_code != 200:
        raise SystemExit(
            "Independent Arabic PDF-to-Word API failed: "
            f"{independent_response.status_code} {independent_response.text[:1000]}"
        )
    independent_docx = independent_response.content
    if not independent_docx.startswith(b"PK"):
        raise SystemExit("Independent Arabic PDF conversion did not produce a DOCX package")
    independent_text, independent_paragraphs, independent_images = read_docx(independent_docx)
    if len(normalize(independent_text)) < 80:
        raise SystemExit("Independent Arabic PDF DOCX contains too little editable text")
    independent_quality = analyze_pdf_docx_quality(
        independent_pdf_bytes, independent_docx
    )
    independent_arabic_chars = sum(
        1 for char in independent_text if "\u0600" <= char <= "\u06ff"
    )
    
    # Isolate each selected source page through the same pdf2docx fallback. This
    # localizes order loss instead of reporting only one aggregate document score.
    independent_page_order_diagnostics = []
    for source_page_index in independent_page_indices:
        one_page = pymupdf.open()
        one_page.insert_pdf(
            independent_source, from_page=source_page_index, to_page=source_page_index
        )
        one_page_bytes = one_page.tobytes()
        one_page.close()
        one_page_docx = main.convert_pdf_to_docx(one_page_bytes)
        one_page_quality = analyze_pdf_docx_quality(one_page_bytes, one_page_docx)
        independent_page_order_diagnostics.append({
            "source_page": source_page_index + 1,
            "engine": "pdf2docx",
            "text_coverage_percent": one_page_quality.get("text_coverage_percent"),
            "text_precision_percent": one_page_quality.get("text_precision_percent"),
            "text_order_similarity_percent": one_page_quality.get("text_order_similarity_percent"),
            "source_word_count": one_page_quality.get("source_word_count"),
            "output_word_count": one_page_quality.get("output_word_count"),
            "matched_word_count": one_page_quality.get("matched_word_count"),
            "source_image_count": one_page_quality.get("source_image_count"),
            "output_image_count": one_page_quality.get("output_image_count"),
            "quality_status": one_page_quality.get("quality_status"),
        })
    
    # Diagnose each sampled page before attempting the experimental native-hybrid
    # route. This records which safety gate rejects the route and whether each visible
    # image occurrence can be extracted without violating per-image/document limits.
    independent_hybrid_gate_diagnostics = []
    independent_image_extract_total_bytes = 0
    independent_vector_extract_total_bytes = 0
    independent_native_scale = main.OCR_DPI / 72.0
    for page_index in independent_page_indices:
        sampled_page = independent_source[page_index]
        page_result = main._native_pdf_page_result(sampled_page, independent_native_scale)
        rejection_reasons = (
            main._native_pdf_page_simple_rejection_reasons(sampled_page, page_result)
            if page_result is not None else ["native_text_unavailable"]
        )
        image_placements = main.count_pdf_image_placements(sampled_page)
        image_report = main.extract_pdf_image_regions(
            sampled_page, independent_native_scale, independent_image_extract_total_bytes
        )
        independent_image_extract_total_bytes = image_report["total_bytes"]
        vector_report = main.extract_pdf_vector_artwork(
            sampled_page, independent_native_scale, independent_vector_extract_total_bytes
        )
        independent_vector_extract_total_bytes = vector_report["total_bytes"]
        independent_hybrid_gate_diagnostics.append({
            "source_page": page_index + 1,
            "native_text_available": page_result is not None,
            "native_text_line_count": (
                len(page_result.get("lines") or []) if page_result is not None else 0
            ),
            "column_count": (
                (page_result.get("layout") or {}).get("column_count")
                if page_result is not None else None
            ),
            "rejection_reasons": rejection_reasons,
            "image_placements": image_placements,
            "image_blocks_detected": image_report["detected_count"],
            "image_occurrences_exported": image_report["exported_count"],
            "image_occurrences_skipped": image_report["skipped_count"],
            "image_bytes_added": image_report["added_bytes"],
            "image_extraction_complete": (
                image_placements is not None
                and image_report["skipped_count"] == 0
                and image_report["exported_count"] == image_placements
            ),
            "vector_drawings_detected": vector_report["detected_count"],
            "vector_drawings_exported": vector_report["exported_count"],
            "vector_drawings_skipped": vector_report["skipped_count"],
            "vector_overlay_bytes": vector_report["added_bytes"],
            "vector_overlay_complete": vector_report["complete"],
        })
    
    # Run the experimental native-hybrid layout path on the exact same page sample.
    # This is a diagnostic candidate only: the default production route is unchanged.
    independent_hybrid_report = {"status": "not_generated", "production_eligible": False}
    try:
        with patch.dict(os.environ, {
            "PDF_DOCX_HYBRID_NATIVE_PAGES": "true",
            "PDF_DOCX_NATIVE_COLUMNS": "false",
            "PDF_DOCX_NATIVE_SIMPLE_PAGES": "false",
        }):
            hybrid_docx, hybrid_engine, _hybrid_quality_text = (
                main._convert_pdf_to_docx_adaptive(independent_pdf_bytes, "", True)
            )
        if hybrid_engine != "native-hybrid-layout":
            # A conservative feature gate may intentionally decline pages with
            # vector art, unsupported images, or structures it cannot preserve.
            # Do not mistake a fallback pdf2docx result for a native-hybrid candidate.
            independent_hybrid_report = {
                "status": "rejected_by_safety_gate",
                "fallback_engine": hybrid_engine,
                "production_eligible": False,
            }
        else:
            if not hybrid_docx.startswith(b"PK"):
                raise ValueError("Native-hybrid candidate did not produce a DOCX package")
            hybrid_text, hybrid_paragraphs, hybrid_images = read_docx(hybrid_docx)
            hybrid_quality = analyze_pdf_docx_quality(independent_pdf_bytes, hybrid_docx)
            hybrid_structure = docx_structure_metrics(hybrid_docx, independent_reference)
            independent_hybrid_report = {
                "status": "converted",
                "engine": hybrid_engine,
                "production_eligible": False,
                "output_bytes": len(hybrid_docx),
                "editable_chars": len(hybrid_text),
                "paragraphs": hybrid_paragraphs,
                "images": hybrid_images,
                "quality": hybrid_quality,
                "structure": hybrid_structure,
                "cer_vs_pdf_text": cer(independent_reference, hybrid_text),
                "render": render_docx_metrics(hybrid_docx, independent_source_page),
            }
            (OUT / "real-roads-buildings-arabic-native-hybrid-candidate.docx").write_bytes(
                hybrid_docx
            )
    except Exception as exc:
        independent_hybrid_report = {
            "status": "candidate_failed",
            "production_eligible": False,
            "error": f"{type(exc).__name__}: {exc}"[:1200],
        }
    
    independent_report = {
        "status": "converted",
        "source": "Roads and Buildings regulation (Arabic), independent municipal ministry source",
        "source_url": "https://momah.gov.sa/sites/default/files/2022-02/%D9%86%D8%B8%D8%A7%D9%85%20%D8%A7%D9%84%D8%B7%D8%B1%D9%82%20%D9%88%D8%A7%D9%84%D9%85%D8%A8%D8%A7%D9%86%D9%8A%20%D8%A7%D9%84%D9%86%D8%B3%D8%AE%D8%A9%20%D8%A7%D9%84%D9%86%D9%87%D8%A7%D8%A6%D9%8A%D8%A9.pdf",
        "source_page_count": independent_source_page_count,
        "tested_pages": independent_pages,
        "tested_source_pages": [index + 1 for index in independent_page_indices],
        "reference_chars": len(independent_reference),
        "reference_arabic_chars": sum(
            1 for char in independent_reference if "\u0600" <= char <= "\u06ff"
        ),
        "output_bytes": len(independent_docx),
        "editable_chars": len(independent_text),
        "editable_arabic_chars": independent_arabic_chars,
        "paragraphs": independent_paragraphs,
        "images": independent_images,
        "quality": independent_quality,
        "render": render_docx_metrics(independent_docx, independent_source_page),
    }
    (OUT / "real-roads-buildings-arabic-selected-pages.docx").write_bytes(independent_docx)
    independent_source.close()
    
else:
    # The fixture preparer deliberately records when the official fallback is
    # also the primary source. Do not mislabel that same PDF as independent or
    # fail otherwise-valid primary conversion checks because a second host is unavailable.
    independent_report = {
        "status": "skipped_independent_source_unavailable",
        "reason": "The official fallback is already the primary fixture; no distinct second PDF was downloaded.",
        "tested_pages": 0,
        "production_eligible": False,
    }
    independent_hybrid_report = {
        "status": "skipped_independent_source_unavailable",
        "production_eligible": False,
    }
    independent_page_order_diagnostics = []
    independent_hybrid_gate_diagnostics = []

report = {
    "source": "Dubai government public legal PDF, first page",
    "source_url": "https://dlp.dubai.gov.ae/",
    "source_page_count": source.page_count,
    "tested_pages": 1,
    "independent_arabic_document": independent_report,
    "independent_native_hybrid_candidate": independent_hybrid_report,
    "independent_page_order_diagnostics": independent_page_order_diagnostics,
    "independent_hybrid_gate_diagnostics": independent_hybrid_gate_diagnostics,
    "source_reference_chars": len(reference),
    "native_layout_candidate": native_layout_candidate,
    "native_merged_candidate": native_merged_candidate,
    "native_words_candidate": native_words_candidate,
    "full_document_native_hybrid_experiment": full_document_report,
    "formatted_pdf_to_docx": {
        "status": "passed" if native_quality.get("text_coverage_percent", 0) >= 95 and native_docx_render.get("page_count") == source.page_count else "quality_warning",
        "engine": native_engine,
        "output_bytes": len(native_docx),
        "editable_chars": len(native_text),
        "paragraphs": native_paragraphs,
        "images": native_images,
        "quality": native_quality,
        "structure": native_structure,
        "api_status": native_response.status_code,
        "cer_vs_pdf_text": cer(reference, native_text),
        "render": render_docx_metrics(native_docx, source_page),
    },
    "text_export_to_docx": {
        "status": "passed",
        "api_status": export_response.status_code,
        "output_bytes": len(text_export),
        "editable_chars": len(export_text),
        "paragraphs": export_paragraphs,
        "rtl_arabic_present": any("\u0600" <= ch <= "\u06ff" for ch in export_text),
    },
    "scanned_pdf_ocr_to_docx": {
        "status": "passed" if (
            scanned_structure.get("reading_sequence_order_preserved") is True
            and scanned_structure.get("reading_sequence_cer") is not None
            and scanned_structure.get("reading_sequence_cer") <= 0.20
        ) else "quality_warning",
        "engine": scanned_engine,
        "api_status": scanned_response.status_code,
        "output_bytes": len(scanned_docx),
        "editable_chars": len(scanned_text),
        "arabic_chars": sum("\u0600" <= ch <= "\u06ff" for ch in scanned_text),
        "paragraphs": scanned_paragraphs,
        "structure": scanned_structure,
        "reading_sequence_cer": scanned_structure.get("reading_sequence_cer"),
        "reading_sequence_order_preserved": scanned_structure.get("reading_sequence_order_preserved"),
        "render": scanned_render,
        "cer_vs_pdf_text_reference": cer(reference, scanned_text),
    },
}
source.close()
(OUT / "real-pdf-to-docx-results.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(json.dumps(report, ensure_ascii=False, indent=2))
