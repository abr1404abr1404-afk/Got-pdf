"""Bounded PDF-to-DOCX conversion using pdf2docx after password authentication."""
from __future__ import annotations

import io
import math
import os
import tempfile
from pathlib import Path

import pymupdf

MAX_CONVERT_PAGES = 20
MAX_OUTPUT_BYTES = 30 * 1024 * 1024


def _apply_arabic_direction(docx_bytes: bytes) -> bytes:
    """Set Word's complex-script RTL metadata only on paragraphs containing Arabic."""
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    document = Document(io.BytesIO(docx_bytes))

    def paragraphs(container):
        for paragraph in getattr(container, "paragraphs", []):
            yield paragraph
        for table in getattr(container, "tables", []):
            for row in table.rows:
                for cell in row.cells:
                    yield from paragraphs(cell)

    for paragraph in paragraphs(document):
        text = paragraph.text or ""
        if not any(0x0600 <= ord(char) <= 0x06ff for char in text):
            continue
        p_pr = paragraph._p.get_or_add_pPr()
        bidi = p_pr.find(qn("w:bidi"))
        if bidi is None:
            bidi = OxmlElement("w:bidi")
            p_pr.append(bidi)
        bidi.set(qn("w:val"), "1")
        for run in paragraph.runs:
            if not any(0x0600 <= ord(char) <= 0x06ff for char in run.text):
                continue
            r_pr = run._r.get_or_add_rPr()
            rtl = r_pr.find(qn("w:rtl"))
            if rtl is None:
                rtl = OxmlElement("w:rtl")
                r_pr.append(rtl)
            rtl.set(qn("w:val"), "1")
            lang = r_pr.find(qn("w:lang"))
            if lang is None:
                lang = OxmlElement("w:lang")
                r_pr.append(lang)
            lang.set(qn("w:val"), "ar-SA")
            lang.set(qn("w:bidi"), "ar-SA")

    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def _meaningful_pdf_image_bbox(page, bbox) -> bool:
    """Return whether an image occurrence is a visible illustration, not a page scan."""
    try:
        x0, y0, x1, y1 = (float(value) for value in bbox)
        # Text-dictionary image boxes use unrotated page coordinates, while
        # page.rect reflects the displayed rotation. Compare them in the same
        # coordinate space so images near the long edge are not discarded.
        page_rect = page.rect
        # Text-dictionary image boxes are unrotated. Apply derotation only for
        # an explicitly reported quarter-turn rotation; test doubles and older
        # adapters may expose placeholder attributes rather than real matrices.
        rotation = getattr(page, "rotation", 0)
        if isinstance(rotation, int) and rotation % 360:
            try:
                page_rect = page_rect * page.derotation_matrix
            except (AttributeError, TypeError, ValueError):
                pass
        if x1 <= x0 or y1 <= y0:
            return False
        visible_x0 = max(float(page_rect.x0), x0)
        visible_y0 = max(float(page_rect.y0), y0)
        visible_x1 = min(float(page_rect.x1), x1)
        visible_y1 = min(float(page_rect.y1), y1)
        visible_width = visible_x1 - visible_x0
        visible_height = visible_y1 - visible_y0
        page_area = max(1.0, float(page_rect.width) * float(page_rect.height))
        area_ratio = max(0.0, visible_width * visible_height) / page_area
        full_page_background = (
            area_ratio >= 0.90
            and x0 <= float(page_rect.x0) + float(page_rect.width) * 0.03
            and y0 <= float(page_rect.y0) + float(page_rect.height) * 0.03
            and x1 >= float(page_rect.x1) - float(page_rect.width) * 0.03
            and y1 >= float(page_rect.y1) - float(page_rect.height) * 0.03
        )
        return (
            visible_width > 0
            and visible_height > 0
            and area_ratio >= 0.002
            and not full_page_background
        )
    except (TypeError, ValueError, AttributeError):
        return False


def count_pdf_image_placements(page) -> int | None:
    """Count meaningful displayed image occurrences, including repeated uses and inline images."""
    try:
        image_info = page.get_image_info()
    except Exception:
        return None
    return sum(
        1 for item in image_info
        if isinstance(item, dict) and _meaningful_pdf_image_bbox(page, item.get("bbox"))
    )


def count_pdf_image_resources(page) -> int:
    """Count unique referenced image resources, separate from displayed placements."""
    try:
        resources = page.get_images(full=True)
    except Exception:
        return 0
    xrefs = set()
    for item in resources:
        try:
            xref = int(item[0])
            if xref > 0:
                xrefs.add(xref)
        except (TypeError, ValueError, IndexError):
            continue
    return len(xrefs)


def extract_pdf_image_regions(page, scale: float = 1.0, total_bytes: int = 0) -> dict:
    """Extract bounded, placed image occurrences as Word-compatible image objects.

    Page-sized scan backgrounds are intentionally omitted because OCR text is rebuilt
    as editable paragraphs. Each other visible occurrence is retained independently,
    even when the same PDF image resource is reused at multiple positions.
    """
    max_images_per_page = 12
    max_image_bytes = 8 * 1024 * 1024
    max_total_image_bytes = 15 * 1024 * 1024
    max_image_pixels = 40_000_000
    result = {
        "images": [],
        "detected_count": 0,
        "exported_count": 0,
        "skipped_count": 0,
        "added_bytes": 0,
        "total_bytes": max(0, int(total_bytes or 0)),
    }
    try:
        blocks = (page.get_text("dict") or {}).get("blocks", [])
    except Exception:
        count = count_pdf_image_placements(page)
        result["detected_count"] = max(0, int(count or 0))
        result["skipped_count"] = result["detected_count"] or 1
        return result

    eligible_blocks = [
        block for block in blocks
        if isinstance(block, dict)
        and block.get("type") == 1
        and _meaningful_pdf_image_bbox(page, block.get("bbox"))
    ]
    result["detected_count"] = len(eligible_blocks)

    for block in eligible_blocks:
        if len(result["images"]) >= max_images_per_page:
            result["skipped_count"] += 1
            continue
        box = block.get("bbox")
        try:
            x0, y0, x1, y1 = (float(value) for value in box)
            pixel_width = int(block.get("width") or 0)
            pixel_height = int(block.get("height") or 0)
        except (TypeError, ValueError):
            result["skipped_count"] += 1
            continue
        if pixel_width < 1 or pixel_height < 1 or pixel_width * pixel_height > max_image_pixels:
            result["skipped_count"] += 1
            continue

        image_data = block.get("image")
        if not isinstance(image_data, bytes) or not image_data or len(image_data) > max_image_bytes:
            result["skipped_count"] += 1
            continue
        mask_data = block.get("mask")
        if mask_data and (
            not isinstance(mask_data, bytes) or len(mask_data) > max_image_bytes
        ):
            result["skipped_count"] += 1
            continue
        extension = str(block.get("ext") or "").lower()
        supported_extensions = {"bmp", "gif", "jpeg", "jpg", "png", "tif", "tiff"}
        try:
            from PIL import Image

            with Image.open(io.BytesIO(image_data)) as source_image:
                # Validate decoded dimensions before load() to avoid allocating
                # memory for oversized/decompression-bomb image payloads.
                if (
                    source_image.width < 1
                    or source_image.height < 1
                    or source_image.width * source_image.height > max_image_pixels
                ):
                    raise ValueError("image pixel limit exceeded")
                source_image.load()
                needs_conversion = bool(mask_data) or extension not in supported_extensions
                if needs_conversion:
                    output_image = source_image.copy()
                    if mask_data:
                        with Image.open(io.BytesIO(mask_data)) as source_mask:
                            source_mask.load()
                            alpha = source_mask.convert("L")
                        if alpha.size != output_image.size:
                            resampling = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
                            alpha = alpha.resize(output_image.size, resampling)
                        output_image = output_image.convert("RGBA")
                        output_image.putalpha(alpha)
                    elif output_image.mode not in {"RGB", "RGBA"}:
                        output_image = output_image.convert(
                            "RGBA" if "transparency" in output_image.info else "RGB"
                        )
                    converted = io.BytesIO()
                    output_image.save(converted, format="PNG", optimize=True)
                    image_data = converted.getvalue()
            if not image_data or len(image_data) > max_image_bytes:
                raise ValueError("converted image exceeds byte limit")
        except Exception:
            result["skipped_count"] += 1
            continue

        if result["total_bytes"] + len(image_data) > max_total_image_bytes:
            result["skipped_count"] += 1
            continue
        result["images"].append({
            "data": image_data,
            "bbox": [
                round(x0 * scale), round(y0 * scale),
                round(x1 * scale), round(y1 * scale),
            ],
        })
        result["added_bytes"] += len(image_data)
        result["total_bytes"] += len(image_data)

    result["exported_count"] = len(result["images"])
    return result


