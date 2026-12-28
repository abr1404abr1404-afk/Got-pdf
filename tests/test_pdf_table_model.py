"""Tests for safe in-memory PDF table editing operations."""
import unittest

from pdf_table_model import PdfTableGrid


def sample_table():
    return {
        "bbox": [10, 20, 210, 120],
        "strategy": "lines",
        "rows": [
            [{"text": "الاسم", "bbox": [10, 20, 110, 70]}, {"text": "القيمة", "bbox": [110, 20, 210, 70]}],
            [{"text": "أحمد", "bbox": [10, 70, 110, 120]}, {"text": "١٢٣", "bbox": [110, 70, 210, 120]}],
        ],
    }


class PdfTableModelTests(unittest.TestCase):
    def test_edit_cell_preserves_arabic_and_marks_layout_dirty(self):
        table = PdfTableGrid.from_detection(sample_table(), page_number=2)
        edited = table.set_cell_text(1, 1, "٤٥٦")
        self.assertEqual(table.rows[1][1].text, "١٢٣")
        self.assertEqual(edited.rows[1][1].text, "٤٥٦")
        self.assertEqual(edited.rows[1][1].bbox, table.rows[1][1].bbox)
        self.assertTrue(edited.layout_dirty)
        self.assertTrue(edited.review_required)
        self.assertEqual(edited.page_number, 2)

    def test_insert_and_delete_rows_keep_grid_rectangular(self):
        table = PdfTableGrid.from_detection(sample_table())
        inserted = table.insert_row(1)
        self.assertEqual((inserted.row_count, inserted.column_count), (3, 2))
        self.assertTrue(all(cell.bbox is None for cell in inserted.rows[1]))
        restored = inserted.delete_row(1)
        self.assertEqual((restored.row_count, restored.column_count), (2, 2))

    def test_insert_and_delete_columns_keep_grid_rectangular(self):
        table = PdfTableGrid.from_detection(sample_table())
        inserted = table.insert_column(1)
        self.assertEqual((inserted.row_count, inserted.column_count), (2, 3))
        self.assertTrue(all(row[1].bbox is None for row in inserted.rows))
        restored = inserted.delete_column(1)
        self.assertEqual((restored.row_count, restored.column_count), (2, 2))

    def test_last_row_or_column_cannot_be_deleted(self):
        one_row = PdfTableGrid.from_detection({"bbox": [0, 0, 20, 10], "rows": [[{"text": "x"}]]})
        with self.assertRaises(ValueError):
            one_row.delete_row(0)
        with self.assertRaises(ValueError):
            one_row.delete_column(0)

    def test_invalid_coordinates_and_ragged_grids_are_rejected(self):
        table = PdfTableGrid.from_detection(sample_table())
        with self.assertRaises(IndexError):
            table.set_cell_text(99, 0, "x")
        with self.assertRaises(ValueError):
            PdfTableGrid(page_number=0, bounds=(0, 0, 10, 10), rows=((table.rows[0][0],), (table.rows[0][0], table.rows[0][1])))


if __name__ == "__main__":
    unittest.main()
