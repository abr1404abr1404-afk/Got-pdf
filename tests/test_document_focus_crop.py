import unittest

import cv2
import numpy as np

from main import _document_focus_crop


class DocumentFocusCropTests(unittest.TestCase):
    def test_crops_bright_page_inside_dark_viewer_without_losing_origin(self):
        image = np.full((1280, 592, 3), (18, 22, 28), dtype=np.uint8)
        cv2.rectangle(image, (69, 257), (522, 897), (245, 248, 246), -1)
        cv2.rectangle(image, (90, 280), (500, 850), (20, 120, 110), 5)

        cropped, offset = _document_focus_crop(image)

        self.assertIsNotNone(offset)
        self.assertLess(cropped.shape[0] * cropped.shape[1], image.shape[0] * image.shape[1])
        self.assertLessEqual(offset[0], 69)
        self.assertLessEqual(offset[1], 257)
        self.assertGreater(cropped.shape[1] + offset[0], 522)
        self.assertGreater(cropped.shape[0] + offset[1], 897)

    def test_leaves_full_frame_scan_unchanged(self):
        image = np.full((900, 700, 3), 245, dtype=np.uint8)
        cv2.putText(image, "DOCUMENT", (80, 180), cv2.FONT_HERSHEY_SIMPLEX, 2, (20, 20, 20), 4)

        cropped, offset = _document_focus_crop(image)

        self.assertIsNone(offset)
        self.assertIs(cropped, image)

    def test_ignores_small_bright_controls_outside_document(self):
        image = np.full((800, 600, 3), (18, 22, 28), dtype=np.uint8)
        cv2.rectangle(image, (30, 30), (120, 80), (245, 245, 245), -1)
        cv2.rectangle(image, (220, 220), (260, 250), (245, 245, 245), -1)

        cropped, offset = _document_focus_crop(image)

        self.assertIsNone(offset)
        self.assertIs(cropped, image)


if __name__ == "__main__":
    unittest.main()
