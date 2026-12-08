#!/usr/bin/env python3
"""Compare Arabic OCR preprocessing variants against a consented ground-truth manifest.

Run in the same Python environment as main.py:
  python tools/ocr_preprocessing_benchmark.py --manifest benchmarks/my-set/manifest.json
"""
from __future__ import annotations

import argparse
import json
import time
import tempfile
from pathlib import Path
import sys

# Make the repository root importable when this file is launched by path from CI.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import cv2
import numpy as np

try:
    from tools.ocr_benchmark import error_rate, _extract_text
except ModuleNotFoundError:
    from ocr_benchmark import error_rate, _extract_text


def build_variants(image: np.ndarray, ocr) -> dict[str, np.ndarray]:
    """Build same-coordinate variants; these are experiments, not production defaults."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    adaptive = cv2.adaptiveThreshold(
        clahe, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 11
    )
    otsu = cv2.threshold(clahe, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    blur = cv2.GaussianBlur(clahe, (0, 0), 1.0)
    sharpen = cv2.addWeighted(clahe, 1.4, blur, -0.4, 0)
    to_bgr = lambda value: cv2.cvtColor(value, cv2.COLOR_GRAY2BGR)
    return {
        "source": image.copy(),
        "production": ocr._preprocess(image),
        "clahe": to_bgr(clahe),
        "adaptive": to_bgr(adaptive),
        "otsu": to_bgr(otsu),
        "sharpen": to_bgr(sharpen),
    }


def _line_confidence(lines: list[dict]) -> float | None:
    """Return mean engine confidence on a common 0..100 scale when available."""
    values = []
    for line in lines or []:
        try:
            value = float(line.get("confidence"))
        except (AttributeError, TypeError, ValueError):
            continue
        if not np.isfinite(value):
            continue
        # Paddle-style adapters may expose probabilities; Tesseract exposes 0..100.
        if 0.0 <= value <= 1.0:
            value *= 100.0
        values.append(max(0.0, min(100.0, value)))
    return round(sum(values) / len(values), 2) if values else None


def _percentile(values: list[float], percentile: float) -> float | None:
    """Linear-interpolated percentile without requiring an optional statistics package."""
    if not values:
        return None
    ordered = sorted(float(value) for value in values)
    position = (len(ordered) - 1) * max(0.0, min(100.0, percentile)) / 100.0
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return round(ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction, 3)


def summarize(rows: list[dict]) -> list[dict]:
    groups: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        groups.setdefault((row["engine"], row["preprocessing"]), []).append(row)
    result = []
    for (engine, preprocessing), items in sorted(groups.items()):
        failures = sum(bool(item["error"]) for item in items)
        empty_predictions = sum(not bool(item.get("prediction", "").strip()) for item in items)
        times = [float(item["seconds"]) for item in items]
        confidence = [
            float(item["confidence"]) for item in items
            if item.get("confidence") is not None
        ]
        result.append({
            "engine": engine,
            "preprocessing": preprocessing,
            "samples": len(items),
            "failures": failures,
            "failure_rate": round(failures / len(items), 4),
            "empty_predictions": empty_predictions,
            "empty_rate": round(empty_predictions / len(items), 4),
            "nonempty_predictions": len(items) - empty_predictions,
            "mean_cer": round(sum(item["cer"] for item in items) / len(items), 4),
            "mean_wer": round(sum(item["wer"] for item in items) / len(items), 4),
            "mean_confidence": round(sum(confidence) / len(confidence), 2) if confidence else None,
            "confidence_samples": len(confidence),
            "mean_seconds": round(sum(times) / len(times), 3),
            "median_seconds": _percentile(times, 50),
            "p95_seconds": _percentile(times, 95),
        })
    return result


def extract_nuqta_text(result) -> str:
    """Read Nuqta's full-page text without assuming a concrete result type."""
    value = result.get("text", "") if isinstance(result, dict) else getattr(result, "text", "")
    return str(value or "").strip()


def extract_nuqta_lines(result) -> list[dict]:
    """Normalize Nuqta's optional single-column line geometry."""
    pages = result.get("pages", []) if isinstance(result, dict) else getattr(result, "pages", [])
    rows = []
    for page in pages or []:
        lines = page.get("lines", []) if isinstance(page, dict) else getattr(page, "lines", [])
        for line in lines or []:
            if isinstance(line, dict):
                text, bbox = str(line.get("text", "") or "").strip(), line.get("bbox")
            else:
                text = str(getattr(line, "text", "") or "").strip()
                bbox = getattr(line, "bbox", None)
            if not text or bbox is None or len(bbox) != 4:
                continue
            try:
                box = [int(round(float(value))) for value in bbox]
            except (TypeError, ValueError, OverflowError):
                continue
            if box[2] > box[0] and box[3] > box[1]:
                rows.append({
                    "text": text, "confidence_available": False,
                    "bbox": box, "engine": "nuqta-lines",
                })
    return rows


