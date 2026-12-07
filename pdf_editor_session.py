"""In-memory editing session for Alfalqi-created PDF overlay objects.

The session combines read-only source inspection with the bounded transaction
journal. It never writes PDF bytes: export remains a separate, validated stage.
"""
from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from document_model import DocumentObject, DocumentSnapshot, Rect
from document_operations import (
    DEFAULT_HISTORY_LIMIT,
    USER_OBJECT_ORIGIN,
    DocumentOperation,
    DocumentOperationHistory,
    OperationTransaction,
)
from pdf_text_inspection import PDFTextInspection, inspect_pdf_text


@dataclass(frozen=True, slots=True)
class PDFEditorSession:
    """Session facade over an immutable source inspection and overlay history."""

    inspection: PDFTextInspection
    history: DocumentOperationHistory

    @classmethod
    def open(
        cls,
        pdf_bytes: bytes,
        *,
        max_pages: int = 500,
        max_history: int = DEFAULT_HISTORY_LIMIT,
    ) -> "PDFEditorSession":
        inspection = inspect_pdf_text(pdf_bytes, max_pages=max_pages)
        return cls(
            inspection=inspection,
            history=DocumentOperationHistory(
                inspection.snapshot,
                max_history=max_history,
            ),
        )

    @property
    def snapshot(self) -> DocumentSnapshot:
        """Current in-memory model, including Alfalqi-created overlay objects."""
        return self.history.snapshot

    @property
    def paragraphs(self):
        """Original imported paragraphs; they are never made editable by this session."""
        return self.inspection.paragraphs

    @property
    def can_undo(self) -> bool:
        return self.history.can_undo

    @property
    def can_redo(self) -> bool:
        return self.history.can_redo

    def create_overlay_object(
        self,
        *,
        page_id: str,
        kind: str,
        bounds: Rect,
        text: str | None = None,
        metadata: dict | None = None,
        z_order: int | None = None,
    ) -> DocumentObject:
        """Create a new Alfalqi-owned object, not an imported PDF object."""
        self.snapshot.page(page_id)
        details = dict(metadata or {})
        if "origin" in details and details["origin"] != USER_OBJECT_ORIGIN:
            raise ValueError("Overlay metadata cannot override its Alfalqi origin.")
        details["origin"] = USER_OBJECT_ORIGIN
        return DocumentObject(
            object_id=str(uuid4()),
            page_id=page_id,
            kind=kind,
            bounds=bounds,
            source_refs=(),
            text=text,
            z_order=(
                max((item.z_order for item in self.snapshot.objects_on_page(page_id)), default=-1) + 1
                if z_order is None else z_order
            ),
            editable=True,
            metadata=details,
        )

    def apply(self, transaction: OperationTransaction) -> DocumentSnapshot:
        """Atomically apply a revision-checked operation transaction."""
        return self.history.apply(transaction)

    def add(self, item: DocumentObject, *, label: str = "Add object") -> DocumentSnapshot:
        return self.apply(OperationTransaction(
            document_id=self.snapshot.document_id,
            expected_revision=self.snapshot.revision,
            operations=(DocumentOperation.add_object(item),),
            label=label,
        ))

    def move(self, object_id: str, bounds: Rect) -> DocumentSnapshot:
        return self.apply(OperationTransaction(
            document_id=self.snapshot.document_id,
            expected_revision=self.snapshot.revision,
            operations=(DocumentOperation.move_object(object_id, bounds),),
            label="Move object",
        ))

    def resize(self, object_id: str, bounds: Rect) -> DocumentSnapshot:
        return self.apply(OperationTransaction(
            document_id=self.snapshot.document_id,
            expected_revision=self.snapshot.revision,
            operations=(DocumentOperation.resize_object(object_id, bounds),),
            label="Resize object",
        ))

    def rotate(self, object_id: str, degrees: float) -> DocumentSnapshot:
        return self.apply(OperationTransaction(
            document_id=self.snapshot.document_id,
            expected_revision=self.snapshot.revision,
            operations=(DocumentOperation.rotate_object(object_id, degrees),),
            label="Rotate object",
        ))

    def delete(self, object_id: str) -> DocumentSnapshot:
        return self.apply(OperationTransaction(
            document_id=self.snapshot.document_id,
            expected_revision=self.snapshot.revision,
            operations=(DocumentOperation.delete_object(object_id),),
            label="Delete object",
        ))

    def undo(self) -> DocumentSnapshot:
        return self.history.undo(expected_revision=self.snapshot.revision)

    def redo(self) -> DocumentSnapshot:
        return self.history.redo(expected_revision=self.snapshot.revision)


__all__ = ["PDFEditorSession"]
