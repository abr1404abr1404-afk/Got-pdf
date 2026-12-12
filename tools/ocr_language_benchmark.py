#!/usr/bin/env python3
"""Paired Arabic-vs-bilingual Tesseract benchmark on real Arabic OCR samples.

This is diagnostic only: it never changes the production OCR language policy.
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import main as ocr
from tools.ocr_benchmark import _extract_text, error_rate


def run(manifest_path: Path) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    samples = manifest.get("samples") or []
    if not samples:
        raise ValueError("Ground-truth manifest has no samples")

    results = []
    unscored_samples = []
    for sample in samples:
        sample_id = str(sample.get("id") or sample.get("image") or "sample")
        image_path = (manifest_path.parent / sample["image"]).resolve()
        if not image_path.is_file():
            raise FileNotFoundError(f"{sample_id}: missing image {image_path}")
        reference = str(sample.get("reference") or "")
        category = str(sample.get("category") or "uncategorized")
        if not reference.strip():
            # Keep raster-only samples visible in the report, but do not invent
            # CER/WER without an independently reviewed transcription.
            unscored_samples.append({
                "sample_id": sample_id,
                "category": category,
                "status": "unscored",
                "reason": "missing_ground_truth_reference",
                "image": str(sample.get("image") or ""),
            })
            continue
        image = ocr._decode_image(image_path.read_bytes())
        row = {"sample_id": sample_id, "category": category, "variants": {}}

        # Disable heuristic retry so both language modes get one equivalent,
        # reproducible pass; compare accuracy only against the paired reference.
        for label, language in (("bilingual", "ara+eng"), ("arabic_only", "ara")):
            started = time.perf_counter()
            try:
                with patch.object(ocr, "OCR_MODE", "tesseract"), patch.object(
                    ocr, "should_retry_ocr_quality", return_value=False
                ):
                    payload = ocr._hybrid(image.copy(), language)
                prediction = _extract_text(ocr._reading_order(payload.get("lines", [])))
                row["variants"][label] = {
                    "cer": round(error_rate(reference, prediction, "characters"), 4),
                    "wer": round(error_rate(reference, prediction, "words"), 4),
                    "recognized_chars": len(prediction),
                    "seconds": round(time.perf_counter() - started, 3),
                    "prediction": prediction[:5000],
                }
            except Exception as exc:
                row["variants"][label] = {
                    "error": f"{type(exc).__name__}: {str(exc)[:500]}",
                    "seconds": round(time.perf_counter() - started, 3),
                }

        bilingual = row["variants"].get("bilingual", {})
        arabic_only = row["variants"].get("arabic_only", {})
        if "cer" in bilingual and "cer" in arabic_only:
            row["cer_delta_arabic_minus_bilingual"] = round(
                arabic_only["cer"] - bilingual["cer"], 4
            )
            row["wer_delta_arabic_minus_bilingual"] = round(
                arabic_only["wer"] - bilingual["wer"], 4
            )
        results.append(row)

    if not results:
        raise ValueError("No samples have independent ground-truth references")
    categories = sorted({row["category"] for row in results})

    def summarize(rows: list[dict]) -> dict:
        paired = [row for row in rows if "cer_delta_arabic_minus_bilingual" in row]
        bilingual = [row["variants"]["bilingual"] for row in rows if "cer" in row["variants"].get("bilingual", {})]
        arabic = [row["variants"]["arabic_only"] for row in rows if "cer" in row["variants"].get("arabic_only", {})]
        deltas = [row["cer_delta_arabic_minus_bilingual"] for row in paired]
        return {
            "samples": len(rows),
            "paired_samples": len(paired),
            "bilingual_mean_cer": round(statistics.fmean(x["cer"] for x in bilingual), 4) if bilingual else None,
            "arabic_only_mean_cer": round(statistics.fmean(x["cer"] for x in arabic), 4) if arabic else None,
            "bilingual_mean_wer": round(statistics.fmean(x["wer"] for x in bilingual), 4) if bilingual else None,
            "arabic_only_mean_wer": round(statistics.fmean(x["wer"] for x in arabic), 4) if arabic else None,
            "mean_cer_delta_arabic_minus_bilingual": round(statistics.fmean(deltas), 4) if deltas else None,
            "arabic_only_cer_improved": sum(value < 0 for value in deltas),
            "arabic_only_cer_unchanged": sum(value == 0 for value in deltas),
            "arabic_only_cer_worsened": sum(value > 0 for value in deltas),
        }

    return {
        "schema_version": 1,
        "method": "paired same-image Tesseract runs; only language pack differs; heuristic retry disabled",
        "warning": "Diagnostic only. Keep bilingual production behavior unless representative paired CER/WER results justify a separately reviewed change.",
        "overall": summarize(results),
        "unscored_samples": unscored_samples,
        "unscored_sample_count": len(unscored_samples),
        "by_category": {
            category: summarize([row for row in results if row["category"] == category])
            for category in categories
        },
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("tests/e2e/artifacts/ocr-language-benchmark.json"))
    args = parser.parse_args()
    report = run(args.manifest)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"overall": report["overall"], "by_category": report["by_category"]}, ensure_ascii=False, indent=2))
    print(f"Full paired report: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
