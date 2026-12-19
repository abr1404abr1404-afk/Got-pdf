"""PyMuPDF adapter that imports native PDF text into Alfalqi's canonical model.

The adapter is inspection-only: it never modifies the source PDF or emits a
replacement file. Engine-specific coordinates are normalized at this boundary.
"""
from __future__ import annotations

from hashlib import sha256
import json
from uuid import NAMESPACE_URL, uuid5
from typing import Any

MAX_OBJECTS = 250_000
MAX_TEXT_CHARS = 5_000_000

import pymupdf

from document_model import (
    DocumentObject, DocumentPage, DocumentSnapshot, EngineObjectRef,
    Rect, stable_object_id,
)


def _digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return sha256(encoded.encode("utf-8")).hexdigest()


def inspect_pdf_to_snapshot(
    pdf_bytes: bytes, *, max_pages: int = 500,
    max_objects: int = MAX_OBJECTS,
    max_text_chars: int = MAX_TEXT_CHARS,
) -> DocumentSnapshot:
    """Inspect PDF pages and native text spans without changing input bytes.

    Page geometry uses unrotated CropBox coordinates with a top-left origin.
    PyMuPDF's text coordinates are expressed in its unrotated page space;
    CropBox offsets are subtracted before records enter the canonical model.
    """
    if not isinstance(pdf_bytes, (bytes, bytearray, memoryview)) or not pdf_bytes:
        raise ValueError("A non-empty PDF byte sequence is required.")
    raw = bytes(pdf_bytes)
    if not raw.startswith(b"%PDF-"):
        raise ValueError("The uploaded file does not have a PDF header.")
    if not isinstance(max_pages, int) or max_pages < 1 or max_pages > 2000:
        raise ValueError("max_pages must be an integer between 1 and 2000.")

    if not isinstance(max_objects, int) or isinstance(max_objects, bool) or not 1 <= max_objects <= MAX_OBJECTS:
        raise ValueError(f"max_objects must be an integer between 1 and {MAX_OBJECTS}.")
    if not isinstance(max_text_chars, int) or isinstance(max_text_chars, bool) or not 1 <= max_text_chars <= MAX_TEXT_CHARS:
        raise ValueError(f"max_text_chars must be an integer between 1 and {MAX_TEXT_CHARS}.")

    source_hash = sha256(raw).hexdigest()
    document_id = str(uuid5(NAMESPACE_URL, "alfaqi:pdf:sha256:" + source_hash))
    try:
        document = pymupdf.open(stream=raw, filetype="pdf")
    except Exception as exc:
        raise ValueError("The PDF could not be opened for inspection.") from exc

    try:
        if document.is_encrypted:
            raise ValueError("Encrypted PDFs must be unlocked before document inspection.")
        if document.page_count < 1:
            raise ValueError("The PDF contains no pages.")
        if document.page_count > max_pages:
            raise ValueError(f"The PDF has {document.page_count} pages; the inspection limit is {max_pages}.")

        pages: list[DocumentPage] = []
        class _BoundedObjects(list):
            text_chars = 0

            def append(self, item: DocumentObject) -> None:
                if len(self) >= max_objects:
                    raise ValueError(f"PDF object count exceeds the inspection limit of {max_objects}.")
                text_length = len(item.text or "") if item.kind == "text" else 0
                if self.text_chars + text_length > max_text_chars:
                    raise ValueError(f"PDF text exceeds the inspection limit of {max_text_chars} characters.")
                self.text_chars += text_length
                super().append(item)

        objects: _BoundedObjects = _BoundedObjects()
        for page_index in range(document.page_count):
            page = document.load_page(page_index)
            crop = page.cropbox
            width = float(crop.width)
            height = float(crop.height)
            page_id = str(uuid5(NAMESPACE_URL, f"alfqi:{document_id}:page:{page_index}"))
            pages.append(DocumentPage(
                page_id=page_id,
                index=page_index,
                width=width,
                height=height,
                rotation=int(page.rotation) % 360,
                crop_box=Rect(0, 0, width, height),
                metadata={
                    "source_engine": "pymupdf",
                    "source_page_index": page_index,
                    "coordinate_space": "unrotated-cropbox-top-left-points",
                    "cropbox_origin": [float(crop.x0), float(crop.y0)],
                    "mediabox": [float(page.mediabox.x0), float(page.mediabox.y0),
                                 float(page.mediabox.x1), float(page.mediabox.y1)],
                },
            ))

            try:
                text_page = page.get_text("dict", sort=False)
            except Exception as exc:
                raise ValueError(f"Text extraction failed on page {page_index + 1}.") from exc

            for block_index, block in enumerate(text_page.get("blocks", [])):
                if block.get("type") != 0:
                    continue
                for line_index, line in enumerate(block.get("lines", [])):
                    direction = line.get("dir", (1.0, 0.0))
                    for span_index, span in enumerate(line.get("spans", [])):
                        text = str(span.get("text", ""))
                        if not text.strip():
                            continue
                        bbox = span.get("bbox")
                        if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                            continue
                        # Text span bboxes from get_text("dict") are already
                        # expressed in the visible page's CropBox-local coordinate
                        # space. Unlike drawing/image/annotation geometry below,
                        # subtracting crop.x0/crop.y0 here would apply the crop
                        # translation twice and move text outside the page.
                        x0, y0, x1, y1 = (float(value) for value in bbox)
                        if x1 < x0 or y1 < y0:
                            continue
                        bounds = Rect(x0, y0, x1, y1)
                        source_id = (
                            f"page:{page_index}/block:{block_index}/"
                            f"line:{line_index}/span:{span_index}"
                        )
                        fingerprint_payload = {
                            "text": text,
                            "font": span.get("font"),
                            "size": span.get("size"),
                            "flags": span.get("flags"),
                            "color": span.get("color"),
                            "bbox": [round(value, 4) for value in (x0, y0, x1, y1)],
                        }
                        fingerprint = _digest(fingerprint_payload)
                        engine_ref = EngineObjectRef("pymupdf", source_id, fingerprint)
                        object_id = stable_object_id(document_id, page_id, engine_ref)
                        objects.append(DocumentObject(
                            object_id=object_id,
                            page_id=page_id,
                            kind="text",
                            bounds=bounds,
                            source_refs=(engine_ref,),
                            text=text,
                            z_order=len(objects),
                            editable=False,
                            metadata={
                                "font": str(span.get("font", "")),
                                "font_size": float(span.get("size", 0.0)),
                                "font_flags": int(span.get("flags", 0)),
                                "color": int(span.get("color", 0)),
                                "text_direction": [float(direction[0]), float(direction[1])]
                                    if isinstance(direction, (list, tuple)) and len(direction) >= 2
                                    else [1.0, 0.0],
                                "origin": list(span.get("origin", ())),
                                "ascender": span.get("ascender"),
                                "descender": span.get("descender"),
                            },
                        ))

            # Image placements are separate logical objects from their underlying
            # shared image resources; each placement gets its own source identity.
            try:
                image_records = page.get_image_info(xrefs=True)
            except (AttributeError, RuntimeError):
                image_records = []
            for image_index, info in enumerate(image_records):
                bbox = info.get("bbox")
                if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                    continue
                # Image placement bboxes are returned in page-local
                # coordinates after CropBox application.
                x0, y0, x1, y1 = (float(value) for value in bbox)
                if x1 <= x0 or y1 <= y0:
                    continue
                image_xref = int(info.get("xref", 0) or 0)
                image_payload = {
                    "xref": image_xref, "width": info.get("width"),
                    "height": info.get("height"), "bpc": info.get("bpc"),
                    "colorspace": info.get("colorspace"),
                    "bbox": [round(value, 4) for value in (x0, y0, x1, y1)],
                    "digest": bytes(info.get("digest", b"")).hex()
                        if isinstance(info.get("digest"), (bytes, bytearray)) else str(info.get("digest", "")),
                }
                image_ref = EngineObjectRef(
                    "pymupdf", f"page:{page_index}/image:{image_index}/xref:{image_xref}",
                    _digest(image_payload),
                )
                objects.append(DocumentObject(
                    object_id=stable_object_id(document_id, page_id, image_ref),
                    page_id=page_id, kind="image", bounds=Rect(x0, y0, x1, y1),
                    source_refs=(image_ref,), z_order=len(objects), editable=False,
                    metadata={
                        "xref": image_xref, "pixel_width": info.get("width"),
                        "pixel_height": info.get("height"), "bits_per_component": info.get("bpc"),
                        "colorspace": info.get("colorspace"),
                    },
                ))

            # Vector paths are kept as source-backed objects. They are not
            # advertised as editable until an edit adapter can preserve semantics.
            try:
                drawing_records = page.get_drawings()
            except (AttributeError, RuntimeError):
                drawing_records = []
            for path_index, drawing in enumerate(drawing_records):
                rect = drawing.get("rect")
                if rect is None:
                    continue
                # get_drawings() already reports page-local coordinates
                # after CropBox application, just like text span bboxes.
                # Do not subtract the CropBox origin a second time.
                x0, y0, x1, y1 = (
                    float(rect.x0), float(rect.y0),
                    float(rect.x1), float(rect.y1),
                )
                if x1 < x0 or y1 < y0:
                    continue
                path_payload = {
                    "rect": [round(value, 4) for value in (x0, y0, x1, y1)],
                    "items": [str(item) for item in drawing.get("items", [])],
                    "type": drawing.get("type"), "fill": drawing.get("fill"),
                    "color": drawing.get("color"), "width": drawing.get("width"),
                }
                path_ref = EngineObjectRef(
                    "pymupdf", f"page:{page_index}/path:{path_index}", _digest(path_payload)
                )
                objects.append(DocumentObject(
                    object_id=stable_object_id(document_id, page_id, path_ref),
                    page_id=page_id, kind="path", bounds=Rect(x0, y0, x1, y1),
                    source_refs=(path_ref,), z_order=len(objects), editable=False,
                    metadata={
                        "path_type": drawing.get("type"),
                        "stroke_color": drawing.get("color"),
                        "fill_color": drawing.get("fill"),
                        "stroke_width": drawing.get("width"),
                        "opacity": drawing.get("opacity"),
                        "close_path": drawing.get("closePath"),
                        "item_count": len(drawing.get("items", [])),
                    },
                ))

            # Annotations remain distinct from page content and retain their
            # PDF annotation identity and flags for later specialized editing.
            try:
                annotation_records = list(page.annots() or [])
            except (AttributeError, RuntimeError):
                annotation_records = []
            for annotation_index, annotation in enumerate(annotation_records):
                rect = annotation.rect
                # Annotation rectangles follow the page's current
                # CropBox-local coordinate system; retain them as returned.
                x0, y0, x1, y1 = (
                    float(rect.x0), float(rect.y0),
                    float(rect.x1), float(rect.y1),
                )
                annotation_info = dict(annotation.info or {})
                annotation_payload = {
                    "type": annotation.type, "info": annotation_info,
                    "rect": [round(value, 4) for value in (x0, y0, x1, y1)],
                }
                annotation_ref = EngineObjectRef(
                    "pymupdf", f"page:{page_index}/annotation:{annotation_index}",
                    _digest(annotation_payload),
                )
                objects.append(DocumentObject(
                    object_id=stable_object_id(document_id, page_id, annotation_ref),
                    page_id=page_id, kind="annotation", bounds=Rect(x0, y0, x1, y1),
                    source_refs=(annotation_ref,), z_order=len(objects), editable=False,
                    metadata={"annotation_type": annotation.type, "info": annotation_info},
                ))

            # Interactive widgets are not merged into annotation records.
            try:
                widget_records = list(page.widgets() or [])
            except (AttributeError, RuntimeError):
                widget_records = []
            for widget_index, widget in enumerate(widget_records):
                rect = widget.rect
                # Widget rectangles are already relative to the visible
                # page; avoid applying the CropBox translation twice.
                x0, y0, x1, y1 = (
                    float(rect.x0), float(rect.y0),
                    float(rect.x1), float(rect.y1),
                )
                widget_payload = {
                    "name": widget.field_name, "type": widget.field_type,
                    "value": widget.field_value,
                    "rect": [round(value, 4) for value in (x0, y0, x1, y1)],
                }
                widget_ref = EngineObjectRef(
                    "pymupdf", f"page:{page_index}/widget:{widget_index}", _digest(widget_payload)
                )
                objects.append(DocumentObject(
                    object_id=stable_object_id(document_id, page_id, widget_ref),
                    page_id=page_id, kind="form_field", bounds=Rect(x0, y0, x1, y1),
                    source_refs=(widget_ref,), z_order=len(objects), editable=False,
                    metadata={
                        "field_name": widget.field_name,
                        "field_type": widget.field_type_string,
                        "field_value": widget.field_value,
                        "field_flags": widget.field_flags,
                    },
                ))

            # Link annotations have their own geometry and destination/action.
            for link_index, link in enumerate(page.get_links()):
                rect = link.get("from")
                if rect is None:
                    continue
                # Link rectangles are already CropBox-local. Rotation changes
                # their display-space orientation, so undo only that transform;
                # subtracting the CropBox origin here would shift them twice.
                if page.rotation:
                    rect = rect * page.derotation_matrix
                x0, y0, x1, y1 = (
                    float(rect.x0), float(rect.y0),
                    float(rect.x1), float(rect.y1),
                )
                link_payload = {
                    "kind": link.get("kind"), "uri": link.get("uri"),
                    "page": link.get("page"), "to": str(link.get("to")),
                    "rect": [round(value, 4) for value in (x0, y0, x1, y1)],
                }
                link_ref = EngineObjectRef(
                    "pymupdf", f"page:{page_index}/link:{link_index}", _digest(link_payload)
                )
                objects.append(DocumentObject(
                    object_id=stable_object_id(document_id, page_id, link_ref),
                    page_id=page_id, kind="link", bounds=Rect(x0, y0, x1, y1),
                    source_refs=(link_ref,), z_order=len(objects), editable=False,
                    metadata=link_payload,
                ))

        return DocumentSnapshot(
            document_id=document_id,
            revision=0,
            pages=tuple(pages),
            objects=tuple(objects),
            source_sha256=source_hash,
            metadata={
                "import_engine": "pymupdf",
                "import_mode": "read_only_native_text",
                "page_count": len(pages),
                "object_count": len(objects),
            },
        )
    finally:
        document.close()


__all__ = ["inspect_pdf_to_snapshot", "MAX_OBJECTS", "MAX_TEXT_CHARS"]
