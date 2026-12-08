"""Read-only planning for Alfalqi's multi-engine PDF operation pipeline.

This module never opens, mutates, or writes a PDF. It converts requested
operations into deterministic steps and reports capability/runtime gaps.
"""
from __future__ import annotations

from typing import Any, Iterable


ENGINE_CATALOG: dict[str, dict[str, Any]] = {
    "pdfjs": {"layer": "browser", "state": "source_present",
              "capabilities": ["render", "text_extract", "text_geometry", "search", "thumbnails"]},
    "pdf_lib": {"layer": "browser", "state": "source_present",
                "capabilities": ["create_pdf", "add_overlay", "page_operations", "form_fill", "serialize"]},
    "pymupdf": {"layer": "server", "state": "declared_dependency",
                "capabilities": ["render", "text_extract", "text_geometry", "object_inspect",
                                 "isolated_text_delete", "guarded_text_replace", "image_edit",
                                 "simple_vector_edit", "redact", "compress", "page_operations",
                                 "pdf_to_docx_source", "searchable_pdf_layer"]},
    "pillow": {"layer": "server", "state": "declared_dependency",
               "capabilities": ["image_render_compare", "raster_composition"]},
    "opencv": {"layer": "server_and_browser", "state": "declared_dependency_and_floating_browser_cdn",
               "capabilities": ["image_preprocess", "deskew", "perspective_crop", "image_cleanup"]},
    "tesseract": {"layer": "browser_and_server", "state": "runtime_probe_required",
                  "capabilities": ["ocr_words", "ocr_lines", "ocr_confidence"]},
    "paddleocr": {"layer": "optional_worker", "state": "optional_opt_in",
                  "capabilities": ["ocr_words", "ocr_lines", "ocr_confidence", "layout_regions"]},
    "easyocr": {"layer": "optional_worker", "state": "optional_opt_in",
                "capabilities": ["ocr_words", "ocr_lines", "ocr_confidence"]},
    "surya": {"layer": "optional_worker", "state": "optional_opt_in",
              "capabilities": ["ocr_words", "ocr_lines", "layout_regions"]},
    "paddleocr_vl": {"layer": "optional_worker", "state": "optional_opt_in",
                     "capabilities": ["document_parse", "layout_regions", "table_regions"]},
    "qpdf": {"layer": "server_candidate", "state": "candidate_not_installed",
             "capabilities": ["structural_transform", "linearize", "repair", "page_operations"]},
    "pdfium": {"layer": "browser_or_server_candidate", "state": "candidate_not_installed",
               "capabilities": ["render", "text_geometry", "low_level_pdf"]},
    "harfbuzz": {"layer": "text_layout_candidate", "state": "candidate_not_installed",
                 "capabilities": ["arabic_shaping", "glyph_positioning"]},
    "fontkit": {"layer": "text_layout_candidate", "state": "candidate_not_installed",
                "capabilities": ["font_metrics", "font_embedding"]},
    "mupdf": {"layer": "server_or_browser_candidate", "state": "candidate_not_installed",
              "capabilities": ["render", "text_extract", "annotation", "pdf_transform"]},
    "alfalqi": {"layer": "orchestration", "state": "source_present",
                "capabilities": ["page_routing", "candidate_fusion", "style_analysis", "snapshot_reconcile"]},
    "muharaf": {"layer": "optional_worker", "state": "optional_opt_in",
                "capabilities": ["handwriting_line_segmentation"]},
}

