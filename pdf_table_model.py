"""Validated in-memory model and edit operations for extracted PDF tables.

This module edits table structure only. It does not write PDF bytes or claim
that changed geometry has been laid out; every edit marks layout dirty and
requires review before a PDF writer may serialize it.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any


def _valid_rect(rect: tuple[float, float, float, float]) -> bool:
    return (
        len(rect) == 4
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in rect)
        and rect[0] < rect[2]
        and rect[1] < rect[3]
    )


@dataclass(frozen=True, slots=True)
class TableCell:
    text: str
    bbox: tuple[float, float, float, float] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise ValueError("cell text must be a string.")
        if self.bbox is not None and not _valid_rect(self.bbox):
            raise ValueError("cell bbox must be a finite rectangle with positive area.")


@dataclass(frozen=True, slots=True)
class PdfTableGrid:
    page_number: int
    bounds: tuple[float, float, float, float]
    rows: tuple[tuple[TableCell, ...], ...]
    source_strategy: str = "lines"
    layout_dirty: bool = False
    review_required: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.page_number, int) or isinstance(self.page_number, bool) or self.page_number < 0:
            raise ValueError("page_number must be a non-negative integer.")
        if not _valid_rect(self.bounds):
            raise ValueError("table bounds must be a finite rectangle with positive area.")
        if self.source_strategy not in {"lines", "text"}:
            raise ValueError("source_strategy must be 'lines' or 'text'.")
        if not self.rows or not self.rows[0]:
            raise ValueError("a table must contain at least one row and column.")
        width = len(self.rows[0])
        if any(len(row) != width for row in self.rows):
            raise ValueError("all table rows must have the same column count.")
        if any(not isinstance(cell, TableCell) for row in self.rows for cell in row):
            raise ValueError("table rows must contain TableCell instances.")

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def column_count(self) -> int:
        return len(self.rows[0])

    @classmethod
    def from_detection(cls, payload: dict[str, Any], *, page_number: int = 0) -> "PdfTableGrid":
        raw_rows = payload.get("rows")
        if not isinstance(raw_rows, list) or not raw_rows:
            raise ValueError("detected table must contain rows.")
        rows = []
        for raw_row in raw_rows:
            if not isinstance(raw_row, list):
                raise ValueError("detected table rows must be lists.")
            cells = []
            for raw_cell in raw_row:
                if not isinstance(raw_cell, dict):
                    raise ValueError("detected cells must be objects.")
                bbox = raw_cell.get("bbox")
                cells.append(TableCell(
                    text=raw_cell.get("text", ""),
                    bbox=tuple(bbox) if bbox is not None else None,
                ))
            rows.append(tuple(cells))
        return cls(
            page_number=page_number,
            bounds=tuple(payload["bbox"]),
            rows=tuple(rows),
            source_strategy=str(payload.get("strategy", "lines")),
        )

    def _edited(self, rows: tuple[tuple[TableCell, ...], ...]) -> "PdfTableGrid":
        return PdfTableGrid(
            page_number=self.page_number,
            bounds=self.bounds,
            rows=rows,
            source_strategy=self.source_strategy,
            layout_dirty=True,
            review_required=True,
        )

    def set_cell_text(self, row: int, column: int, text: str) -> "PdfTableGrid":
        if not isinstance(text, str):
            raise ValueError("cell text must be a string.")
        self._check_cell(row, column)
        rows = [list(items) for items in self.rows]
        old = rows[row][column]
        rows[row][column] = TableCell(text=text, bbox=old.bbox)
        return self._edited(tuple(tuple(items) for items in rows))

    def insert_row(self, index: int) -> "PdfTableGrid":
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index <= self.row_count:
            raise IndexError("row insertion index is out of range.")
        rows = list(self.rows)
        rows.insert(index, tuple(TableCell("") for _ in range(self.column_count)))
        return self._edited(tuple(rows))

    def delete_row(self, index: int) -> "PdfTableGrid":
        if self.row_count <= 1:
            raise ValueError("a table must retain at least one row.")
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < self.row_count:
            raise IndexError("row index is out of range.")
        rows = list(self.rows)
        del rows[index]
        return self._edited(tuple(rows))

    def insert_column(self, index: int) -> "PdfTableGrid":
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index <= self.column_count:
            raise IndexError("column insertion index is out of range.")
        rows = []
        for row in self.rows:
            cells = list(row)
            cells.insert(index, TableCell(""))
            rows.append(tuple(cells))
        return self._edited(tuple(rows))

    def delete_column(self, index: int) -> "PdfTableGrid":
        if self.column_count <= 1:
            raise ValueError("a table must retain at least one column.")
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < self.column_count:
            raise IndexError("column index is out of range.")
        rows = []
        for row in self.rows:
            cells = list(row)
            del cells[index]
            rows.append(tuple(cells))
        return self._edited(tuple(rows))

    def _check_cell(self, row: int, column: int) -> None:
        if not isinstance(row, int) or isinstance(row, bool) or not 0 <= row < self.row_count:
            raise IndexError("row index is out of range.")
        if not isinstance(column, int) or isinstance(column, bool) or not 0 <= column < self.column_count:
            raise IndexError("column index is out of range.")
