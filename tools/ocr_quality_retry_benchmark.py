#!/usr/bin/env python3
"""Paired real-file benchmark: production Tesseract pipeline with and without quality retry.

The baseline keeps every existing OCR pass but disables only the new Otsu quality retry.
The candidate runs the same pipeline with the real retry policy. CER/WER are measured
against the paired references in the prepared real Arabic manifest.
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path
from unittest.mock import patch
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import main as ocr
from tools.ocr_benchmark import _extract_text, error_rate


def run(manifest_path: Path) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    samples = manifest.get("samples") or []
    if not samples:
        raise ValueError("Ground-truth manifest has no samples")

    results = []
    skipped_without_reference = []
    for sample in samples:
        sample_id = str(sample.get("id") or sample.get("image") or "sample")
        reference = str(sample.get("reference") or "")
        if not reference.strip():
            # Real scanned pages without a selectable text layer remain valid
            # browser OCR fixtures, but cannot be scored as paired CER/WER.
            skipped_without_reference.append(sample_id)
            continue
        image_path = (manifest_path.parent / sample["image"]).resolve()
        if not image_path.is_file():
            raise FileNotFoundError(f"{sample_id}: missing image {image_path}")
        language = str(sample.get("language") or manifest.get("language") or "ara")
        category = str(sample.get("category") or "uncategorized")
        image = ocr._decode_image(image_path.read_bytes())

        row = {"sample_id": sample_id, "category": category}
        for label, disable_retry in (("baseline", True), ("quality_retry", False)):
            started = time.perf_counter()
            try:
                with patch.object(ocr, "OCR_MODE", "tesseract"):
                    if disable_retry:
                        with patch.object(ocr, "should_retry_ocr_quality", return_value=False):
                            payload = ocr._hybrid(image.copy(), language)
                    else:
                        payload = ocr._hybrid(image.copy(), language)
                prediction = _extract_text(ocr._reading_order(payload.get("lines", [])))
                row[label] = {
                    "cer": round(error_rate(reference, prediction, "characters"), 4),
                    "wer": round(error_rate(reference, prediction, "words"), 4),
                    "seconds": round(time.perf_counter() - started, 3),
                    "recognized_chars": len(prediction),
                    "quality_score": (payload.get("quality_assessment") or {}).get("score"),
                    "retry": payload.get("quality_retry"),
                    "prediction": prediction[:5000],
                }
            except Exception as exc:
                row[label] = {
                    "error": f"{type(exc).__name__}: {str(exc)[:500]}",
                    "seconds": round(time.perf_counter() - started, 3),
                }
        if "cer" in row.get("baseline", {}) and "cer" in row.get("quality_retry", {}):
            row["cer_delta_retry_minus_baseline"] = round(
                row["quality_retry"]["cer"] - row["baseline"]["cer"], 4
            )
            row["wer_delta_retry_minus_baseline"] = round(
                row["quality_retry"]["wer"] - row["baseline"]["wer"], 4
            )
        results.append(row)

    def summarize(rows: list[dict]) -> dict:
        paired = [r for r in rows if "cer_delta_retry_minus_baseline" in r]
        baseline = [r["baseline"] for r in rows if "cer" in r.get("baseline", {})]
        retried = [r["quality_retry"] for r in rows if "cer" in r.get("quality_retry", {})]
        deltas = [r["cer_delta_retry_minus_baseline"] for r in paired]
        return {
            "samples": len(rows),
            "paired_samples": len(paired),
            "baseline_failures": len(rows) - len(baseline),
            "retry_pipeline_failures": len(rows) - len(retried),
            "retry_attempted": sum(bool((r.get("quality_retry", {}).get("retry") or {}).get("attempted")) for r in rows),
            "retry_accepted": sum(bool((r.get("quality_retry", {}).get("retry") or {}).get("accepted")) for r in rows),
            "baseline_mean_cer": round(statistics.fmean(x["cer"] for x in baseline), 4) if baseline else None,
            "retry_mean_cer": round(statistics.fmean(x["cer"] for x in retried), 4) if retried else None,
            "baseline_mean_wer": round(statistics.fmean(x["wer"] for x in baseline), 4) if baseline else None,
            "retry_mean_wer": round(statistics.fmean(x["wer"] for x in retried), 4) if retried else None,
            "mean_cer_delta_retry_minus_baseline": round(statistics.fmean(deltas), 4) if deltas else None,
            "samples_cer_improved": sum(value < 0 for value in deltas),
            "samples_cer_unchanged": sum(value == 0 for value in deltas),
            "samples_cer_worsened": sum(value > 0 for value in deltas),
            "baseline_mean_seconds": round(statistics.fmean(x["seconds"] for x in baseline), 3) if baseline else None,
            "retry_mean_seconds": round(statistics.fmean(x["seconds"] for x in retried), 3) if retried else None,
        }

    if not results:
        raise ValueError("Ground-truth manifest has no samples with paired references")
    categories = sorted({row["category"] for row in results})
    report = {
        "schema_version": 1,
        "method": "same production _hybrid pipeline; baseline disables only should_retry_ocr_quality; candidate uses real retry policy",
        "manifest": str(manifest_path),
        "skipped_without_ground_truth": skipped_without_reference,
        "warning": "A heuristic retry score is not an accuracy metric. Use CER/WER against paired references to decide whether retry helps.",
        "overall": summarize(results),
        "by_category": {
            category: summarize([row for row in results if row["category"] == category])
            for category in categories
        },
        "results": results,
    }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("tests/e2e/artifacts/ocr-quality-retry.json"))
    args = parser.parse_args()
    report = run(args.manifest)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"overall": report["overall"], "by_category": report["by_category"]}, ensure_ascii=False, indent=2))
    print(f"Full paired report: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
