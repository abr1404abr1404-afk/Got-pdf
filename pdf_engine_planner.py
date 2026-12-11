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
}

# Evaluated adapters are deliberately separate from installed/runtime engines.
# Vendor claims are not treated as proof of Arabic support or local availability.
ENGINE_CANDIDATES: dict[str, dict[str, Any]] = {
    "pdfium_native_text": {
        "category": "open_source_pdf_engine",
        "state": "experimental_adapter_not_registered",
        "prototype": "pdfium_native_text_adapter.py",
        "production_enabled": False,
        "tested_scope": "ASCII_LTR_direct_page_text_objects",
        "native_text_edit": "public_api_documented",
        "arabic_rtl": "unsupported_by_prototype_requires_font_mapping_shaping_and_real_pdf_validation",
        "paragraph_reflow": "not_provided_by_text_setter_api",
        "deployment": "native_or_wasm_build",
        "license": "bsd_style_with_third_party_notices",
        "evidence": "https://pdfium.googlesource.com/pdfium/+/refs/heads/main/public/fpdf_edit.h",
        "notes": "FPDFText_SetText replaces text on an existing text page object; experimental charcode/position APIs also exist. This is a credible free native-edit foundation, not proof of Arabic shaping, paragraph reflow, font-subset compatibility, or safe export.",
    },
    "apryse_webviewer": {
        "category": "commercial_sdk",
        "state": "evaluation_only_not_installed",
        "native_text_edit": "vendor_documented",
        "arabic_rtl": "requires_real_pdf_validation",
        "deployment": "browser_wasm",
        "license": "commercial",
        "evidence": "https://apryse.com/products/webviewer",
        "notes": "Promising content-editing candidate; verify Arabic shaping, font fidelity, export, and license terms before selection.",
    },
    "nutrient_web_sdk": {
        "category": "commercial_sdk",
        "state": "evaluation_only_not_installed",
        "native_text_edit": "vendor_documented",
        "arabic_rtl": "documented_ltr_only",
        "deployment": "web_sdk_with_document_engine_for_content_editing",
        "license": "commercial_content_editor_license",
        "evidence": "https://www.nutrient.io/guides/web/editor/edit-text/",
        "notes": "Not eligible for Arabic editing until the vendor documents and demonstrates RTL support.",
    },
    "mupdf_js": {
        "category": "pdf_engine",
        "state": "evaluation_only_not_installed",
        "native_text_edit": "not_documented_in_public_api_review",
        "arabic_rtl": "not_established",
        "deployment": "browser_wasm_or_node",
        "license": "agpl_v3_or_commercial",
        "evidence": "https://github.com/ArtifexSoftware/mupdf.js",
        "notes": "Useful for rendering, extraction, annotations, redaction, page operations, and saving; do not classify as an in-place text editor.",
    },
}

NATIVE_TEXT_EDIT_CANDIDATES = ("pdfium_native_text", "apryse_webviewer", "nutrient_web_sdk")


# Each step is an Alfalqi-owned operation contract, not a direct engine call.
OPERATION_PLANS: dict[str, list[dict[str, Any]]] = {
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
                "modifies_pdf_bytes": template["id"] in {
                    "compose", "reorder", "fill", "replace", "write_layer", "redact", "optimize"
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

    candidate_adapters = [
        {"engine": engine, **ENGINE_CANDIDATES[engine]}
        for engine in NATIVE_TEXT_EDIT_CANDIDATES
    ] if "edit_paragraph" in requested else []

    status = "blocked" if blocked else "needs_runtime_probe" if partial else "plannable"
    return {
        "planner_version": "0.1.0",
        "mode": "read_only",
        "status": status,
        "operations": requested,
        "selected_engines": selected,
        "planned_engines": selected,
        "runtime_ready_engines": [engine for engine in selected if runtime is not None and runtime.get(engine) is True],
        "execution_ready": bool(selected) and all(runtime is not None and runtime.get(engine) is True for engine in selected),
        "candidate_adapters": candidate_adapters,
        "steps": steps,
        "unavailable_capabilities": unavailable,
        "warnings": warnings,
        "context": profile,
        "source_modified": False,
        "pdf_written": False,
    }


def build_engine_inventory(*, availability: dict[str, bool] | None = None) -> dict[str, Any]:
    """Return a read-only inventory of engines and their routed operations."""
    runtime = dict(availability) if availability is not None else None
    routes: dict[str, list[dict[str, str]]] = {}
    for operation, templates in OPERATION_PLANS.items():
        for template in templates:
            routes.setdefault(template["engine"], []).append({"operation": operation, "step": template["id"], "capability": template["capability"]})
    engines: dict[str, dict[str, Any]] = {}
    for engine, metadata in ENGINE_CATALOG.items():
        state = _engine_state(engine, runtime)
        engines[engine] = {**metadata, "runtime_state": state, "runtime_available": state == "available", "availability_confirmed": runtime is not None and engine in runtime, "routed_operations": routes.get(engine, [])}
    return {"mode": "read_only_capability_inventory", "engines": engines, "candidate_adapters": ENGINE_CANDIDATES, "operations": {operation: [{"engine": step["engine"], "step": step["id"], "capability": step["capability"]} for step in templates] for operation, templates in OPERATION_PLANS.items()}, "existing_engines_preserved": True, "source_modified": False, "pdf_written": False}


__all__ = ["ENGINE_CATALOG", "ENGINE_CANDIDATES", "OPERATION_PLANS", "build_engine_inventory", "build_operation_plan"]