def extract_pdf_vector_artwork(page, scale: float = 1.0, total_bytes: int = 0) -> dict:
    """Render supported PDF path drawings to a bounded transparent page overlay.

    Text and image XObjects are not rendered here. Unsupported path operators,
    clipping, optional-content layers, or non-normal blend modes reject the whole
    overlay so the caller can keep its conservative fallback.
    """
    max_drawings = 4000
    max_page_bytes = 8 * 1024 * 1024
    max_total_bytes = 15 * 1024 * 1024
    max_pixels = 40_000_000
    result = {
        "data": None,
        "detected_count": 0,
        "exported_count": 0,
        "skipped_count": 0,
        "added_bytes": 0,
        "total_bytes": max(0, int(total_bytes or 0)),
        "complete": False,
        "failure_reason": None,
    }
    try:
        drawings = page.get_drawings()
    except Exception:
        result["skipped_count"] = 1
        result["failure_reason"] = "drawing_inspection_failed"
        return result
    result["detected_count"] = len(drawings)
    if not drawings:
        result["complete"] = True
        return result
    if len(drawings) > max_drawings:
        result["skipped_count"] = len(drawings)
        result["failure_reason"] = "drawing_count_limit"
        return result
    try:
        scale = float(scale)
        page_width = float(page.rect.width)
        page_height = float(page.rect.height)
        pixel_width = max(1, int(round(page_width * scale)))
        pixel_height = max(1, int(round(page_height * scale)))
        if (not 0.25 <= scale <= 4.0 or page_width <= 0 or page_height <= 0
                or pixel_width * pixel_height > max_pixels):
            raise ValueError("vector overlay dimensions exceed limits")
        overlay_document = pymupdf.open()
        overlay_page = overlay_document.new_page(width=page_width, height=page_height)
    except Exception:
        result["skipped_count"] = len(drawings)
        result["failure_reason"] = "overlay_dimensions_limit"
        return result

    try:
        for drawing in drawings:
            try:
                if not isinstance(drawing, dict):
                    raise ValueError("invalid drawing record")
                if drawing.get("layer"):
                    raise ValueError("optional-content drawing layer is unsupported")
                if str(drawing.get("blendmode") or "Normal").lower() not in {"normal", "none"}:
                    raise ValueError("non-normal drawing blend mode is unsupported")
                scissor = drawing.get("scissor")
                if scissor is not None:
                    clip = pymupdf.Rect(scissor)
                    page_rect = pymupdf.Rect(0, 0, page_width, page_height)
                    if not clip.is_empty and not page_rect.contains(clip):
                        raise ValueError("clipped vector drawing is unsupported")
                items = drawing.get("items")
                if not isinstance(items, (list, tuple)) or not items:
                    raise ValueError("drawing has no supported path items")
                line_cap = drawing.get("lineCap", 0)
                if isinstance(line_cap, (list, tuple)):
                    caps = tuple(int(value) for value in line_cap)
                    if caps and len(set(caps)) != 1:
                        raise ValueError("asymmetric line caps are unsupported")
                    line_cap = caps[0] if caps else 0
                shape = overlay_page.new_shape()
                for item in items:
                    if not isinstance(item, (list, tuple)) or not item:
                        raise ValueError("malformed drawing path item")
                    op = item[0]
                    if op == "l" and len(item) >= 3:
                        shape.draw_line(item[1], item[2])
                    elif op == "c" and len(item) >= 5:
                        shape.draw_bezier(item[1], item[2], item[3], item[4])
                    elif op == "re" and len(item) >= 2:
                        shape.draw_rect(item[1])
                    elif op == "qu" and len(item) >= 2:
                        shape.draw_quad(item[1])
                    else:
                        raise ValueError("unsupported PDF path operator")
                fill_opacity = drawing.get("fill_opacity")
                stroke_opacity = drawing.get("stroke_opacity")
                shape.finish(
                    color=drawing.get("color"),
                    fill=drawing.get("fill"),
                    width=max(0.0, float(drawing.get("width") or 1.0)),
                    lineCap=int(line_cap or 0),
                    lineJoin=int(float(drawing.get("lineJoin") or 0)),
                    dashes=str(drawing.get("dashes") or "[] 0"),
                    closePath=bool(drawing.get("closePath", False)),
                    fill_opacity=1.0 if fill_opacity is None else float(fill_opacity),
                    stroke_opacity=1.0 if stroke_opacity is None else float(stroke_opacity),
                    even_odd=bool(drawing.get("even_odd", False)),
                )
                shape.commit()
                result["exported_count"] += 1
            except Exception:
                result["skipped_count"] += 1
                result["failure_reason"] = "unsupported_or_invalid_drawing"
                break

        if result["skipped_count"]:
            result["exported_count"] = 0
            return result

        pixmap = overlay_page.get_pixmap(
            matrix=pymupdf.Matrix(scale, scale), alpha=True, annots=False
        )
        image_data = pixmap.tobytes("png")
        if (not image_data or len(image_data) > max_page_bytes
                or result["total_bytes"] + len(image_data) > max_total_bytes):
            result["skipped_count"] = len(drawings)
            result["exported_count"] = 0
            result["failure_reason"] = "overlay_byte_budget_exceeded"
            return result
        result["data"] = image_data
        result["added_bytes"] = len(image_data)
        result["total_bytes"] += len(image_data)
        result["complete"] = True
        return result
    finally:
        overlay_document.close()