class NuqtaRunner:
    """Optional Arabic-specialist benchmark adapter; never loaded by production API."""
    def __init__(self, model_name: str = "nuqta-0.8b"):
        try:
            from nuqta import OCR
        except ImportError as exc:
            raise RuntimeError(
                "Nuqta is optional. Install it in an isolated benchmark environment: "
                "pip install 'nuqta-ocr[layout]'"
            ) from exc
        self.ocr = OCR(model_name)
        self.model_name = model_name

    def _temporary_image(self, image: np.ndarray):
        ok, encoded = cv2.imencode(".png", image)
        if not ok:
            raise RuntimeError("Could not encode image for Nuqta.")
        directory = tempfile.TemporaryDirectory(prefix="gotpdf-nuqta-benchmark-")
        image_path = Path(directory.name) / "page.png"
        image_path.write_bytes(encoded.tobytes())
        return directory, image_path

    def recognize(self, image: np.ndarray, language: str) -> list[dict]:
        directory, image_path = self._temporary_image(image)
        try:
            result = self.ocr.read(str(image_path), mode="as-written")
        finally:
            directory.cleanup()
        text = extract_nuqta_text(result)
        if not text:
            return []
        height, width = image.shape[:2]
        return [{
            "text": text, "confidence_available": False,
            "bbox": [0, 0, int(width), int(height)],
            "engine": "nuqta", "model": self.model_name,
        }]

    def recognize_lines(self, image: np.ndarray, language: str) -> list[dict]:
        try:
            from nuqta import read_lines
        except ImportError as exc:
            raise RuntimeError(
                "Nuqta line boxes require: pip install 'nuqta-ocr[layout]'"
            ) from exc
        directory, image_path = self._temporary_image(image)
        try:
            result = read_lines(self.ocr, [str(image_path)])[0]
            return extract_nuqta_lines(result)
        finally:
            directory.cleanup()


class SuryaRunner:
    """Load Surya once and reuse its document OCR models across image variants."""
    def __init__(self):
        try:
            from surya.ocr import run_ocr
            from surya.model.detection import segformer
            from surya.model.recognition.model import load_model
            from surya.model.recognition.processor import load_processor
        except ImportError as exc:
            raise RuntimeError(
                "Surya is optional. Install it in an isolated benchmark environment with pip install surya-ocr."
            ) from exc
        self.run_ocr = run_ocr
        self.det_processor, self.det_model = segformer.load_processor(), segformer.load_model()
        self.rec_model, self.rec_processor = load_model(), load_processor()

    def recognize(self, image: np.ndarray, language: str) -> list[dict]:
        from PIL import Image
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        normalized = language.lower()
        if normalized in {"ara", "ar", "arabic"}:
            langs = ["ar"]
        elif "ara" in normalized or "ar" in normalized:
            langs = ["ar", "en"] if "eng" in normalized or "en" in normalized else ["ar"]
        else:
            langs = [language]
        predictions = self.run_ocr(
            [Image.fromarray(rgb)], [langs], self.det_model, self.det_processor,
            self.rec_model, self.rec_processor
        )
        return extract_surya_lines(predictions[0] if predictions else {})


def extract_surya_lines(page) -> list[dict]:
    """Normalize Surya dict/dataclass line outputs into the project's OCR line schema."""
    lines = page.get("text_lines", []) if isinstance(page, dict) else getattr(page, "text_lines", [])
    output = []
    for line in lines or []:
        if isinstance(line, dict):
            getter = line.get
        else:
            getter = lambda key, default=None: getattr(line, key, default)
        text = str(getter("text", "") or "").strip()
        bbox = getter("bbox")
        polygon = getter("polygon")
        if bbox is None and polygon is not None:
            points = np.asarray(polygon, dtype=float).reshape(-1, 2)
            if len(points):
                x0, y0 = points.min(axis=0)
                x1, y1 = points.max(axis=0)
                bbox = [x0, y0, x1, y1]
        if bbox is None or len(bbox) != 4 or not text:
            continue
        output.append({
            "text": text,
            "confidence": float(getter("confidence", 0.0) or 0.0) * 100,
            "bbox": [int(value) for value in bbox],
            "engine": "surya",
        })
    return output



