"""High-level, read-only native text inspection for Alfalqi PDFs.

This module composes the existing PyMuPDF adapter with the Alfalqi paragraph
model. It does not alter the input PDF or claim that imported text is editable.
"""
from __future__ import annotations

from dataclasses import dataclass

from document_model import DocumentSnapshot
from pdf_paragraph_model import TextParagraph, build_text_paragraphs
from pymupdf_adapter import inspect_pdf_to_snapshot


@dataclass(frozen=True, slots=True)
class PDFTextInspection:
    """One immutable inspection result tied to the original PDF snapshot."""

    snapshot: DocumentSnapshot
    paragraphs: tuple[TextParagraph, ...]

    def paragraphs_on_page(self, page_id: str) -> tuple[TextParagraph, ...]:
        """Return paragraphs for a known page, preserving model reading order."""
        self.snapshot.page(page_id)  # Validate the page belongs to this snapshot.
        return tuple(item for item in self.paragraphs if item.page_id == page_id)


def inspect_pdf_text(
    pdf_bytes: bytes,
    *,
    max_pages: int = 500,
    line_tolerance_points: float = 2.5,
    paragraph_gap_em: float = 0.9,
) -> PDFTextInspection:
    """Import native PDF objects and assemble conservative text paragraphs.

    The source bytes are passed unchanged to the existing inspection adapter.
    Paragraph reconstruction is geometric and approximate, so every imported
    paragraph remains read-only until a validated source-content writer exists.
    """
    snapshot = inspect_pdf_to_snapshot(pdf_bytes, max_pages=max_pages)
    paragraphs = build_text_paragraphs(
        snapshot,
        line_tolerance_points=line_tolerance_points,
        paragraph_gap_em=paragraph_gap_em,
    )
    return PDFTextInspection(snapshot=snapshot, paragraphs=paragraphs)


__all__ = ["PDFTextInspection", "inspect_pdf_text"]
