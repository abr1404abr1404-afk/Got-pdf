import unittest
from nuqta_worker import _read_lines


class NuqtaWorkerNormalizationTests(unittest.TestCase):
    def test_reads_line_geometry_from_dict_and_dataclass_like_objects(self):
        rows = _read_lines({"pages": [{"lines": [
            {"text": "المجلس", "bbox": [10.2, 20.4, 180.8, 54.1]},
            {"text": "", "bbox": [0, 0, 10, 10]},
            {"text": "invalid", "bbox": [10, 10, 5, 20]},
        ]}]})
        self.assertEqual(rows, [{"text": "المجلس", "bbox": [10, 20, 181, 54]}])

    def test_empty_or_malformed_result_returns_no_rows(self):
        self.assertEqual(_read_lines({}), [])
        self.assertEqual(_read_lines({"pages": [{"lines": [{"text": "no box"}]}]}), [])


if __name__ == "__main__":
    unittest.main()