def recommend_category_winners(rows: list[dict], minimum_samples: int = 5) -> list[dict]:
    """Recommend category-specific OCR settings only with enough clean paired samples.

    Recommendations are advisory: the production OCR route is never modified here.
    """
    recommendations = []
    categories = sorted({row["category"] for row in rows})
    for category in categories:
        category_rows = [row for row in rows if row["category"] == category]
        sample_ids = {row["sample_id"] for row in category_rows}
        if len(sample_ids) < minimum_samples:
            recommendations.append({
                "category": category,
                "status": "insufficient_samples",
                "samples": len(sample_ids),
                "minimum_samples": minimum_samples,
                "production_change": False,
            })
            continue
        candidates = []
        for item in summarize(category_rows):
            matching = [row for row in category_rows
                        if row["engine"] == item["engine"]
                        and row["preprocessing"] == item["preprocessing"]]
            if (item["failures"] or item["empty_predictions"]
                    or item["samples"] < minimum_samples):
                continue
            candidates.append(item)
        if not candidates:
            recommendations.append({
                "category": category,
                "status": "no_reliable_candidate",
                "samples": len(sample_ids),
                "production_change": False,
            })
            continue
        winner = min(candidates, key=lambda item: (
            item["mean_cer"], item["mean_wer"], item["mean_seconds"]
        ))
        recommendations.append({
            "category": category,
            "status": "candidate",
            "samples": len(sample_ids),
            "engine": winner["engine"],
            "preprocessing": winner["preprocessing"],
            "mean_cer": winner["mean_cer"],
            "mean_wer": winner["mean_wer"],
            "mean_seconds": winner["mean_seconds"],
            "production_change": False,
            "note": "مرشح للاختبار البصري؛ لا يعتمد تلقائيًا في الإنتاج.",
        })
    return recommendations


def run(manifest_path: Path, engines: list[str], selected: list[str], nuqta_model: str = "nuqta-0.8b") -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    samples = manifest.get("samples")
    if not isinstance(samples, list) or not samples:
        raise ValueError("manifest.samples must contain at least one sample")
    allowed_variants = {"source", "production", "clahe", "adaptive", "otsu", "sharpen"}
    if not selected or any(item not in allowed_variants for item in selected):
        raise ValueError(f"preprocessing variants must be selected from {sorted(allowed_variants)}")
    if not engines or any(item not in {"tesseract", "paddleocr", "surya", "nuqta", "nuqta-lines"} for item in engines):
        raise ValueError("engines must contain tesseract, paddleocr, surya, nuqta, and/or nuqta-lines")

    import main as ocr

    rows = []
    surya_runner = None
    nuqta_runner = None
    for sample in samples:
        sample_id = str(sample.get("id") or sample.get("image") or "sample")
        image_path = (manifest_path.parent / sample["image"]).resolve()
        if not image_path.is_file():
            raise FileNotFoundError(f"{sample_id}: image not found: {image_path}")
        reference = str(sample.get("reference", ""))
        language = str(sample.get("language") or manifest.get("language") or "ara")
        category = str(sample.get("category") or "uncategorized")
        image = ocr._decode_image(image_path.read_bytes())
        variants = build_variants(image, ocr)

        for variant in selected:
            for engine in engines:
                started = time.perf_counter()
                error = None
                try:
                    if engine == "tesseract":
                        psm = 6 if variant in {"adaptive", "otsu"} else 11
                        lines, error = ocr._tesseract(variants[variant], language, psm)
                    elif engine == "paddleocr":
                        lines, error = ocr._paddle(variants[variant], language)
                    elif engine == "surya":
                        if surya_runner is None:
                            surya_runner = SuryaRunner()
                        lines = surya_runner.recognize(variants[variant], language)
                        error = None
                    else:
                        if nuqta_runner is None:
                            nuqta_runner = NuqtaRunner(nuqta_model)
                        if engine == "nuqta-lines":
                            lines = nuqta_runner.recognize_lines(variants[variant], language)
                        else:
                            lines = nuqta_runner.recognize(variants[variant], language)
                        error = None
                    prediction = _extract_text(ocr._reading_order(lines))
                except Exception as exc:
                    prediction = ""
                    error = f"{type(exc).__name__}: {exc}"
                confidence = _line_confidence(lines) if error is None else None
                rows.append({
                    "sample_id": sample_id,
                    "category": category,
                    "engine": engine,
                    "preprocessing": variant,
                    "confidence": confidence,
                    "cer": error_rate(reference, prediction, "characters"),
                    "wer": error_rate(reference, prediction, "words"),
                    "seconds": round(time.perf_counter() - started, 4),
                    "reference": reference,
                    "prediction": prediction,
                    "error": error,
                })

    category_summary = []
    categories = sorted({row["category"] for row in rows})
    for category in categories:
        for item in summarize([row for row in rows if row["category"] == category]):
            category_summary.append({"category": category, **item})
    return {
        "schema_version": 1,
        "manifest": str(manifest_path),
        "warning": "Preprocessing winners are corpus-specific; do not change production defaults from a small sample.",
        "summary": summarize(rows),
        "category_summary": category_summary,
        "category_recommendations": recommend_category_winners(rows),
        "results": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("benchmarks/preprocessing-report.json"))
    parser.add_argument("--engines", default="tesseract,paddleocr")
    parser.add_argument("--nuqta-model", default="nuqta-0.8b", choices=("nuqta-0.8b", "nuqta-4b"))
    parser.add_argument("--preprocessing", default="source,production,clahe,adaptive,otsu,sharpen")
    args = parser.parse_args()
    report = run(
        args.manifest,
        [value.strip() for value in args.engines.split(",") if value.strip()],
        [value.strip() for value in args.preprocessing.split(",") if value.strip()],
        nuqta_model=args.nuqta_model,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"Full report: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