def _append_positioned_word_picture(
    paragraph,
    image_data: bytes,
    left_pt: float,
    top_pt: float,
    width_pt: float,
    height_pt: float,
    *,
    description: str = "",
    behind_text: bool = True,
    relative_height: int = 0,
) -> bool:
    """Add a page-positioned Word picture without consuming text-flow space."""
    from copy import deepcopy
    from docx.shared import Pt
    from docx.oxml import OxmlElement

    try:
        values = (float(left_pt), float(top_pt), float(width_pt), float(height_pt))
        if not isinstance(image_data, bytes) or not image_data or any(
            not math.isfinite(value) for value in values
        ):
            return False
        left_pt, top_pt, width_pt, height_pt = values
        if width_pt <= 0 or height_pt <= 0 or width_pt > 2000 or height_pt > 3000:
            return False
        run = paragraph.add_run()
        picture = run.add_picture(
            io.BytesIO(image_data), width=Pt(width_pt), height=Pt(height_pt)
        )
        inline = picture._inline
        anchor = OxmlElement("wp:anchor")
        for name, value in {
            "distT": "0",
            "distB": "0",
            "distL": "0",
            "distR": "0",
            "simplePos": "0",
            "relativeHeight": str(max(0, int(relative_height))),
            "behindDoc": "1" if behind_text else "0",
            "locked": "0",
            "layoutInCell": "1",
            "allowOverlap": "1",
        }.items():
            anchor.set(name, value)
        simple = OxmlElement("wp:simplePos")
        simple.set("x", "0")
        simple.set("y", "0")
        anchor.append(simple)
        position_h = OxmlElement("wp:positionH")
        position_h.set("relativeFrom", "page")
        offset_h = OxmlElement("wp:posOffset")
        offset_h.text = str(int(round(left_pt * 12700)))
        position_h.append(offset_h)
        anchor.append(position_h)
        position_v = OxmlElement("wp:positionV")
        position_v.set("relativeFrom", "page")
        offset_v = OxmlElement("wp:posOffset")
        offset_v.text = str(int(round(top_pt * 12700)))
        position_v.append(offset_v)
        anchor.append(position_v)
        for child_name in (
            "extent", "effectExtent", "docPr", "cNvGraphicFramePr", "graphic"
        ):
            child = getattr(inline, child_name, None)
            if child is None:
                continue
            clone = deepcopy(child)
            if child_name == "docPr" and description:
                clone.set("descr", description)
                clone.set("name", description[:250])
            anchor.append(clone)
        wrap = OxmlElement("wp:wrapNone")
        anchor.insert(5, wrap)
        drawing = inline.getparent()
        drawing.replace(inline, anchor)
        return True
    except Exception:
        return False


def _append_ocr_word_table(document, table_data: dict, direction: str):
    """Append a bounded, editable table reconstructed from OCR cell rows."""
    from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    rows = table_data.get("rows")
    if not isinstance(rows, list):
        return None
    clean = []
    columns = 0
    for row in rows[:60]:
        if isinstance(row, (list, tuple)):
            values = [str(value or "").strip()[:4000] for value in row[:20]]
            if values:
                clean.append(values)
                columns = max(columns, len(values))
    if not clean or not columns:
        return None
    table = document.add_table(rows=len(clean), cols=columns)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    table_pr = table._tbl.tblPr
    # Explicit borders render consistently across Word, Pages and LibreOffice.
    borders = table_pr.find(qn("w:tblBorders"))
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        table_pr.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        element = borders.find(qn(f"w:{edge}"))
        if element is None:
            element = OxmlElement(f"w:{edge}")
            borders.append(element)
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), "4")
        element.set(qn("w:space"), "0")
        element.set(qn("w:color"), "808080")
    bidi = table_pr.find(qn("w:bidiVisual"))
    if bidi is None:
        bidi = OxmlElement("w:bidiVisual")
        table_pr.append(bidi)
    bidi.set(qn("w:val"), "1" if direction == "rtl" else "0")
    for row_index, values in enumerate(clean):
        for column_index in range(columns):
            cell = table.cell(row_index, column_index)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            cell.text = values[column_index] if column_index < len(values) else ""
            for paragraph in cell.paragraphs:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT if direction == "rtl" else WD_ALIGN_PARAGRAPH.LEFT
                if direction == "rtl":
                    p_pr = paragraph._p.get_or_add_pPr()
                    p_bidi = OxmlElement("w:bidi")
                    p_bidi.set(qn("w:val"), "1")
                    p_pr.append(p_bidi)
                paragraph.paragraph_format.space_before = 0
                paragraph.paragraph_format.space_after = 0
                for run in paragraph.runs:
                    run.font.name = "Arial"
                    if any(0x0600 <= ord(char) <= 0x06ff for char in run.text):
                        r_pr = run._element.get_or_add_rPr()
                        rtl = OxmlElement("w:rtl")
                        rtl.set(qn("w:val"), "1")
                        r_pr.append(rtl)
    return table


