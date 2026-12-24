"""Regression tests for canonical CropBox-local PDF coordinates."""
import unittest

import pymupdf

from pymupdf_adapter import inspect_pdf_to_snapshot


def make_rotated_cropped_pdf(rotation: int) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=400)
    page.insert_text((130, 150), "Coordinate contract", fontsize=12)
    page.draw_rect(pymupdf.Rect(120, 120, 180, 180), color=(1, 0, 0), width=2)
    page.set_cropbox(pymupdf.Rect(100, 100, 250, 350))
    page.set_rotation(rotation)
    result = doc.tobytes()
    doc.close()
    return result


class CanonicalCoordinateContractTests(unittest.TestCase):
    def test_cropbox_local_geometry_is_invariant_under_all_page_rotations(self):
        expected_path = (20.0, 20.0, 80.0, 80.0)
        baseline_text = None

        for rotation in (0, 90, 180, 270):
            with self.subTest(rotation=rotation):
                snapshot = inspect_pdf_to_snapshot(make_rotated_cropped_pdf(rotation))
                page = snapshot.pages[0]
                self.assertEqual(page.rotation, rotation)
                self.assertEqual((page.width, page.height), (150.0, 250.0))
                self.assertEqual(
                    (page.crop_box.x0, page.crop_box.y0, page.crop_box.x1, page.crop_box.y1),
                    (0.0, 0.0, 150.0, 250.0),
                )

                text = next(item for item in snapshot.objects if item.kind == "text")
                path = next(item for item in snapshot.objects if item.kind == "path")
                self.assertEqual(
                    (path.bounds.x0, path.bounds.y0, path.bounds.x1, path.bounds.y1),
                    expected_path,
                )
                self.assertGreaterEqual(text.bounds.x0, 0.0)
                self.assertGreaterEqual(text.bounds.y0, 0.0)
                self.assertLessEqual(text.bounds.x1, page.width)
                self.assertLessEqual(text.bounds.y1, page.height)

                text_geometry = tuple(round(value, 3) for value in (
                    text.bounds.x0, text.bounds.y0, text.bounds.x1, text.bounds.y1
                ))
                if baseline_text is None:
                    baseline_text = text_geometry
                else:
                    self.assertEqual(text_geometry, baseline_text)


if __name__ == "__main__":
    unittest.main()
