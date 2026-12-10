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


def strip_pdf_strings(source: str) -> str:
    """Remove PDF literal/hex strings and comments before scanning indirect refs."""
    out = []
    i = 0
    while i < len(source):
        char = source[i]
        if char == "%":
            newline = source.find("\n", i)
            i = len(source) if newline < 0 else newline + 1
            out.append(" ")
            continue
        if char == "(":
            depth = 1
            i += 1
            while i < len(source) and depth:
                if source[i] == "\\":
                    i += 2
                    continue
                if source[i] == "(":
                    depth += 1
                elif source[i] == ")":
                    depth -= 1
                i += 1
            out.append(" ")
            continue
        if source.startswith("<<", i):
            out.append("<<")
            i += 2
            continue
        if char == "<":
            close = source.find(">", i + 1)
            i = len(source) if close < 0 else close + 1
            out.append(" ")
            continue
        out.append(char)
        i += 1
    return "".join(out)


PDF_REF = re.compile(r"(?<![\d.])(\d+)\s+(\d+)\s+R\b")


def reachable_missing_xrefs(document) -> list[int]:
    """Check objects reachable from the trailer, not free xref-table slots."""
    trailer = document.pdf_trailer()
    pending = [int(match.group(1)) for match in PDF_REF.finditer(strip_pdf_strings(trailer))]
    if not pending:
        raise ValueError("PDF trailer contains no indirect root reference")
    visited = set()
    missing = []
    while pending:
        xref = pending.pop()
        if xref <= 0 or xref in visited:
            continue
        visited.add(xref)
        try:
            obj = document.xref_object(xref, compressed=True)
            if not obj:
                missing.append(xref)
                continue
        except Exception:
            missing.append(xref)
            continue
        for match in PDF_REF.finditer(strip_pdf_strings(obj)):
            child = int(match.group(1))
            if child > 0 and child not in visited:
                pending.append(child)
    return sorted(set(missing))


def inspect_pdf(path: Path, page_index: int, original_text: str, expected_text: str | None = None) -> dict:
    if not path.is_file():
        return {"exists": False, "matched": False, "error": "file missing"}
    try:
        with pymupdf.open(path) as document:
            page_count = document.page_count
            repaired = bool(document.is_repaired)
            extracted_pages = []
            page_errors = []
            for index in range(page_count):
                try:
                    page = document.load_page(index)
                    extracted_pages.append(page.get_text("text") or "")
                except Exception as exc:
                    page_errors.append({"page": index + 1, "error": str(exc)})
                    extracted_pages.append("")
            extracted = "\n".join(extracted_pages)
            xref_length = document.xref_length()
            missing_xrefs = reachable_missing_xrefs(document)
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
            "missing_reachable_xrefs_sample": missing_xrefs[:30],
            "missing_reachable_xref_count": len(missing_xrefs),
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

if (not baseline.get("exists") or baseline.get("missing_reachable_xrefs_sample") or baseline.get("page_errors") or baseline.get("repaired")):
    raise SystemExit("Untouched baseline PDF save failed structure validation: " + json.dumps(baseline, ensure_ascii=False))

if (not raw.get("exists") or raw.get("missing_reachable_xrefs_sample") or raw.get("page_errors") or raw.get("repaired")):
    raise SystemExit("Arabic EditCore no-regeneration save failed PDF structure validation: " + json.dumps(raw, ensure_ascii=False))

for label, result in (("normal", normal), ("full", full), ("incremental", incremental)):
    if (
        not result.get("matched")
        or result.get("original_text_still_present_on_target_page")
        or result.get("missing_reachable_xrefs_sample")
        or result.get("page_errors")
        or result.get("repaired")
    ):
        raise SystemExit(
            f"Arabic EditCore {label} export failed target-page/text/xref validation: "
            + json.dumps(result, ensure_ascii=False)
        )