def create_ocr_docx(pages: list[dict]) -> bytes:
    """Rebuild editable Word paragraphs from OCR lines while retaining RTL, size and spacing cues."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.enum.section import WD_SECTION
    from docx.shared import Inches, Pt
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    if not pages or len(pages) > 20:
        raise ValueError("عدد صفحات OCR للتحويل غير صالح.")
    total_chars = sum(
        len(str(line.get("text", "")))
        for page in pages for line in (page.get("lines") or [])
    )
    if total_chars < 1 or total_chars > 200_000:
        raise ValueError("النص المستخرج غير كافٍ أو يتجاوز حد التحويل.")

    document = Document()
    document.core_properties.title = "مستند مستخرج ضوئيًا - الفلقي PDF"
    document.core_properties.author = "الفلقي PDF"
    for page_index, page in enumerate(pages):
        if page_index:
            # A page break inside one section cannot preserve different page sizes:
            # Word applies the last section geometry to every page in that section.
            # Use a new section per source page so mixed A4/Letter/legal PDFs stay sized.
            section = document.add_section(WD_SECTION.NEW_PAGE)
        else:
            section = document.sections[-1]
        page_anchor_paragraph = None
        # Match the source PDF's physical page size when geometry is available.
        # This avoids silently rebuilding A4/legal pages on Word's default Letter canvas.
        try:
            page_width_pt = float(page.get("page_width_pt", 0) or 0)
            page_height_pt = float(page.get("page_height_pt", 0) or 0)
            if 100 <= page_width_pt <= 2000 and 100 <= page_height_pt <= 3000:
                section.page_width = Pt(page_width_pt)
                section.page_height = Pt(page_height_pt)
                section.top_margin = Pt(0)
                section.bottom_margin = Pt(0)
                section.left_margin = Pt(0)
                section.right_margin = Pt(0)
                section.header_distance = Pt(0)
                section.footer_distance = Pt(0)
        except (TypeError, ValueError, OverflowError):
            pass
        dpi = max(72, int(page.get("dpi", 180)))
        # OCR preprocessing may resize pages to a bounded working canvas. Use
        # the actual analyzed image dimensions when available; DPI alone would
        # shift every line on resized scans.
        try:
            image_width = float(page.get("image_width", 0) or 0)
            image_height = float(page.get("image_height", 0) or 0)
            page_width_pt = float(section.page_width.pt)
            page_height_pt = float(section.page_height.pt)
            points_per_pixel_x = page_width_pt / image_width if image_width > 0 else 72.0 / dpi
            points_per_pixel_y = page_height_pt / image_height if image_height > 0 else 72.0 / dpi
        except (TypeError, ValueError, ZeroDivisionError):
            points_per_pixel_x = points_per_pixel_y = 72.0 / dpi
        direction = page.get("direction", "rtl")
        vector_artwork = page.get("vector_artwork")
        if (page.get("column_layout")
                and int((page.get("layout") or {}).get("column_count", 1) or 1) == 2
                and not (page.get("layout") or {}).get("interstitial_spanning", False)):
            from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT

            column_lines = [
                line for line in (page.get("lines") or [])
                if int(line.get("column", 0) or 0) in {1, 2}
            ]
            spanning_lines = [
                line for line in (page.get("lines") or [])
                if int(line.get("column", 0) or 0) == 0
            ]
            if len(column_lines) >= 4:
                def line_box(line):
                    box = line.get("bbox") or [0, 0, 0, 0]
                    try:
                        return [float(value) for value in box]
                    except (TypeError, ValueError):
                        return [0.0, 0.0, 0.0, 0.0]

                first_column_y = min(line_box(line)[1] for line in column_lines)
                top_lines = sorted(
                    [line for line in spanning_lines if line_box(line)[1] <= first_column_y],
                    key=lambda line: line_box(line)[1],
                )
                bottom_lines = sorted(
                    [line for line in spanning_lines if line not in top_lines],
                    key=lambda line: line_box(line)[1],
                )
                column_ids = {1, 2}
                x_min = {
                    column_id: min(line_box(line)[0] for line in column_lines
                                   if int(line.get("column", 0) or 0) == column_id)
                    for column_id in column_ids
                }
                visual_left_id = min(column_ids, key=lambda value: x_min[value])
                visual_right_id = max(column_ids, key=lambda value: x_min[value])
                visual_left_lines = [line for line in column_lines
                                     if int(line.get("column", 0) or 0) == visual_left_id]
                visual_right_lines = [line for line in column_lines
                                      if int(line.get("column", 0) or 0) == visual_right_id]
                left_x0 = min(line_box(line)[0] for line in visual_left_lines)
                left_x1 = max(line_box(line)[2] for line in visual_left_lines)
                right_x0 = min(line_box(line)[0] for line in visual_right_lines)
                right_x1 = max(line_box(line)[2] for line in visual_right_lines)
                split_px = float((page.get("layout") or {}).get("column_split", (left_x1 + right_x0) / 2))
                gutter_px = max(0.0, right_x0 - left_x1)
                left_width_pt = max(24.0, (split_px - gutter_px / 2 - left_x0) * points_per_pixel_x)
                right_width_pt = max(24.0, (right_x1 - split_px - gutter_px / 2) * points_per_pixel_x)
                gutter_width_pt = max(0.0, gutter_px * points_per_pixel_x)
                left_indent_pt = max(0.0, left_x0 * points_per_pixel_x)
                table_width_pt = left_width_pt + gutter_width_pt + right_width_pt
                if table_width_pt > float(section.page_width.pt):
                    overflow = table_width_pt - float(section.page_width.pt)
                    right_width_pt = max(24.0, right_width_pt - overflow)
                    table_width_pt = left_width_pt + gutter_width_pt + right_width_pt

                def append_column_paragraph(container, line, previous_bottom, paragraph=None):
                    box = line_box(line)
                    y0, y1 = box[1], box[3]
                    if paragraph is None:
                        paragraph = container.add_paragraph()
                    else:
                        paragraph.text = ""
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT if direction == "rtl" else WD_ALIGN_PARAGRAPH.LEFT
                    paragraph.paragraph_format.space_before = Pt(max(0.0, (y0 - previous_bottom) * points_per_pixel_y))
                    paragraph.paragraph_format.space_after = Pt(0)
                    line_height_pt = max(6.0, (y1 - y0) * points_per_pixel_y)
                    paragraph.paragraph_format.line_spacing = Pt(line_height_pt)
                    if direction == "rtl":
                        p_pr = paragraph._p.get_or_add_pPr()
                        bidi = p_pr.find(qn("w:bidi"))
                        if bidi is None:
                            bidi = OxmlElement("w:bidi")
                            p_pr.append(bidi)
                        bidi.set(qn("w:val"), "1")
                    run = paragraph.add_run(str(line.get("text", "")).strip())
                    run.font.name = "Arial"
                    run.font.size = Pt(max(6.0, min(36.0, line_height_pt * 0.82)))
                    r_pr = run._element.get_or_add_rPr()
                    if r_pr.rFonts is not None:
                        r_pr.rFonts.set(qn("w:cs"), "Arial")
                    if any(0x0600 <= ord(char) <= 0x06ff for char in run.text):
                        rtl = r_pr.find(qn("w:rtl"))
                        if rtl is None:
                            rtl = OxmlElement("w:rtl")
                            r_pr.append(rtl)
                        rtl.set(qn("w:val"), "1")
                    return max(previous_bottom, y1)

                top_bottom = 0.0
                for line in top_lines:
                    top_bottom = append_column_paragraph(document, line, top_bottom)

                table = document.add_table(rows=1, cols=3)
                table.autofit = False
                table.alignment = WD_TABLE_ALIGNMENT.LEFT
                table_width = table._tbl.tblPr.find(qn("w:tblW"))
                if table_width is None:
                    table_width = OxmlElement("w:tblW")
                    table._tbl.tblPr.append(table_width)
                table_width.set(qn("w:w"), str(int(round(table_width_pt * 20))))
                table_width.set(qn("w:type"), "dxa")
                indent = table._tbl.tblPr.find(qn("w:tblInd"))
                if indent is None:
                    indent = OxmlElement("w:tblInd")
                    table._tbl.tblPr.append(indent)
                indent.set(qn("w:w"), str(int(round(left_indent_pt * 20))))
                indent.set(qn("w:type"), "dxa")
                layout_element = table._tbl.tblPr.find(qn("w:tblLayout"))
                if layout_element is None:
                    layout_element = OxmlElement("w:tblLayout")
                    table._tbl.tblPr.append(layout_element)
                layout_element.set(qn("w:type"), "fixed")
                borders = table._tbl.tblPr.find(qn("w:tblBorders"))
                if borders is None:
                    borders = OxmlElement("w:tblBorders")
                    table._tbl.tblPr.append(borders)
                for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
                    border = borders.find(qn("w:" + edge))
                    if border is None:
                        border = OxmlElement("w:" + edge)
                        borders.append(border)
                    border.set(qn("w:val"), "nil")
                bidi_table = table._tbl.tblPr.find(qn("w:bidiVisual"))
                if bidi_table is None:
                    bidi_table = OxmlElement("w:bidiVisual")
                    table._tbl.tblPr.append(bidi_table)
                bidi_table.set(qn("w:val"), "1" if direction == "rtl" else "0")

                physical_widths = [left_width_pt, gutter_width_pt, right_width_pt]
                if direction == "rtl":
                    physical_widths = [right_width_pt, gutter_width_pt, left_width_pt]
                    logical_ids = [visual_right_id, None, visual_left_id]
                else:
                    logical_ids = [visual_left_id, None, visual_right_id]
                grid_columns = table._tbl.tblGrid.gridCol_lst
                for cell_index, width_pt in enumerate(physical_widths):
                    width_twips = str(int(round(width_pt * 20)))
                    if cell_index < len(grid_columns):
                        grid_columns[cell_index].set(qn("w:w"), width_twips)
                    table.columns[cell_index].width = Pt(width_pt)
                    cell = table.cell(0, cell_index)
                    cell.width = Pt(width_pt)
                    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
                    cell.text = ""
                    tc_pr = cell._tc.get_or_add_tcPr()
                    margins = tc_pr.find(qn("w:tcMar"))
                    if margins is None:
                        margins = OxmlElement("w:tcMar")
                        tc_pr.append(margins)
                    for side in ("top", "left", "bottom", "right"):
                        margin = margins.find(qn("w:" + side))
                        if margin is None:
                            margin = OxmlElement("w:" + side)
                            margins.append(margin)
                        margin.set(qn("w:w"), "0")
                        margin.set(qn("w:type"), "dxa")
                    column_id = logical_ids[cell_index]
                    if column_id is None:
                        continue
                    content = sorted(
                        [line for line in column_lines if int(line.get("column", 0) or 0) == column_id],
                        key=lambda line: line_box(line)[1],
                    )
                    previous_bottom = top_bottom
                    for line_index, line in enumerate(content):
                        paragraph = cell.paragraphs[0] if line_index == 0 else None
                        previous_bottom = append_column_paragraph(cell, line, previous_bottom, paragraph)

                last_column_bottom = max(line_box(line)[3] for line in column_lines)
                for line in bottom_lines:
                    append_column_paragraph(document, line, last_column_bottom)
                continue
        table_regions = []
        for table_data in (page.get("tables") or []):
            if not isinstance(table_data, dict):
                continue
            box = table_data.get("bbox")
            if isinstance(box, (list, tuple)) and len(box) == 4 and isinstance(table_data.get("rows"), list):
                try:
                    x0, y0, x1, y1 = (float(value) for value in box)
                    if x1 > x0 and y1 > y0:
                        table_regions.append((x0, y0, x1, y1, table_data))
                except (TypeError, ValueError):
                    pass
        lines = []
        for line in (page.get("lines") or []):
            if not str(line.get("text", "")).strip():
                continue
            box = line.get("bbox") or []
            try:
                cx, cy = (float(box[0]) + float(box[2])) / 2, (float(box[1]) + float(box[3])) / 2
            except (TypeError, ValueError, IndexError):
                cx = cy = -1
            if any(x0 <= cx <= x1 and y0 <= cy <= y1 for x0, y0, x1, y1, _ in table_regions):
                continue
            lines.append(line)
        image_regions = []
        for image_data in (page.get("images") or []):
            if not isinstance(image_data, dict) or not isinstance(image_data.get("data"), bytes):
                continue
            box = image_data.get("bbox")
            if not isinstance(box, (list, tuple)) or len(box) != 4:
                continue
            try:
                ix0, iy0, ix1, iy1 = (float(value) for value in box)
                if ix1 > ix0 and iy1 > iy0:
                    image_regions.append((ix0, iy0, ix1, iy1, image_data["data"]))
            except (TypeError, ValueError):
                continue
        paragraph_positions = []
        # Layout analysis assigns columns in reading order; within each column,
        # preserve top-to-bottom placement and use OCR boxes to approximate spacing.
        layout_columns = int((page.get("layout") or {}).get("column_count", 0) or 0)
        if layout_columns == 1:
            # In a verified single-column page, geometric top-to-bottom order is
            # more reliable than heuristic region ranks that can place headers
            # or footers after the body. Keep RTL line text intact; only order lines.
            lines.sort(key=lambda line: (
                float((line.get("bbox") or [0, 0, 0, 0])[1]),
                -float((line.get("bbox") or [0, 0, 0, 0])[0]) if direction == "rtl"
                else float((line.get("bbox") or [0, 0, 0, 0])[0]),
            ))
        elif any(line.get("reading_order") is not None for line in lines):
            def reading_key(line):
                try:
                    rank = int(line.get("reading_order"))
                except (TypeError, ValueError):
                    rank = 0
                if rank > 0:
                    return (0, rank, 0.0, 0.0)
                box = line.get("bbox") or [0, 0, 0, 0]
                try:
                    x0, y0 = float(box[0]), float(box[1])
                except (TypeError, ValueError, IndexError):
                    x0, y0 = 0.0, 0.0
                x_key = -x0 if direction == "rtl" else x0
                return (1, int(line.get("column", 1)), y0, x_key)
            lines.sort(key=reading_key)
        else:
            lines.sort(key=lambda line: (
                int(line.get("column", 1)),
                float((line.get("bbox") or [0, 0, 0, 0])[1]),
                -float((line.get("bbox") or [0, 0, 0, 0])[0]) if direction == "rtl" else float((line.get("bbox") or [0, 0, 0, 0])[0]),
            ))
        previous_bottom = 0.0
        for line in lines:
            text = str(line.get("text", "")).strip()
            box = line.get("bbox") or [0, 0, 0, 0]
            try:
                y0, y1 = float(box[1]), float(box[3])
            except (TypeError, ValueError, IndexError):
                y0, y1 = previous_bottom, previous_bottom + 16
            gap_pt = max(0.0, min(36.0, (y0 - previous_bottom) * points_per_pixel_y * 0.45))
            height_pt = max(6.0, min(48.0, (y1 - y0) * points_per_pixel_y * 0.82))
            paragraph = document.add_paragraph()
            if page_anchor_paragraph is None:
                page_anchor_paragraph = paragraph
            paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT if direction == "rtl" else WD_ALIGN_PARAGRAPH.LEFT
            paragraph.paragraph_format.space_before = Pt(gap_pt)
            paragraph.paragraph_format.space_after = Pt(1.5)
            paragraph.paragraph_format.line_spacing = 1.0
            # Preserve horizontal placement as paragraph indents. This is more
            # stable in Word/LibreOffice than relying on right alignment alone.
            if page.get("preserve_positioning", True):
                try:
                    page_width_pt = float(section.page_width.pt)
                    x0, x1 = float(box[0]), float(box[2])
                    left_gap = max(0.0, min(page_width_pt, x0 * points_per_pixel_x))
                    right_gap = max(0.0, min(page_width_pt, page_width_pt - x1 * points_per_pixel_x))
                    if left_gap + right_gap > page_width_pt - 8:
                        factor = max(0.0, (page_width_pt - 8) / max(1.0, left_gap + right_gap))
                        left_gap *= factor
                        right_gap *= factor
                    # RTL lines are right-anchored: constrain the right edge but
                    # let text expand leftward to avoid artificial wrapping inside
                    # the measured glyph box. LTR lines use the mirrored rule.
                    if direction == "rtl":
                        paragraph.paragraph_format.left_indent = Pt(0)
                        paragraph.paragraph_format.right_indent = Pt(right_gap)
                    else:
                        paragraph.paragraph_format.left_indent = Pt(left_gap)
                        paragraph.paragraph_format.right_indent = Pt(0)
                except (TypeError, ValueError, IndexError):
                    pass
            if direction == "rtl":
                p_pr = paragraph._p.get_or_add_pPr()
                bidi = OxmlElement("w:bidi")
                bidi.set(qn("w:val"), "1")
                p_pr.append(bidi)
            paragraph_positions.append((y0, y1, paragraph))
            run = paragraph.add_run(text)
            run.font.name = "Arial"
            run.font.size = Pt(height_pt)
            run.bold = line.get("region") == "heading"
            r_pr = run._element.get_or_add_rPr()
            r_fonts = r_pr.rFonts
            if r_fonts is not None:
                r_fonts.set(qn("w:cs"), "Arial")
            if any(0x0600 <= ord(char) <= 0x06ff for char in text):
                rtl = OxmlElement("w:rtl")
                rtl.set(qn("w:val"), "1")
                r_pr.append(rtl)
                lang = OxmlElement("w:lang")
                lang.set(qn("w:val"), "ar-SA")
                lang.set(qn("w:bidi"), "ar-SA")
                r_pr.append(lang)
            previous_bottom = max(previous_bottom, y1)

        # Insert editable tables at their approximate vertical reading position.
        # Keep insertion order stable when several tables share the same following paragraph.
        inserted_before = {}
        for x0, y0, x1, y1, table_data in sorted(table_regions, key=lambda item: item[1]):
            table = _append_ocr_word_table(document, table_data, table_data.get("direction", direction))
            if table is None:
                continue
            anchor = next((paragraph for line_y, _line_bottom, paragraph in paragraph_positions if line_y > y0), None)
            if anchor is not None:
                prior = inserted_before.get(anchor._p)
                if prior is None:
                    anchor._p.addprevious(table._tbl)
                else:
                    prior.addnext(table._tbl)
                inserted_before[anchor._p] = table._tbl

        # Anchor floating PDF artwork to the first real content paragraph. Creating
        # a synthetic blank paragraph before text changes paragraph indexes and
        # breaks callers that rely on the first paragraph's measured geometry.
        if isinstance(vector_artwork, bytes) and vector_artwork or page.get("positioned_images"):
            if page_anchor_paragraph is None:
                page_anchor_paragraph = document.add_paragraph()
                page_anchor_paragraph.paragraph_format.space_before = Pt(0)
                page_anchor_paragraph.paragraph_format.space_after = Pt(0)
                page_anchor_paragraph.paragraph_format.line_spacing = Pt(1)
            if isinstance(vector_artwork, bytes) and vector_artwork:
                _append_positioned_word_picture(
                    page_anchor_paragraph,
                    vector_artwork,
                    0.0,
                    0.0,
                    float(section.page_width.pt),
                    float(section.page_height.pt),
                    description="PDF vector artwork overlay",
                    behind_text=True,
                    relative_height=0,
                )

        # In the experimental hybrid path, float pictures at their measured page
        # coordinates so they do not push editable text into later Word pages.
        if page.get("positioned_images"):
            for ix0, iy0, ix1, iy1, image_bytes in sorted(image_regions, key=lambda item: item[1]):
                left_pt = max(0.0, min(float(section.page_width.pt), ix0 * points_per_pixel_x))
                top_pt = max(0.0, min(float(section.page_height.pt), iy0 * points_per_pixel_y))
                width_pt = min(float(section.page_width.pt) - left_pt,
                               max(0.0, (ix1 - ix0) * points_per_pixel_x))
                height_pt = min(float(section.page_height.pt) - top_pt,
                                max(0.0, (iy1 - iy0) * points_per_pixel_y))
                _append_positioned_word_picture(
                    page_anchor_paragraph, image_bytes, left_pt, top_pt, width_pt, height_pt,
                    description="PDF embedded image", behind_text=True, relative_height=1,
                )
        else:
            # OCR fallback retains its flow-based picture insertion. Only the
            # experimental native-hybrid route uses absolute page placement.
            for ix0, iy0, ix1, iy1, image_bytes in sorted(image_regions, key=lambda item: item[1]):
                try:
                    width_pt = max(8.0, min(float(section.page_width.pt) * 0.90,
                                            (ix1 - ix0) * points_per_pixel_x))
                    image_paragraph = document.add_paragraph()
                    previous_line_bottom = max(
                        (line_bottom for _line_top, line_bottom, _paragraph in paragraph_positions
                         if line_bottom <= iy0),
                        default=0.0,
                    )
                    vertical_gap_pt = max(0.0, min(120.0, (iy0 - previous_line_bottom) * points_per_pixel_y))
                    image_paragraph.paragraph_format.space_before = Pt(vertical_gap_pt)
                    image_paragraph.paragraph_format.space_after = Pt(2)
                    image_paragraph.add_run().add_picture(io.BytesIO(image_bytes), width=Pt(width_pt))
                    left_pt = max(0.0, min(float(section.page_width.pt) - width_pt,
                                           ix0 * points_per_pixel_x))
                    right_pt = max(0.0, float(section.page_width.pt) - left_pt - width_pt)
                    image_paragraph.paragraph_format.left_indent = Pt(left_pt)
                    image_paragraph.paragraph_format.right_indent = Pt(right_pt)
                    anchor = next((paragraph for line_y, _line_bottom, paragraph in paragraph_positions if line_y > iy0), None)
                    if anchor is not None:
                        prior = inserted_before.get(anchor._p)
                        if prior is None:
                            anchor._p.addprevious(image_paragraph._p)
                        else:
                            prior.addnext(image_paragraph._p)
                        inserted_before[anchor._p] = image_paragraph._p
                except Exception:
                    continue

    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def convert_pdf_to_docx(data: bytes, password: str = "") -> bytes:
    try:
        source = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ValueError("الملف ليس PDF صالحًا.") from exc
    try:
        auth = 0
        if source.needs_pass:
            if not password:
                raise ValueError("الملف محمي. أدخل كلمة المرور الصحيحة أولًا.")
            auth = source.authenticate(password)
            if auth <= 0:
                raise ValueError("كلمة مرور الملف غير صحيحة.")
        if not 1 <= source.page_count <= MAX_CONVERT_PAGES:
            raise ValueError(f"التحويل يدعم من صفحة واحدة إلى {MAX_CONVERT_PAGES} صفحة في الطلب الواحد.")
        if source.needs_pass and auth != 4 and not (source.permissions & pymupdf.PDF_PERM_MODIFY):
            raise PermissionError("كلمة المرور لا تسمح بالتعديل؛ يلزم إذن مالك الملف.")
        with tempfile.TemporaryDirectory(prefix="alfalqi-docx-") as temp_dir:
            pdf_path = Path(temp_dir) / "source.pdf"
            docx_path = Path(temp_dir) / "converted.docx"
            source.save(str(pdf_path), encryption=pymupdf.PDF_ENCRYPT_NONE, garbage=4, deflate=True)
            source.close()
            from pdf2docx import Converter
            converter = Converter(str(pdf_path))
            try:
                converter.convert(str(docx_path), start=0, end=None)
            finally:
                converter.close()
            if not docx_path.is_file():
                raise ValueError("لم ينتج محرك التحويل ملف Word.")
            output = _apply_arabic_direction(docx_path.read_bytes())
            if not output or len(output) > MAX_OUTPUT_BYTES:
                raise ValueError("حجم ملف Word الناتج خارج الحد المسموح.")
            if not output.startswith(b"PK"):
                raise ValueError("ملف Word الناتج غير صالح.")
            return output
    finally:
        if not source.is_closed:
            source.close()


def _docx_tables(document) -> list:
    """Return top-level and nested Word tables once, including tables inside cells."""
    tables = []
    seen_tables = set()

    def visit(container):
        for table in getattr(container, "tables", []):
            table_xml = table._tbl
            if table_xml in seen_tables:
                continue
            seen_tables.add(table_xml)
            tables.append(table)
            seen_cells = set()
            for row in table.rows:
                for cell in row.cells:
                    cell_xml = cell._tc
                    if cell_xml in seen_cells:
                        continue
                    seen_cells.add(cell_xml)
                    visit(cell)

    visit(document)
    return tables


def _docx_text_parts(document) -> list[str]:
    """Collect Word text in document order, including nested tables exactly once."""
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    parts = []
    seen_cells = set()

    def visit(container):
        # Document body and table cells both expose ordered XML children. Walking
        # those children preserves paragraph/table interleaving, unlike the
        # separate .paragraphs and .tables collections.
        parent = container._tc if hasattr(container, "_tc") else container.element.body
        for child in parent.iterchildren():
            if child.tag == qn("w:p"):
                parts.append(Paragraph(child, container).text)
            elif child.tag == qn("w:tbl"):
                table = Table(child, container)
                bidi_element = table._tbl.tblPr.find(qn("w:bidiVisual"))
                bidi_value = (
                    bidi_element.get(qn("w:val"), "1").strip().lower()
                    if bidi_element is not None else "0"
                )
                bidi_visual = bidi_element is not None and bidi_value not in {"0", "false", "off"}
                for row in table.rows:
                    # Word stores cells in logical XML order, but bidiVisual
                    # displays RTL tables from the opposite visual edge.
                    # Follow the visible reading order used by the converter's
                    # RTL table renderer and by the E2E structure audit.
                    cells = reversed(row.cells) if bidi_visual else row.cells
                    for cell in cells:
                        cell_xml = cell._tc
                        if cell_xml in seen_cells:
                            continue
                        seen_cells.add(cell_xml)
                        visit(cell)

    visit(document)
    return parts


def _docx_paragraph_count(document) -> int:
    """Count paragraphs in the body and recursively inside all table cells."""
    count = len(document.paragraphs)
    seen_cells = set()

    def visit(container):
        nonlocal count
        for table in getattr(container, "tables", []):
            for row in table.rows:
                for cell in row.cells:
                    cell_xml = cell._tc
                    if cell_xml in seen_cells:
                        continue
                    seen_cells.add(cell_xml)
                    count += len(cell.paragraphs)
                    visit(cell)

    visit(document)
    return count


def _bounded_sequence_similarity(source_tokens: list[str], output_tokens: list[str], max_tokens: int = 10000) -> tuple[float | None, str]:
    """Compare reading order in aligned local windows to avoid sparse-sample drift."""
    import difflib
    import math

    if not source_tokens or not output_tokens:
        return None, "unavailable"
    limit = max(100, int(max_tokens))
    block_size = 256
    source_length, output_length = len(source_tokens), len(output_tokens)
    sampled = source_length > limit or output_length > limit
    if sampled:
        block_count = max(1, limit // block_size)
        # Select contiguous windows at evenly spaced positions. Unlike taking
        # every Nth token, local edits cannot shift all later sample positions.
    else:
        block_count = max(1, math.ceil(max(source_length, output_length) / block_size))
    matched = 0.0
    compared = 0
    for index in range(block_count):
        if sampled:
            source_start = round(index * max(0, source_length - block_size) / max(1, block_count - 1))
            output_start = round(index * max(0, output_length - block_size) / max(1, block_count - 1))
            source_end = min(source_length, source_start + block_size)
            output_end = min(output_length, output_start + block_size)
        else:
            source_start = round(index * source_length / block_count)
            source_end = round((index + 1) * source_length / block_count)
            output_start = round(index * output_length / block_count)
            output_end = round((index + 1) * output_length / block_count)
        left = source_tokens[source_start:source_end]
        right = output_tokens[output_start:output_end]
        if not left and not right:
            continue
        ratio = difflib.SequenceMatcher(a=left, b=right, autojunk=False).ratio()
        matched += ratio * max(len(left), len(right))
        compared += max(len(left), len(right))
    method = "bounded_chunks" if sampled else "chunked"
    return (round(100 * matched / compared, 2) if compared else None), method

def analyze_pdf_docx_quality(pdf_bytes: bytes, docx_bytes: bytes, source_text_override: str | None = None) -> dict:
    """Return bounded, approximate text and structure indicators for a PDF/DOCX pair."""
    import difflib
    import io
    import re
    import unicodedata
    from collections import Counter
    from docx import Document

    report = {
        "analysis_status": "ok",
        "source_word_count": 0,
        "output_word_count": 0,
        "matched_word_count": 0,
        "text_coverage_percent": None,
        "text_precision_percent": None,
        "text_order_similarity_percent": None,
        "text_order_analysis": "unavailable",
        "source_extractable": False,
        "source_text_basis": "native-pdf",
        "output_paragraph_count": 0,
        "output_table_count": 0,
        "output_image_count": 0,
        "source_image_count": 0,
        "source_image_resource_count": 0,
        "source_image_count_basis": "displayed-placements",
        "source_vector_drawing_count": 0,
        "source_vector_drawing_page_count": 0,
        "output_vector_artwork_count": 0,
        "quality_status": "needs_review",
        "quality_warning": "لم تُثبت مؤشرات الجودة أن النص والتسلسل نُقلا بالكامل؛ راجع ملف Word قبل الاعتماد.",
    }
    try:
        source = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        try:
            if source.needs_pass:
                report["analysis_status"] = "encrypted_source"
                report["quality_warning"] = "تعذر تحليل الملف المحمي؛ راجع النص والتنسيق يدويًا بعد فتحه."
                return report
            if not 1 <= source.page_count <= MAX_CONVERT_PAGES:
                report["analysis_status"] = "page_limit_exceeded"
                report["quality_warning"] = "تعذر قياس الجودة لأن عدد الصفحات خارج حد التحليل."
                return report
            source_parts = []
            source_chars = 0
            for page in source:
                page_text = page.get_text("text") or ""
                source_chars += len(page_text)
                if source_chars > 1_500_000:
                    report["analysis_status"] = "source_text_limit_exceeded"
                    return report
                source_parts.append(page_text)
                displayed_images = count_pdf_image_placements(page)
                if displayed_images is None:
                    report["source_image_count_basis"] = "resource-fallback"
                    report["source_image_count"] += len(page.get_images(full=True))
                else:
                    report["source_image_count"] += displayed_images
                report["source_image_resource_count"] += count_pdf_image_resources(page)
                try:
                    drawing_count = len(page.get_drawings())
                    report["source_vector_drawing_count"] += drawing_count
                    if drawing_count:
                        report["source_vector_drawing_page_count"] += 1
                except Exception:
                    pass
        finally:
            source.close()

        converted = Document(io.BytesIO(docx_bytes))
        output_parts = _docx_text_parts(converted)
        report["output_paragraph_count"] = _docx_paragraph_count(converted)
        report["output_table_count"] = len(_docx_tables(converted))
        report["output_image_count"] = len(converted.inline_shapes)
        from docx.oxml.ns import qn
        for anchored in converted.element.body.iter(qn("wp:anchor")):
            if not any(True for _ in anchored.iter(qn("a:blip"))):
                continue
            doc_properties = anchored.find(qn("wp:docPr"))
            description = doc_properties.get("descr", "") if doc_properties is not None else ""
            if description == "PDF vector artwork overlay":
                report["output_vector_artwork_count"] += 1
            else:
                report["output_image_count"] += 1

        def tokens(value):
            normalized = unicodedata.normalize("NFKC", value).casefold().replace("\u0640", "")
            normalized = re.sub(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]", "", normalized)
            return re.findall(r"\w+", normalized, flags=re.UNICODE)

        native_source_text = "\n".join(source_parts)
        if isinstance(source_text_override, str) and source_text_override.strip():
            # Compare against the exact OCR text stream used to reconstruct scanned
            # pages. This measures DOCX text retention, not OCR accuracy vs ground truth.
            source_text = source_text_override[:1_500_000]
            report["source_text_basis"] = "ocr-reconstruction"
        else:
            source_text = native_source_text
        source_tokens = tokens(source_text)
        output_tokens = tokens("\n".join(output_parts))
        report["source_word_count"] = len(source_tokens)
        report["output_word_count"] = len(output_tokens)
        if not source_tokens:
            report["analysis_status"] = "no_extractable_source_text"
            report["quality_warning"] = "لم يُعثر على نص قابل للمقارنة في PDF؛ قد يكون ممسوحًا ضوئيًا. لا تعتبر التحويل مكتمل الجودة قبل مراجعة النص والصور يدويًا."
            return report
        report["source_extractable"] = True
        overlap = sum((Counter(source_tokens) & Counter(output_tokens)).values())
        report["matched_word_count"] = overlap
        report["text_coverage_percent"] = round(100 * overlap / len(source_tokens), 2)
        if output_tokens:
            report["text_precision_percent"] = round(100 * overlap / len(output_tokens), 2)
        # Keep sequence analysis bounded while still evaluating long documents.
        order_similarity, order_method = _bounded_sequence_similarity(
            source_tokens, output_tokens, max_tokens=3000
        )
        report["text_order_similarity_percent"] = order_similarity
        report["text_order_analysis"] = order_method
        coverage = report["text_coverage_percent"]
        precision = report["text_precision_percent"]
        order = report["text_order_similarity_percent"]
        if coverage is not None and precision is not None and order is not None:
            reasons = []
            if coverage < 95:
                reasons.append(f"تغطية النص {coverage}% أقل من 95%")
            if precision < 95:
                reasons.append(f"مطابقة النص {precision}% أقل من 95%")
            if order < 90:
                reasons.append(f"تشابه ترتيب النص {order}% أقل من 90%")
            source_images = report["source_image_count"]
            output_images = report["output_image_count"]
            if source_images > output_images:
                reasons.append(
                    f"عدد صور المصدر {source_images} أكبر من الصور المنقولة إلى Word {output_images}"
                )
            if reasons:
                report["quality_status"] = "needs_review"
                report["quality_warning"] = "التحويل يحتاج مراجعة: " + "؛ ".join(reasons) + "."
            else:
                report["quality_status"] = "good"
                report["quality_warning"] = ""
        else:
            report["quality_status"] = "needs_review"
            report["quality_warning"] = "تعذر قياس أحد مؤشرات النص؛ راجع ترتيب الفقرات ومحتوى Word يدويًا."
        return report
    except Exception:
        report["analysis_status"] = "analysis_unavailable"
        report["quality_status"] = "needs_review"
        report["quality_warning"] = "تعذر تحليل جودة التحويل آليًا؛ راجع النص والتنسيق يدويًا."
        return report
