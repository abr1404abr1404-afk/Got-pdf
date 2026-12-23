"""Read-only structural preservation checks for PDF edit/export validation."""
from __future__ import annotations
from collections import Counter
from hashlib import sha256
import json
from typing import Any, Iterable
import pymupdf

MAX_INPUT_BYTES = 50 * 1024 * 1024
MAX_PAGES = 200
CATEGORIES = {"page_count", "geometry", "rotation", "links", "annotations", "widgets", "images", "fonts", "toc", "metadata"}

def _open(data: bytes, label: str):
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise ValueError(f"{label}: PDF data must be non-empty bytes.")
    if len(data) > MAX_INPUT_BYTES:
        raise ValueError(f"{label}: PDF exceeds the 50 MB validation limit.")
    try:
        doc = pymupdf.open(stream=bytes(data), filetype="pdf")
    except Exception as exc:
        raise ValueError(f"{label}: invalid PDF.") from exc
    if doc.needs_pass:
        doc.close()
        raise ValueError(f"{label}: password-protected PDFs are not supported.")
    if not 1 <= doc.page_count <= MAX_PAGES:
        count = doc.page_count
        doc.close()
        raise ValueError(f"{label}: page count must be between 1 and {MAX_PAGES}; got {count}.")
    return doc

def _rect(rect: Any) -> list[float]:
    return [round(float(v), 3) for v in (rect.x0, rect.y0, rect.x1, rect.y1)]

