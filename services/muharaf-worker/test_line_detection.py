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

    def test_merges_detached_arabic_dots_into_their_line(self):
        image = Image.new("RGB", (900, 320), "white")
        draw = ImageDraw.Draw(image)
        for y in (70, 155, 240):
            draw.arc((100, y - 18, 230, y + 8), 180, 350, fill="black", width=5)
            draw.arc((260, y - 15, 390, y + 10), 190, 340, fill="black", width=5)
            draw.ellipse((150, y - 35, 157, y - 28), fill="black")
            draw.ellipse((320, y - 34, 327, y - 27), fill="black")
        boxes = detect_handwritten_lines(image)
        self.assertEqual(len(boxes), 3)
        self.assertTrue(all(y1 - y0 > 25 for _, y0, _, y1 in boxes))

    def test_splits_widely_separated_columns_on_the_same_baseline(self):
        image = Image.new("RGB", (900, 220), "white")
        draw = ImageDraw.Draw(image)
        draw.line((90, 100, 330, 100), fill="black", width=7)
        draw.line((570, 100, 810, 100), fill="black", width=7)
        boxes = detect_handwritten_lines(image)
        self.assertEqual(len(boxes), 2)
        self.assertLess(boxes[0][2], boxes[1][0])
        self.assertTrue(all(y0 <= 100 <= y1 for _, y0, _, y1 in boxes))

    def test_does_not_split_a_normal_inter_word_gap(self):
        image = Image.new("RGB", (900, 220), "white")
        draw = ImageDraw.Draw(image)
        draw.line((90, 100, 300, 100), fill="black", width=7)
        draw.line((340, 100, 560, 100), fill="black", width=7)
        boxes = detect_handwritten_lines(image)
        self.assertEqual(len(boxes), 1)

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
