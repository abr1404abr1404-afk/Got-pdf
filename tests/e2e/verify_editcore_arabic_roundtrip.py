#!/usr/bin/env python3
"""Verify Arabic EditCore text in both the normal and full PDF save paths."""
import json
import re
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT / "tests" / "e2e" / "artifacts"
REPORT = ARTIFACTS / "editcore-arabic-roundtrip.json"

if not REPORT.is_file():
    raise SystemExit("Missing browser editor round-trip report")

report = json.loads(REPORT.read_text(encoding="utf-8"))
expected = str(report.get("committed") or "")
if len(expected.strip()) < 4:
    raise SystemExit("The committed Arabic paragraph is unexpectedly short")


def compact(value: str) -> str:
    value = re.sub(r"[\u200B\u200E\u200F\u2060\uFEFF]", "", value)
    return "".join(value.split())


def inspect_pdf(path: Path, page_index: int, original_text: str, expected_text: str | None = None) -> dict:
    if not path.is_file():
        return {"exists": False, "matched": False, "error": "file missing"}
    try:
        with pymupdf.open(path) as document:
            page_count = document.page_count
            repaired = bool(document.is_repaired)
            extracted_pages = []
            page_errors = []
            # Read each page while the owning document is definitely open.
            # Avoid retaining lazy page iterators/proxies beyond this scope.
            for index in range(page_count):
                try:
                    page = document.load_page(index)
                    extracted_pages.append(page.get_text("text") or "")
                except Exception as exc:
                    page_errors.append({"page": index + 1, "error": str(exc)})
                    extracted_pages.append("")
            extracted = "\n".join(extracted_pages)
            xref_length = document.xref_length()
            missing_xrefs = []
            # Check only a bounded prefix; this is diagnostic, not a full
            # structural validator for arbitrary untrusted PDFs.
            for xref in range(1, min(xref_length, 2048)):
                try:
                    # Free entries are valid PDF xref slots, not dangling
                    # references. Only inspect objects that are in use.
                    if document.xref_is_free(xref):
                        continue
                    if not document.xref_object(xref, compressed=False):
                        missing_xrefs.append(xref)
                except Exception:
                    missing_xrefs.append(xref)
        valid_page = 0 <= page_index < len(extracted_pages)
        target_text = extracted_pages[page_index] if valid_page else ""
        target_compact = compact(target_text)
        text_to_match = expected if expected_text is None else expected_text
        matched = bool(text_to_match) and valid_page and compact(text_to_match) in target_compact
        original_still_present = bool(original_text) and compact(original_text) in target_compact
        return {
            "exists": True,
            "matched": matched,
            "target_page": page_index + 1 if valid_page else None,
            "target_page_characters": len(target_text),
            "original_text_still_present_on_target_page": original_still_present,
            "pages": page_count,
            "repaired": repaired,
            "xref_length": xref_length,
            "missing_xrefs_sample": missing_xrefs[:30],
            "page_errors": page_errors[:20],
            "extracted_characters": len(extracted),
            "expected_characters": len(text_to_match),
            "expected_sample": text_to_match[:180],
            "extracted_sample": extracted[:500],
        }
    except Exception as exc:
        return {"exists": True, "matched": False, "error": str(exc)}


normal_path = Path(report.get("outputPdf") or ARTIFACTS / "editcore-arabic-roundtrip.pdf")
raw_path = Path(report.get("rawSavePath") or "")
baseline_path = Path(report.get("baselineSavePath") or "")
if not raw_path.is_absolute() and str(raw_path):
    raw_path = ROOT / raw_path
full_path = Path(report.get("fullSavePath") or "")
if not full_path.is_absolute() and str(full_path):
    full_path = ROOT / full_path
incremental_path = Path(report.get("incrementalSavePath") or "")
if not incremental_path.is_absolute() and str(incremental_path):
    incremental_path = ROOT / incremental_path
source_path = ROOT / "tests" / "e2e" / "fixtures" / str(report.get("source") or "")
target_page_index = int((report.get("spliceDiagnostics") or {}).get("pageIndex", 0))
original = str(report.get("before") or "")
source = inspect_pdf(source_path, target_page_index, "")
normal = inspect_pdf(normal_path, target_page_index, original)
raw = inspect_pdf(raw_path, target_page_index, original, expected_text="") if str(raw_path) else {"exists": False, "error": "not produced"}
baseline = inspect_pdf(baseline_path, target_page_index, "", expected_text="") if str(baseline_path) else {"exists": False, "error": "not produced"}
full = inspect_pdf(full_path, target_page_index, original) if str(full_path) else {"exists": False, "matched": False, "error": "not produced"}
incremental = inspect_pdf(incremental_path, target_page_index, original) if str(incremental_path) else {"exists": False, "matched": False, "error": "not produced"}

result = {
    "source_pdf": source,
    "normal_spliced_save": normal,
    "untouched_baseline_save": baseline,
    "no_regeneration_save": raw,
    "forced_full_save": full,
    "forced_incremental_save": incremental,
    "normal_splice_diagnostics": report.get("spliceDiagnostics"),
    "save_diagnostics_after_exports": report.get("saveDiagnosticsAfterExports"),
    "expected_text_length": len(expected),
    "original_text_length": len(original),
    "target_page_index": target_page_index,
    "source_fixture": str(source_path.name),
}
print(json.dumps(result, ensure_ascii=False, indent=2))

if (not baseline.get("exists") or baseline.get("missing_xrefs_sample") or baseline.get("page_errors") or baseline.get("repaired")):
    raise SystemExit("Untouched baseline PDF save failed structure validation: " + json.dumps(baseline, ensure_ascii=False))

if (not raw.get("exists") or raw.get("missing_xrefs_sample") or raw.get("page_errors") or raw.get("repaired")):
    raise SystemExit("Arabic EditCore no-regeneration save failed PDF structure validation: " + json.dumps(raw, ensure_ascii=False))

for label, result in (("normal", normal), ("full", full), ("incremental", incremental)):
    if (
        not result.get("matched")
        or result.get("original_text_still_present_on_target_page")
        or result.get("missing_xrefs_sample")
        or result.get("page_errors")
        or result.get("repaired")
    ):
        raise SystemExit(
            f"Arabic EditCore {label} export failed target-page/text/xref validation: "
            + json.dumps(result, ensure_ascii=False)
        )