def _signature(page) -> dict[str, Any]:
    text = page.get_text("text", sort=True) or ""
    links = []
    for link in page.get_links():
        links.append({
            "kind": int(link.get("kind", 0)), "uri": link.get("uri"),
            "page": link.get("page"), "file": link.get("file"),
            "to": [round(float(v), 3) for v in link["to"]] if link.get("to") else None,
            "rect": _rect(link["from"]) if link.get("from") else None,
        })
    links.sort(key=lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False))
    annotations = []
    annot = page.first_annot
    while annot:
        info = annot.info or {}
        annotations.append({
            "type": annot.type[1] if annot.type else None, "rect": _rect(annot.rect),
            "flags": int(annot.flags), "content": info.get("content") or "",
            "title": info.get("title") or "", "subject": info.get("subject") or "",
        })
        annot = annot.next
    annotations.sort(key=lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False))
    widgets = []
    widget = page.first_widget
    while widget:
        widgets.append({
            "name": widget.field_name or "", "type": int(widget.field_type),
            "rect": _rect(widget.rect),
            "value": str(widget.field_value) if widget.field_value is not None else None,
            "flags": int(widget.field_flags),
        })
        widget = widget.next
    widgets.sort(key=lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False))
    images = Counter(tuple(str(v) for v in item[2:]) for item in page.get_images(full=True))
    fonts = Counter(tuple(str(v) for v in (item[1], item[2], item[3], item[4])) for item in page.get_fonts(full=True))
    def fingerprint(items: list[Any]) -> dict[str, Any]:
        canonical = json.dumps(items, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return {"count": len(items), "sha256": sha256(canonical.encode("utf-8")).hexdigest()}

    # Never return link targets, annotation text, form values, or resource identifiers.
    return {
        "mediabox": _rect(page.mediabox), "cropbox": _rect(page.cropbox),
        "rotation": int(page.rotation), "text_chars": len(text),
        "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
        "links": fingerprint(links), "annotations": fingerprint(annotations),
        "widgets": fingerprint(widgets),
        "images": fingerprint(sorted([[list(k), n] for k, n in images.items()])),
        "fonts": fingerprint(sorted([[list(k), n] for k, n in fonts.items()])),
    }

def _document_signatures(doc) -> dict[str, Any]:
    """Hash document-level navigation and metadata without exposing their contents."""
    toc = doc.get_toc()
    metadata = doc.metadata or {}
    canonical_metadata = {str(key): str(value or "") for key, value in sorted(metadata.items())}
    return {
        "toc_entries": len(toc),
        "toc_sha256": sha256(json.dumps(toc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest(),
        "metadata_present": bool(any(canonical_metadata.values())),
        "metadata_sha256": sha256(json.dumps(canonical_metadata, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest(),
    }

def inspect_pdf_structure(data: bytes) -> dict[str, Any]:
    """Return a privacy-conscious inventory; extracted text and metadata values are never returned."""
    doc = _open(data, "PDF")
    try:
        return {"page_count": doc.page_count, "pages": [_signature(p) for p in doc],
                **_document_signatures(doc)}
    finally:
        doc.close()

def validate_pdf_preservation(original: bytes, revised: bytes, *, allow: Iterable[str] = (), allow_pages: dict[str, Iterable[int]] | None = None) -> dict[str, Any]:
    """Fail closed on structural changes not explicitly allowed globally or on named 1-based pages."""
    allowed = set(allow)
    page_allowances = {category: set(pages) for category, pages in (allow_pages or {}).items()}
    unknown = (allowed | set(page_allowances)) - CATEGORIES
    invalid_pages = {category: sorted((repr(page) for page in pages
                                           if isinstance(page, bool) or not isinstance(page, int) or page < 1))
                     for category, pages in page_allowances.items()}
    invalid_pages = {category: pages for category, pages in invalid_pages.items() if pages}
    if invalid_pages:
        raise ValueError("Page allowances must contain positive 1-based page numbers.")
    if unknown:
        raise ValueError(f"Unknown preservation categories: {', '.join(sorted(unknown))}.")
    before, after = inspect_pdf_structure(original), inspect_pdf_structure(revised)
    changes = []
    def record(category, page, old, new):
        is_allowed = category in allowed or (page is not None and page in page_allowances.get(category, set()))
        if old != new:
            changes.append({"category": category, "page": page, "allowed": is_allowed,
                            "before": old, "after": new})
    record("page_count", None, before["page_count"], after["page_count"])
    record("toc", None,
           {"entries": before["toc_entries"], "sha256": before["toc_sha256"]},
           {"entries": after["toc_entries"], "sha256": after["toc_sha256"]})
    record("metadata", None,
           {"present": before["metadata_present"], "sha256": before["metadata_sha256"]},
           {"present": after["metadata_present"], "sha256": after["metadata_sha256"]})
    for index in range(min(before["page_count"], after["page_count"])):
        old, new, number = before["pages"][index], after["pages"][index], index + 1
        record("geometry", number,
               {"mediabox": old["mediabox"], "cropbox": old["cropbox"]},
               {"mediabox": new["mediabox"], "cropbox": new["cropbox"]})
        record("rotation", number, old["rotation"], new["rotation"])
        for category in ("links", "annotations", "widgets", "images", "fonts"):
            record(category, number, old[category], new[category])
    text_changes = []
    for index in range(min(before["page_count"], after["page_count"])):
        old, new = before["pages"][index], after["pages"][index]
        if old["text_sha256"] != new["text_sha256"]:
            text_changes.append({"page": index + 1, "before_chars": old["text_chars"],
                "after_chars": new["text_chars"], "before_sha256": old["text_sha256"],
                "after_sha256": new["text_sha256"]})
    violations = [item for item in changes if not item["allowed"]]
    return {"valid": not violations, "original_page_count": before["page_count"],
        "revised_page_count": after["page_count"], "structural_changes": changes,
        "text_changes": text_changes, "violations": violations,
        "checked_categories": sorted(CATEGORIES), "allowed_categories": sorted(allowed), "allowed_pages": {key: sorted(value) for key, value in sorted(page_allowances.items())},
        "scope": "read_only_structural_validation",
        "limitations": [
            "Text fingerprints detect change but do not assess semantic correctness or reading order.",
            "Image and font checks compare resource signatures, not pixel-perfect visual fidelity.",
            "New or removed pages are reported through page_count; per-page checks cover shared indexes only.",
            "A passing result does not prove accessibility or absence of subtle rendering regressions.",
        ]}
