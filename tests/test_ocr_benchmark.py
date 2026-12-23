import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.ocr_benchmark import (
    _load_manifest,
    edit_distance,
    error_rate,
    normalize_text,
    summarize_results,
)


class OcrBenchmarkMetricTests(unittest.TestCase):
    def test_arabic_marks_and_tatweel_are_ignored(self):
        self.assertEqual(normalize_text("السَّلَامـ"), "السلام")

    def test_unicode_compatibility_normalization(self):
        self.assertEqual(normalize_text("ＡＢＣ"), "abc")

    def test_edit_distance(self):
        self.assertEqual(edit_distance("kitten", "sitting"), 3)

    def test_character_error_rate(self):
        self.assertAlmostEqual(error_rate("كتاب", "كتا"), 0.25)

    def test_word_error_rate(self):
        self.assertAlmostEqual(error_rate("هذا كتاب مفيد", "هذا مفيد", "words"), 1 / 3)

    def test_empty_reference(self):
        self.assertEqual(error_rate("", ""), 0)
        self.assertEqual(error_rate("", "نص"), 1)

    def test_summary_reports_per_category_and_corpus_weighted_metrics(self):
        rows = [
            {"engine": "hybrid", "category": "printed", "cer": 0.0, "wer": 0.0,
             "seconds": 1.0, "error": None, "reference": "a", "prediction": "a"},
            {"engine": "hybrid", "category": "printed", "cer": 0.7, "wer": 1.0,
             "seconds": 1.0, "error": None, "reference": "abcdefghij", "prediction": "abc"},
            {"engine": "tesseract", "category": "printed", "cer": 1.0, "wer": 1.0,
             "seconds": 0.5, "error": "engine error", "reference": "a", "prediction": ""},
        ]
        overall, by_category = summarize_results(rows, ["hybrid", "tesseract"])
        hybrid = overall[0]
        self.assertEqual(hybrid["samples"], 2)
        self.assertAlmostEqual(hybrid["mean_cer"], 0.35)
        self.assertAlmostEqual(hybrid["corpus_cer"], 7 / 11, places=4)
        self.assertAlmostEqual(hybrid["corpus_wer"], 0.5)
        decorative = [row for row in by_category if row["category"] == "printed"]
        self.assertEqual(len(decorative), 2)
        self.assertEqual(overall[1]["failed_samples"], 1)

    def test_manifest_rejects_duplicate_ids_and_empty_references(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sample.png").write_bytes(b"not-decoded-here")
            manifest = {"samples": [
                {"id": "same", "image": "sample.png", "reference": "نص"},
                {"id": "same", "image": "sample.png", "reference": "نص"},
            ]}
            path = root / "manifest.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate sample id"):
                _load_manifest(path)

            manifest["samples"] = [
                {"id": "empty", "image": "sample.png", "reference": "  "}
            ]
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "non-empty verified transcription"):
                _load_manifest(path)

    def test_manifest_rejects_image_paths_outside_dataset_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            outside = root.parent / f"{root.name}-outside.png"
            outside.write_bytes(b"x")
            try:
                manifest = {"samples": [
                    {"id": "escape", "image": f"../{root.name}-outside.png", "reference": "نص"}
                ]}
                path = root / "manifest.json"
                path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "must stay inside"):
                    _load_manifest(path)
            finally:
                outside.unlink(missing_ok=True)

    def test_direct_cli_execution_imports_backend_outside_repo_directory(self):
        repo_root = Path(__file__).resolve().parents[1]
        script = repo_root / "tools" / "ocr_benchmark.py"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sample.png").write_bytes(b"invalid image")
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"samples": [
                {"id": "sample", "image": "sample.png", "reference": "نص"}
            ]}), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(script), "--manifest", str(manifest),
                 "--engines", "tesseract"],
                cwd=root, capture_output=True, text=True, timeout=30,
            )
            self.assertNotIn("Could not import backend OCR dependencies", result.stderr)

    def test_invalid_metric_unit(self):
        with self.assertRaises(ValueError):
            error_rate("a", "b", "lines")


if __name__ == "__main__":
    unittest.main()
