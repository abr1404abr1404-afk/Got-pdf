import unittest
from PIL import Image, ImageDraw

from line_segmentation import detect_handwritten_lines


class MuharafLineDetectionTests(unittest.TestCase):
    def test_detects_separated_synthetic_line_bands(self):
        image = Image.new("RGB", (900, 320), "white")
        draw = ImageDraw.Draw(image)
        for y in (50, 135, 220):
            draw.line((90, y, 790, y), fill="black", width=5)
            draw.ellipse((180, y - 8, 192, y + 8), fill="black")
            draw.ellipse((430, y - 7, 444, y + 7), fill="black")
        boxes = detect_handwritten_lines(image)
        self.assertEqual(len(boxes), 3)
        self.assertTrue(all(x1 > x0 and y1 > y0 for x0, y0, x1, y1 in boxes))
        self.assertEqual(sorted(boxes, key=lambda b: b[1]), boxes)

    def test_blank_page_returns_no_lines(self):
        self.assertEqual(detect_handwritten_lines(Image.new("RGB", (500, 300), "white")), [])

    def test_detector_clips_boxes_to_page(self):
        image = Image.new("RGB", (400, 200), "white")
        draw = ImageDraw.Draw(image)
        draw.line((0, 90, 399, 90), fill="black", width=9)
        boxes = detect_handwritten_lines(image)
        self.assertTrue(boxes)
        for x0, y0, x1, y1 in boxes:
            self.assertGreaterEqual(x0, 0)
            self.assertGreaterEqual(y0, 0)
            self.assertLessEqual(x1, image.width)
            self.assertLessEqual(y1, image.height)


if __name__ == "__main__":
    unittest.main()
