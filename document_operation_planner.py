"""Deterministic, read-only planner for existing document capabilities.

The planner never parses or writes PDF bytes. It reports the adapters and
validation gates required for a requested operation against a canonical
snapshot, and fails closed for imported or unsupported objects.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from document_model import DocumentSnapshot
from document_operations import USER_OBJECT_ORIGIN
from engine_capabilities import get_engine_capability


SUPPORTED_OPERATIONS = {
    "inspect",
    "reconcile",
    "add_overlay",
    "move_overlay",
    "resize_overlay",
    "rotate_overlay",
    "delete_overlay",
}
MAX_SELECTED_OBJECTS = 100


@dataclass(frozen=True, slots=True)
class PlannedStep:
    step_id: str
    adapter: str
    action: str
    reason: str
    status: str = "planned"

    def to_dict(self) -> dict[str, str]:
        return {
            "step_id": self.step_id,
            "adapter": self.adapter,
            "action": self.action,
            "reason": self.reason,
            "status": self.status,
        }


def _ordered_unique(values: Iterable[str]) -> tuple[str, ...]:
    if isinstance(values, str):
        raise ValueError("available_adapters must be an iterable of adapter names, not a string.")
    try:
        normalized = tuple(values)
    except TypeError as exc:
        raise ValueError("available_adapters must be an iterable of adapter names.") from exc
    if any(not isinstance(value, str) or not value for value in normalized):
        raise ValueError("Adapter names must be non-empty strings.")
    unknown = sorted({value for value in normalized if get_engine_capability(value) is None})
    if unknown:
        raise ValueError("Unknown or unregistered adapter names: " + ", ".join(unknown))
    return tuple(sorted(set(normalized)))


def _supports(adapter: str, operation: str) -> bool:
    capability = get_engine_capability(adapter)
    return capability is not None and operation in capability.operations


def plan_document_operation(
    snapshot: DocumentSnapshot,
    operation: str,
    *,
    available_adapters: Iterable[str] = ("pymupdf", "pdfjs", "pdf_lib"),
    selected_object_ids: Iterable[str] = (),
    expected_revision: int | None = None,
    expected_source_sha256: str | None = None,
) -> dict:
    """Return a stable dry-run plan; do not mutate snapshot or invoke an engine."""
    if not isinstance(snapshot, DocumentSnapshot):
        raise TypeError("snapshot must be a DocumentSnapshot.")
    if not isinstance(operation, str) or operation not in SUPPORTED_OPERATIONS:
        raise ValueError(f"Unsupported document operation: {operation}")

    adapters = set(_ordered_unique(available_adapters))
    if isinstance(selected_object_ids, str):
        raise ValueError("selected_object_ids must be an iterable of object IDs, not a string.")
    try:
        selected_ids = tuple(selected_object_ids)
    except TypeError as exc:
        raise ValueError("selected_object_ids must be an iterable of object IDs.") from exc
    if len(selected_ids) > MAX_SELECTED_OBJECTS:
        raise ValueError("A plan may select at most 100 objects.")
    if any(not isinstance(value, str) or not value for value in selected_ids):
        raise ValueError("Selected object IDs must be non-empty strings.")
    if len(set(selected_ids)) != len(selected_ids):
        raise ValueError("Selected object IDs must be unique.")

    objects_by_id = {item.object_id: item for item in snapshot.objects}
    selected = []
    missing_ids = []
    for object_id in selected_ids:
        item = objects_by_id.get(object_id)
        if item is None:
            missing_ids.append(object_id)
        else:
            selected.append(item)

    steps: list[PlannedStep] = []
    risks: list[str] = []
    blockers: list[str] = []
    if expected_revision is not None:
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or expected_revision < 0:
            raise ValueError("expected_revision must be a non-negative integer.")
        if expected_revision != snapshot.revision:
            blockers.append("The snapshot revision is stale; refresh the document before planning.")
    if expected_source_sha256 is not None:
        if not isinstance(expected_source_sha256, str) or len(expected_source_sha256) != 64 or any(c not in "0123456789abcdef" for c in expected_source_sha256):
            raise ValueError("expected_source_sha256 must be a lowercase SHA-256 hex digest.")
        if expected_source_sha256 != snapshot.source_sha256:
            blockers.append("The source fingerprint does not match this snapshot.")
    validation: list[str] = []

    if missing_ids:
        blockers.append("One or more selected object IDs are not present in this snapshot.")
    if operation in {"move_overlay", "resize_overlay", "rotate_overlay", "delete_overlay"} and not selected_ids:
        blockers.append("This operation requires at least one selected object.")

    if operation == "inspect":
        if "pymupdf" in adapters and _supports("pymupdf", "inspect_pdf_objects"):
            steps.append(PlannedStep("inspect-pdf", "pymupdf", "extract-canonical-objects",
                                     "PyMuPDF is the existing server-side canonical inspection adapter."))
        else:
            blockers.append("The PyMuPDF inspection adapter is unavailable or does not declare object inspection.")
        if "pdfjs" in adapters and _supports("pdfjs", "inspect_browser_snapshot"):
            steps.append(PlannedStep("inspect-browser", "pdfjs", "extract-text-runs",
                                     "PDF.js can provide complementary browser text geometry."))
        validation.extend(("Verify source SHA-256 and page geometry.",
                           "Keep all imported objects read-only."))
    elif operation == "reconcile":
        required = {"pymupdf", "pdfjs"}
        if snapshot.source_sha256 is None:
            blockers.append("Reconciliation requires a verified source SHA-256 fingerprint.")
        if (required.issubset(adapters) and
                _supports("pymupdf", "inspect_pdf_objects") and
                _supports("pdfjs", "inspect_browser_snapshot")):
            steps.extend((
                PlannedStep("inspect-primary", "pymupdf", "inspect-source",
                            "Build the server-owned primary snapshot."),
                PlannedStep("inspect-secondary", "pdfjs", "inspect-text-runs",
                            "Collect complementary browser text provenance."),
                PlannedStep("reconcile", "alfalqi", "match-conservatively",
                            "Merge provenance only for unambiguous exact-source matches."),
            ))
        else:
            blockers.append("Reconciliation requires both PyMuPDF and PDF.js adapters.")
        validation.extend(("Require identical source SHA-256 and page identities.",
                           "Reject ambiguous matches and preserve unmatched source objects."))
    else:
        if operation == "add_overlay":
            blockers.append("A concrete user-created object payload is required before an add operation can be planned.")
        else:
            for item in selected:
                if (not item.editable or item.source_refs or
                        item.metadata.get("origin") != USER_OBJECT_ORIGIN):
                    blockers.append(
                        f"Object {item.object_id} is imported or lacks verified user-created provenance."
                    )
            if selected and not blockers:
                risks.append("Overlay operations affect only Alfalqi-created objects; imported PDF content remains read-only.")

        steps.append(PlannedStep("domain-transaction", "alfalqi", operation,
                                 "Apply the operation through the revision-checked transactional domain model."))
        if "pdf_lib" in adapters and _supports("pdf_lib", "serialize_pdf"):
            steps.append(PlannedStep("write-new-buffer", "pdf_lib", "materialize-user-overlays",
                                     "The writer must create a new PDF buffer and preserve the source bytes."))
        else:
            blockers.append("The pdf-lib output adapter is unavailable or does not declare PDF serialization.")
        validation.extend(("Reopen the output with an independent PDF parser.",
                           "Verify page count, geometry, text and untouched-object preservation.",
                           "Offer output only after validation succeeds."))

    ready = not blockers
    return {
        "schema_version": "1.0",
        "document_id": snapshot.document_id,
        "revision": snapshot.revision,
        "source_sha256": snapshot.source_sha256,
        "operation": operation,
        "ready": ready,
        "selected_object_ids": list(selected_ids),
        "steps": [step.to_dict() for step in steps],
        "risks": sorted(set(risks)),
        "blockers": sorted(set(blockers)),
        "validation": list(validation),
        "mutates_snapshot": False,
        "writes_pdf_bytes": False,
    }
