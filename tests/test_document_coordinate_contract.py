"""Cross-engine canonical coordinate contract regression tests.

The canonical model uses unrotated CropBox-local points with a top-left origin.
Display rotation is metadata and must not change imported object coordinates.
"""
import unittest

import pymupdf

from pymupdf_adapter import inspect_pdf_to_snapshot


def make_rotated_cropped_pdf(rotation: int) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=400)
    page.insert_text((130, 150), "Coordinate contract", fontsize=12)
    page.draw_rect(pymupdf.Rect(120, 120, 180, 180), color=(1, 0, 0), width=2)
    page.insert_link({
        "kind": pymupdf.LINK_URI,
        "from": pymupdf.Rect(120, 260, 180, 280),
        "uri": "https://example.com/coordinate-contract",
    })
    page.set_cropbox(pymupdf.Rect(100, 100, 250, 350))
    page.set_rotation(rotation)
    result = doc.tobytes()
    doc.close()
    return result


class CanonicalCoordinateContractTests(unittest.TestCase):
    def test_cropbox_local_geometry_is_invariant_under_all_page_rotations(self):
        expected = {
            "page_size": (150.0, 250.0),
            "path": (20.0, 20.0, 80.0, 80.0),
            "link": (20.0, 160.0, 80.0, 180.0),
        }
        baseline_text = None

        for rotation in (0, 90, 180, 270):
            with self.subTest(rotation=rotation):
                snapshot = inspect_pdf_to_snapshot(make_rotated_cropped_pdf(rotation))
                page = snapshot.pages[0]
                self.assertEqual(page.rotation, rotation)
                self.assertEqual((page.width, page.height), expected["page_size"])
                self.assertEqual(
                    (page.crop_box.x0, page.crop_box.y0, page.crop_box.x1, page.crop_box.y1),
                    (0.0, 0.0, 150.0, 250.0),
                )

                text = next(item for item in snapshot.objects if item.kind == "text")
                path = next(item for item in snapshot.objects if item.kind == "path")
                link = next(item for item in snapshot.objects if item.kind == "link")
                self.assertEqual(
                    (path.bounds.x0, path.bounds.y0, path.bounds.x1, path.bounds.y1),
                    expected["path"],
                )
                self.assertEqual(
                    (link.bounds.x0, link.bounds.y0, link.bounds.x1, link.bounds.y1),
                    expected["link"],
                )
                self.assertGreaterEqual(text.bounds.x0, 0.0)
                self.assertGreaterEqual(text.bounds.y0, 0.0)
                self.assertLessEqual(text.bounds.x1, page.width)
                self.assertLessEqual(text.bounds.y1, page.height)

                text_geometry = (
                    round(text.bounds.x0, 3), round(text.bounds.y0, 3),
                    round(text.bounds.x1, 3), round(text.bounds.y1, 3),
                )
                if baseline_text is None:
                    baseline_text = text_geometry
                else:
                    self.assertEqual(text_geometry, baseline_text)


if __name__ == "__main__":
    unittest.main()