# Each step is an Alfalqi-owned operation contract, not a direct engine call.
OPERATION_PLANS: dict[str, list[dict[str, Any]]] = {
    "edit_document": [
        {"id": "inspect_native", "engine": "pymupdf", "capability": "text_extract",
         "purpose": "Read the existing text layer and its geometry before attempting any replacement.",
         "when": "always"},
        {"id": "inspect_objects", "engine": "pymupdf", "capability": "object_inspect",
         "purpose": "Identify editable text spans, images, vectors, forms and unsupported source objects.",
         "when": "always"},
        {"id": "cross_check", "engine": "pdfjs", "capability": "text_extract",
         "purpose": "Cross-check native text and page geometry against the browser viewer.",
         "when": "when_browser_snapshot_available"},
        {"id": "route_page", "engine": "alfalqi", "capability": "page_routing",
         "purpose": "Choose the safest editing path per page and mark missing or uncertain regions.",
         "when": "always"},
        {"id": "native_replace", "engine": "pymupdf", "capability": "guarded_text_replace",
         "purpose": "Edit the original PDF text only when the selected source span is supported and isolated.",
         "when": "when_native_span_is_supported"},
        {"id": "render_scan", "engine": "pymupdf", "capability": "render",
         "purpose": "Render only scanned pages or regions that have no usable native text.",
         "when": "when_text_layer_is_missing_or_incomplete"},
        {"id": "ocr", "engine": "tesseract", "capability": "ocr_words",
         "purpose": "Recognize missing regions; configured specialist engines may add independent candidates.",
         "when": "when_text_layer_is_missing_or_incomplete"},
        {"id": "style_analysis", "engine": "alfalqi", "capability": "style_analysis",
         "purpose": "Estimate ink color, background complexity and whether lettering may be decorative or handwritten.",
         "when": "when_reconstructing_image_text"},
        {"id": "fuse_candidates", "engine": "alfalqi", "capability": "candidate_fusion",
         "purpose": "Reconcile native text and OCR candidates by page identity and geometry; flag disagreements.",
         "when": "when_multiple_candidates_exist"},
        {"id": "overlay_fallback", "engine": "pdf_lib", "capability": "add_overlay",
         "purpose": "Use the existing visual overlay path only when true source-text editing is unsupported.",
         "when": "when_native_edit_is_unsupported_or_rejected"},
        {"id": "roundtrip_validate", "engine": "pymupdf", "capability": "render",
         "purpose": "Reopen the exported PDF and validate text, geometry, page count and rendered appearance.",
         "when": "always"},
        {"id": "visual_review", "engine": "pdfjs", "capability": "render",
         "purpose": "Show the validated result and any unresolved OCR or layout warnings to the user.",
         "when": "always"},
    ],
    "render_page": [
        {"id": "render", "engine": "pdfjs", "capability": "render", "purpose": "Render the page in the browser viewer."},
    ],
    "extract_text": [
        {"id": "extract", "engine": "pymupdf", "capability": "text_extract", "purpose": "Extract native text and geometry on the server."},
        {"id": "cross_check", "engine": "pdfjs", "capability": "text_extract", "purpose": "Cross-check browser text extraction when available."},
    ],
    "inspect_objects": [
        {"id": "inspect", "engine": "pymupdf", "capability": "object_inspect", "purpose": "Inspect text, images, vectors and annotations."},
    ],
    "add_overlay": [
        {"id": "compose", "engine": "pdf_lib", "capability": "add_overlay", "purpose": "Add user-created text, image or drawing overlays."},
        {"id": "validate", "engine": "pymupdf", "capability": "render", "purpose": "Reopen and render the output for validation."},
    ],
    "reorder_pages": [
        {"id": "reorder", "engine": "pdf_lib", "capability": "page_operations", "purpose": "Apply page ordering in the browser export path."},
        {"id": "validate", "engine": "pymupdf", "capability": "render", "purpose": "Verify page count, dimensions and rendered output."},
    ],
    "fill_forms": [
        {"id": "fill", "engine": "pdf_lib", "capability": "form_fill", "purpose": "Fill supported AcroForm fields."},
        {"id": "validate", "engine": "pymupdf", "capability": "text_extract", "purpose": "Reopen and verify field values and document integrity."},
    ],
    "edit_isolated_text": [
        {"id": "inspect", "engine": "pymupdf", "capability": "object_inspect", "purpose": "Re-identify the selected text span and verify its fingerprint."},
        {"id": "replace", "engine": "pymupdf", "capability": "guarded_text_replace", "purpose": "Use the existing bounded isolated-span replacement path."},
        {"id": "validate", "engine": "pymupdf", "capability": "text_extract", "purpose": "Verify replacement and neighboring text after reopening."},
        {"id": "visual_check", "engine": "pdfjs", "capability": "render", "purpose": "Provide a browser preview for user approval."},
    ],
    "edit_paragraph": [
        {"id": "inspect", "engine": "pymupdf", "capability": "text_geometry", "purpose": "Collect positioned text spans and geometry."},
        {"id": "shape", "engine": "harfbuzz", "capability": "arabic_shaping", "purpose": "Shape Arabic and mixed-direction text."},
        {"id": "font", "engine": "fontkit", "capability": "font_metrics", "purpose": "Resolve font metrics and embedding."},
        {"id": "reflow", "engine": "pymupdf", "capability": "paragraph_reflow", "purpose": "Reconstruct paragraph layout and affected region."},
        {"id": "validate", "engine": "pdfjs", "capability": "render", "purpose": "Validate visual output and text selection."},
    ],
    "ocr_searchable_pdf": [
        {"id": "native_text", "engine": "pymupdf", "capability": "text_extract", "purpose": "Detect pages that already contain usable native text."},
        {"id": "render_scan", "engine": "pymupdf", "capability": "render", "purpose": "Render only pages that need OCR."},
        {"id": "recognize", "engine": "tesseract", "capability": "ocr_words", "purpose": "Run baseline OCR; optional workers may be selected for difficult pages."},
        {"id": "fuse", "engine": "pymupdf", "capability": "text_geometry", "purpose": "Normalize OCR geometry and compare with native text."},
        {"id": "write_layer", "engine": "pymupdf", "capability": "searchable_pdf_layer", "purpose": "Create a searchable text layer using the existing pipeline."},
        {"id": "validate", "engine": "pdfjs", "capability": "text_extract", "purpose": "Reopen and verify search/copy text and page alignment."},
    ],
    "redact": [
        {"id": "inspect", "engine": "pymupdf", "capability": "object_inspect", "purpose": "Validate target regions and intersecting content."},
        {"id": "redact", "engine": "pymupdf", "capability": "redact", "purpose": "Remove underlying content using the existing redaction path."},
        {"id": "verify", "engine": "pymupdf", "capability": "text_extract", "purpose": "Confirm target text is absent from extracted content."},
        {"id": "visual_check", "engine": "pdfjs", "capability": "render", "purpose": "Preview the resulting pages."},
    ],
    "compress": [
        {"id": "optimize", "engine": "pymupdf", "capability": "compress", "purpose": "Run the selected compression profile."},
        {"id": "validate", "engine": "pdfjs", "capability": "render", "purpose": "Reopen and compare page rendering."},
    ],
    "compare": [
        {"id": "text_diff", "engine": "pymupdf", "capability": "text_extract", "purpose": "Compare extractable text and page geometry."},
        {"id": "visual_diff", "engine": "pillow", "capability": "image_render_compare", "purpose": "Compare rendered page pixels."},
    ],
}


