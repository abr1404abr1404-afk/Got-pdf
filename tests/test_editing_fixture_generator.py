import json
import tempfile
import unittest
from pathlib import Path

from benchmarks.generate_editing_fixtures import generate


class EditingFixtureGeneratorTests(unittest.TestCase):
    def test_generates_privacy_safe_raster_cases_and_ground_truth(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = generate(tmp)
            root = Path(tmp)
            self.assertEqual(len(manifest["cases"]), 2)
            attendance, poster = manifest["cases"]
            self.assertEqual(attendance["privacy"], "synthetic_names_only")
            self.assertEqual(poster["privacy"], "synthetic_content_only")
            self.assertTrue((root / attendance["image"]).is_file())
            self.assertTrue((root / attendance["pdf"]).is_file())
            self.assertTrue((root / poster["image"]).is_file())
            self.assertTrue((root / "manifest.json").is_file())
            data = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(data["schema_version"], 1)
            self.assertGreaterEqual(len(attendance["targets"]), 2)
            self.assertEqual(poster["qr_note"], "QR blocks are explicit placeholders, not scannable codes.")

    def test_manifest_targets_have_valid_boxes(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = generate(tmp)
            for case in manifest["cases"]:
                width, height = case["page_size_px"]
                for target in case["targets"]:
                    x0, y0, x1, y1 = target["bbox"]
                    self.assertGreaterEqual(x0, 0)
                    self.assertGreaterEqual(y0, 0)
                    self.assertLess(x0, x1)
                    self.assertLess(y0, y1)
                    self.assertLessEqual(x1, width)
                    self.assertLessEqual(y1, height)


if __name__ == "__main__":
    unittest.main()
