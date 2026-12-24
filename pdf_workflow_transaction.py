"""Validated execution boundary for byte-level PDF workflow edits."""
from __future__ import annotations
from hashlib import sha256
from typing import Any, Callable, Iterable
from pdf_integrity import inspect_pdf_structure, validate_pdf_preservation
from pdf_workflow_session import PDFWorkflowSession

class WorkflowValidationError(ValueError):
    """A candidate PDF failed execution-boundary validation."""

    def __init__(self, message: str, *, preservation: dict[str, Any] | None = None):
        super().__init__(message)
        self.preservation = preservation

def execute_pdf_workflow_operation(session: PDFWorkflowSession, *, expected_revision: int, operation: str, writer: Callable[[bytes], dict[str, Any]], allow: Iterable[str] = (), allow_pages: dict[str, Iterable[int]] | None = None) -> dict[str, Any]:
    """Reopen and validate writer output before committing one PDF revision."""
    if not isinstance(session, PDFWorkflowSession):
        raise TypeError("session must be a PDFWorkflowSession")
    if not isinstance(expected_revision, int) or isinstance(expected_revision, bool) or expected_revision < 0:
        raise ValueError("expected_revision must be a non-negative integer")
    if not isinstance(operation, str) or not operation.strip() or len(operation) > 80:
        raise ValueError("operation must contain 1..80 characters")
    if not callable(writer):
        raise TypeError("writer must be callable")
    source = session.read(expected_revision=expected_revision)
    source_hash = sha256(source).hexdigest()
    immutable_source_hash = session.source_sha256
    session_id = session.session_id
    result = writer(source)
    if not isinstance(result, dict):
        raise WorkflowValidationError("writer must return a result mapping")
    output = result.get("pdf_bytes")
    if not isinstance(output, (bytes, bytearray)) or not output:
        raise WorkflowValidationError("writer did not return non-empty PDF bytes")
    output = bytes(output)
    if not output.startswith(b"%PDF-"):
        raise WorkflowValidationError("writer returned bytes without a PDF header")
    if result.get("source_pdf_sha256") not in (None, source_hash):
        raise WorkflowValidationError("writer source fingerprint does not match session snapshot")
    output_hash = sha256(output).hexdigest()
    if result.get("output_pdf_sha256") not in (None, output_hash):
        raise WorkflowValidationError("writer output fingerprint does not match PDF bytes")
    try:
        inspect_pdf_structure(output)
        preservation = validate_pdf_preservation(source, output, allow=allow, allow_pages=allow_pages)
    except ValueError as exc:
        raise WorkflowValidationError(f"candidate PDF could not be validated: {exc}") from exc
    if not preservation.get("valid", False):
        raise WorkflowValidationError("candidate PDF failed structural preservation checks", preservation=preservation)
    report = {"coordinator": "validated_pdf_workflow_v1", "session_id": session_id, "base_revision": expected_revision, "immutable_source_sha256": immutable_source_hash, "base_pdf_sha256": source_hash, "output_pdf_sha256": output_hash, "writer_operation": str(result.get("operation", operation))[:80], "edit_class": str(result.get("edit_class", "unspecified"))[:80], "preservation_valid": True, "preservation_changes": len(preservation.get("structural_changes", [])), "adapter_report": result.get("report", {}) if isinstance(result.get("report", {}), dict) else {}}
    if output == source:
        # Re-check the optimistic revision after the writer ran; a no-op must not
        # hide a concurrent edit or create a redundant undo/redo entry.
        session.read(expected_revision=expected_revision)
        state = session.snapshot()
        committed = False
    else:
        state = session.commit(output, expected_revision=expected_revision, operation=operation, report=report)
        committed = True
    return {"state": state, "session_id": session_id, "base_revision": expected_revision, "immutable_source_sha256": immutable_source_hash, "source_pdf_sha256": source_hash, "output_pdf_sha256": output_hash, "preservation": preservation, "writer_report": report, "committed": committed}

__all__ = ["WorkflowValidationError", "execute_pdf_workflow_operation"]
