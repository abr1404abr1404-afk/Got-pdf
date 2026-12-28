"""Extract editable table structure from vector/text PDF pages.

This is a detection/extraction layer only: it never modifies the source PDF.
The first supported path is bordered tables detected by PyMuPDF's line strategy.
Unbordered and scanned tables require separate detection paths and are not
silently guessed here.
"""
from __future__ import annotations

from typing import Any
import math


MAX_TABLES_PER_PAGE = 100
MAX_CELLS_PER_TABLE = 10_000
MAX_CELL_TEXT_CHARS = 10_000


def _rect_values(value: Any) -> list[float] | None:
    if value is None:
        return None
    try:
        values = [float(value[index]) for index in range(4)]
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    x0, y0, x1, y1 = values
    if not all(math.isfinite(item) for item in values) or x1 <= x0 or y1 <= y0:
        return None
    return values


def extract_page_tables(page: Any, *, strategy: str = "lines") -> list[dict[str, Any]]:
    """Return table grids with page-point geometry and cell text.

    The lines strategy detects borders represented by vector lines. The text
    strategy delegates whitespace/alignment inference to PyMuPDF and should be
    treated as a lower-confidence candidate path by callers.
    """
    if strategy not in {"lines", "text"}:
        raise ValueError("strategy must be 'lines' or 'text'.")
    finder = getattr(page, "find_tables", None)
    if not callable(finder):
        raise RuntimeError("This PyMuPDF version does not support table detection.")

    found = finder(strategy=strategy)
    tables = getattr(found, "tables", None)
    if not isinstance(tables, (list, tuple)):
        return []

    result: list[dict[str, Any]] = []
    for table_index, table in enumerate(tables[:MAX_TABLES_PER_PAGE]):
        try:
            row_count = int(table.row_count)
            column_count = int(table.col_count)
        except (AttributeError, TypeError, ValueError, OverflowError):
            continue
        if row_count < 2 or column_count < 2:
            continue
        cell_count = row_count * column_count
        if cell_count > MAX_CELLS_PER_TABLE:
            continue
        bounds = _rect_values(getattr(table, "bbox", None))
        if bounds is None:
            continue
        flat_cells = getattr(table, "cells", None)
        if not isinstance(flat_cells, (list, tuple)) or len(flat_cells) != cell_count:
            continue
        try:
            extracted = table.extract()
        except Exception:
            continue
        if not isinstance(extracted, (list, tuple)) or len(extracted) != row_count:
            continue

        rows: list[list[dict[str, Any]]] = []
        valid = True
        for row_index in range(row_count):
            source_row = extracted[row_index]
            if not isinstance(source_row, (list, tuple)) or len(source_row) != column_count:
                valid = False
                break
            row: list[dict[str, Any]] = []
            for column_index, raw_text in enumerate(source_row):
                flat_index = row_index * column_count + column_index
                cell_bounds = _rect_values(flat_cells[flat_index])
                row.append({
                    "text": str(raw_text or "")[:MAX_CELL_TEXT_CHARS],
                    "bbox": cell_bounds,
                })
            rows.append(row)
        if not valid:
            continue
        result.append({
            "table_index": table_index,
            "bbox": bounds,
            "row_count": row_count,
            "column_count": column_count,
            "strategy": strategy,
            "rows": rows,
            "editable": False,
            "review_required": True,
        })
    return result
