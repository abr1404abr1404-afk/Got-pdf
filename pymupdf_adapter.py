"""PyMuPDF adapter that imports native PDF text into Alfalqi's canonical model.

The adapter is inspection-only: it never modifies the source PDF or emits a
replacement file. Engine-specific coordinates are normalized at this boundary.
"""
from __future__ import annotations

from hashlib import sha256
import json
from uuid import NAMESPACE_URL, uuid5
from typing import Any

import pymupdf

from document_model import (
    DocumentObject, DocumentPage, DocumentSnapshot, EngineObjectRef,
    Rect, stable_object_id,
)


def _digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return sha256(encoded.encode("utf-8")).hexdigest()


def inspect_pdf_to_snapshot(pdf_bytes: bytes, *, max_pages: int = 500) -> DocumentSnapshot:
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
        objects: list[DocumentObject] = []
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
                        # PyMuPDF reports unrotated page coordinates; shift the
                        # CropBox origin so all engines share the same page-local space.
                        x0, y0, x1, y1 = (
                            float(bbox[0]) - float(crop.x0),
                            float(bbox[1]) - float(crop.y0),
                            float(bbox[2]) - float(crop.x0),
                            float(bbox[3]) - float(crop.y0),
                        )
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


__all__ = ["inspect_pdf_to_snapshot"]