def _engine_state(engine: str, availability: dict[str, bool] | None) -> str:
    if availability is not None and engine in availability:
        return "available" if availability[engine] else "unavailable"
    return str(ENGINE_CATALOG[engine]["state"])


def build_operation_plan(
    operations: Iterable[str],
    *,
    availability: dict[str, bool] | None = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a deterministic, read-only plan for one or more document operations.

    availability is an explicit runtime probe result keyed by engine ID.
    Without it, the plan reports source/deployment status rather than claiming
    that a dependency or optional remote worker is currently reachable.
    """
    requested = list(operations)
    if not requested:
        raise ValueError("At least one operation is required.")
    if len(requested) > 20:
        raise ValueError("At most 20 operations may be planned at once.")
    invalid = [item for item in requested if not isinstance(item, str) or item not in OPERATION_PLANS]
    if invalid:
        raise ValueError("Unsupported operation(s): " + ", ".join(map(str, invalid)))

    runtime = dict(availability) if availability is not None else None
    profile = dict(context or {})
    steps: list[dict[str, Any]] = []
    unavailable: list[dict[str, str]] = []
    selected: list[str] = []
    warnings: list[str] = []
    blocked = False
    partial = False

    for op_index, operation in enumerate(requested):
        previous_step: str | None = None
        for template in OPERATION_PLANS[operation]:
            engine = template["engine"]
            capability = template["capability"]
            state = _engine_state(engine, runtime)
            catalog = ENGINE_CATALOG[engine]
            if capability not in catalog["capabilities"] and state != "unavailable":
                state = "capability_not_implemented"
            step_id = f"{op_index + 1}.{template['id']}"
            declared = state in {
                "source_present", "declared_dependency",
                "declared_dependency_and_floating_browser_cdn",
                "runtime_probe_required", "optional_opt_in",
            }
            if state not in {"available", "candidate_not_installed", "unavailable", "capability_not_implemented"}:
                partial = True
            if state in {"candidate_not_installed", "unavailable", "capability_not_implemented"}:
                blocked = True
                unavailable.append({
                    "engine": engine,
                    "capability": capability,
                    "state": state,
                    "operation": operation,
                })
            steps.append({
                "id": step_id,
                "operation": operation,
                "engine": engine,
                "layer": catalog["layer"],
                "capability": capability,
                "engine_state": state,
                "declared_in_source": declared,
                "runtime_available": state == "available",
                "purpose": template["purpose"],
                "depends_on": [previous_step] if previous_step else [],
                "when": template.get("when", "always"),
                "modifies_pdf_bytes": template["id"] in {
                    "compose", "reorder", "fill", "replace", "native_replace",
                    "overlay_fallback", "write_layer", "redact", "optimize"
                },
            })
            previous_step = step_id
            if engine not in selected:
                selected.append(engine)

    if "edit_paragraph" in requested:
        blocked = True
        warnings.append(
            "Native paragraph reflow is not implemented. Existing isolated-span replacement is not paragraph editing."
        )
    if "edit_document" in requested:
        partial = True
        warnings.append(
            "The workflow prefers native source-text replacement, but only supported isolated spans are currently writable; general paragraph reflow is not available."
        )
        warnings.append(
            "OCR is a recovery path for missing text, not proof of exact transcription. Conflicting or low-quality candidates must remain reviewable."
        )
        if profile.get("handwriting_candidate"):
            warnings.append(
                "Handwriting mode is experimental: use configured handwriting-capable workers as additional candidates and require user correction before accepting text."
            )
        if profile.get("decorative_text_candidate"):
            warnings.append(
                "Decorative lettering uses visual-style hints and OCR candidates; the original font cannot be inferred reliably from pixels alone."
            )
    if "edit_isolated_text" in requested:
        partial = True
        warnings.append(
            "The current Arabic replacement path uses raster artwork plus an invisible Unicode layer; it is not native editable Arabic text."
        )
    if "ocr_searchable_pdf" in requested:
        partial = True
        warnings.append(
            "Tesseract executable/language data and optional OCR workers must be runtime-probed; worker source files do not prove deployment availability."
        )
        if profile.get("has_sufficient_native_text") is True:
            warnings.append("The supplied profile says native text is sufficient; OCR should be skipped for those pages.")
    if "redact" in requested:
        warnings.append("Redaction output must be reopened and checked for residual target text; visual covering alone is not sufficient.")

    status = "blocked" if blocked else "needs_runtime_probe" if partial else "plannable"
    return {
        "planner_version": "0.1.0",
        "mode": "read_only",
        "status": status,
        "operations": requested,
        "selected_engines": selected,
        "steps": steps,
        "unavailable_capabilities": unavailable,
        "warnings": warnings,
        "context": profile,
        "fallback_policy": {
            "preferred": "native_source_edit",
            "ocr_when": "native_text_missing_or_incomplete",
            "overlay_when": "native_source_edit_unsupported_or_rejected",
            "requires_roundtrip_validation": True,
            "requires_user_review_for_low_quality_or_disagreement": True,
        } if "edit_document" in requested else None,
        "specialist_candidates": {
            name: {
                "engine_state": _engine_state(name, runtime),
                "runtime_available": _engine_state(name, runtime) == "available",
                "role": role,
            }
            for name, role in {
                "paddleocr": "independent_arabic_ocr_candidate",
                "easyocr": "optional_ocr_candidate",
                "surya": "high_latency_ocr_candidate",
                "muharaf": "handwriting_line_segmentation_candidate",
                "paddleocr_vl": "document_layout_and_table_analysis",
            }.items()
        } if "edit_document" in requested else {},
        "source_modified": False,
        "pdf_written": False,
    }


__all__ = ["ENGINE_CATALOG", "OPERATION_PLANS", "build_operation_plan"]
