"""Declarative, source-verified capability registry for PDF/OCR adapters.

This registry does not load engines, detect deployment readiness, dispatch
work, or make imported PDF objects editable. Runtime and operation gates remain
the responsibility of the caller.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Iterable, Mapping


@dataclass(frozen=True, slots=True)
class EngineCapability:
    engine: str
    runtime: str
    locality: str
    operations: frozenset[str]
    object_kinds: frozenset[str]
    coordinate_space: str
    scripts: tuple[str, ...]
    status: str
    availability: str
    limitations: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.engine or not self.runtime or not self.locality:
            raise ValueError("Engine identity, runtime, and locality are required.")
        if self.status not in {"implemented", "experimental"}:
            raise ValueError("status must be implemented or experimental.")
        if not self.operations:
            raise ValueError("A registered engine must declare at least one operation.")
        if self.locality not in {"browser_local", "server_local", "browser_and_server_local"}:
            raise ValueError("Unsupported locality classification.")


_CAPABILITIES = (
    EngineCapability(
        "pdfjs", "browser", "browser_local",
        frozenset({"render_page", "extract_text_runs", "inspect_page_geometry", "inspect_browser_snapshot"}),
        frozenset({"text"}),
        "PDF.js viewport/text geometry; convert at adapter boundary",
        ("unicode", "arabic", "latin"), "implemented",
        "PDF.js library and worker assets must load successfully.",
        ("Text extraction and geometry do not prove imported text is safely editable.",
         "Browser inspection is read-only and does not serialize PDF changes."),
    ),
    EngineCapability(
        "pdf_lib", "browser", "browser_local",
        frozenset({"add_text_overlay", "add_image_overlay", "serialize_pdf", "merge_pdf_pages", "page_insert_delete_reorder"}),
        frozenset({"text", "image"}),
        "PDF points; page rotation and crop-box transforms require explicit handling",
        ("unicode", "arabic", "latin"), "implemented",
        "pdf-lib module must load; font embedding and shaping are operation-dependent.",
        ("Adding an overlay is not equivalent to editing imported source text.",
         "Complex Arabic shaping, paragraph reflow, and arbitrary source-object editing are not guaranteed."),
    ),
    EngineCapability(
        "pymupdf", "python", "server_local",
        frozenset({"inspect_pdf_objects", "delete_isolated_text", "replace_isolated_latin_text",
                   "replace_isolated_arabic_compatibility_artwork", "edit_isolated_vector",
                   "edit_embedded_image", "compress_pdf", "compare_pdf"}),
        frozenset({"text", "image", "path", "annotation"}),
        "PyMuPDF page coordinates; transform to canonical unrotated CropBox points",
        ("unicode", "arabic", "latin"), "implemented",
        "PyMuPDF must be installed in the Python service runtime.",
        ("Text replacement is restricted to isolated spans and conservative geometry checks.",
         "Arabic compatibility artwork is not native editable Arabic text.",
         "Complex grouped vectors and arbitrary paragraph reflow are unsupported.",
         "Browser-local-only flows must not call this server adapter."),
    ),
    EngineCapability(
        "tesseract", "browser_and_python", "browser_and_server_local",
        frozenset({"ocr_page", "recognize_text_geometry"}), frozenset({"text"}),
        "OCR image pixels; map boxes through the page render transform",
        ("arabic", "english", "mixed_arabic_latin"), "implemented",
        "Selected runtime, worker, language data, and model assets must be ready.",
        ("OCR text and boxes are recognition candidates, not imported native PDF text.",
         "Accuracy varies by scan quality, font, layout, language, and render scale."),
    ),
    EngineCapability(
        "paddleocr", "browser_and_optional_python_worker", "browser_and_server_local",
        frozenset({"ocr_page", "recognize_text_geometry"}), frozenset({"text"}),
        "OCR image pixels; map boxes through the page render transform",
        ("arabic", "english", "mixed_arabic_latin"), "experimental",
        "Requires explicit opt-in, compatible runtime, and verified model/worker readiness.",
        ("Browser adapter and model integration are experimental; mocked UI tests are not real-model accuracy benchmarks.",
         "WebGPU detection alone does not mean OCR is running on the GPU.",
         "OCR output must remain a review candidate, not source text."),
    ),
)

_REGISTRY: Mapping[str, EngineCapability] = MappingProxyType({
    capability.engine: capability for capability in _CAPABILITIES
})
KNOWN_OPERATIONS = frozenset(
    operation for capability in _CAPABILITIES for operation in capability.operations
)


def get_engine_capabilities(*, include_experimental: bool = True) -> tuple[EngineCapability, ...]:
    """Return immutable capability declarations in deterministic order."""
    return tuple(item for item in _CAPABILITIES
                 if include_experimental or item.status != "experimental")


def get_engine_capability(engine: str) -> EngineCapability | None:
    """Return a registered adapter declaration, or None for an unknown adapter."""
    return _REGISTRY.get(engine) if isinstance(engine, str) else None


def engines_for_operation(operation: str, *, locality: str | None = None,
                          include_experimental: bool = False) -> tuple[EngineCapability, ...]:
    """List declared candidates only; this is not a runtime readiness check."""
    if not isinstance(operation, str) or operation not in KNOWN_OPERATIONS:
        return ()
    valid_localities = {"browser_local", "server_local", "browser_and_server_local"}
    if locality is not None and locality not in valid_localities:
        return ()
    return tuple(item for item in get_engine_capabilities(
        include_experimental=include_experimental
    ) if operation in item.operations and (locality is None or item.locality == locality))


def validate_engine_steps(steps: Iterable[Mapping[str, object]], *,
                          allowed_localities: Iterable[str] | None = None,
                          allow_experimental: bool = False) -> dict[str, object]:
    """Validate a proposed adapter plan without executing or mutating anything."""
    if isinstance(steps, (str, bytes)):
        raise ValueError("steps must be an iterable of step mappings.")
    try:
        rows = tuple(steps)
    except TypeError as exc:
        raise ValueError("steps must be an iterable of step mappings.") from exc
    if not rows:
        raise ValueError("At least one engine step is required.")
    if len(rows) > 100:
        raise ValueError("A plan may contain at most 100 engine steps.")

    allowed = None
    if allowed_localities is not None:
        if isinstance(allowed_localities, (str, bytes)):
            raise ValueError("allowed_localities must be an iterable, not a string.")
        allowed = frozenset(allowed_localities)
        if not allowed.issubset({"browser_local", "server_local", "browser_and_server_local"}):
            raise ValueError("allowed_localities contains an unsupported locality.")

    blockers: list[str] = []
    normalized: list[dict[str, str]] = []
    for index, step in enumerate(rows):
        if not isinstance(step, Mapping) or set(step.keys()) != {"engine", "operation"}:
            raise ValueError(f"Step {index} must contain exactly engine and operation.")
        engine, operation = step["engine"], step["operation"]
        if not isinstance(engine, str) or not engine:
            raise ValueError(f"Step {index} engine must be a non-empty string.")
        if not isinstance(operation, str) or not operation:
            raise ValueError(f"Step {index} operation must be a non-empty string.")
        capability = _REGISTRY.get(engine)
        if capability is None:
            blockers.append(f"Step {index}: engine '{engine}' is not registered.")
            continue
        if operation not in capability.operations:
            blockers.append(f"Step {index}: engine '{engine}' does not declare '{operation}'.")
            continue
        if capability.status == "experimental" and not allow_experimental:
            blockers.append(f"Step {index}: engine '{engine}' is experimental.")
            continue
        if allowed is not None and capability.locality not in allowed:
            blockers.append(f"Step {index}: engine '{engine}' locality '{capability.locality}' is not allowed.")
            continue
        normalized.append({"engine": engine, "operation": operation})

    return {
        "ready": not blockers and len(normalized) == len(rows),
        "steps": normalized,
        "blockers": sorted(blockers),
        "executes_work": False,
        "mutates_document": False,
        "checks_runtime_readiness": False,
    }


__all__ = [
    "EngineCapability", "KNOWN_OPERATIONS", "get_engine_capabilities",
    "get_engine_capability", "engines_for_operation", "validate_engine_steps",
]
