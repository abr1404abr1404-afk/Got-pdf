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


def inspect_pdf(path: Path) -> dict:
    if not path.is_file():
        return {"exists": False, "matched": False, "error": "file missing"}
    try:
        with pymupdf.open(path) as document:
            page_count = len(document)
            extracted = "\\n".join(page.get_text("text") or "" for page in document)
        matched = compact(expected) in compact(extracted)
        return {
            "exists": True,
            "matched": matched,
            "pages": page_count,
            "extracted_characters": len(extracted),
            "sample": extracted[:500],
        }
    except Exception as exc:
        return {"exists": True, "matched": False, "error": str(exc)}


normal_path = Path(report.get("outputPdf") or ARTIFACTS / "editcore-arabic-roundtrip.pdf")
full_path = Path(report.get("fullSavePath") or "")
if not full_path.is_absolute() and str(full_path):
    full_path = ROOT / full_path
normal = inspect_pdf(normal_path)
full = inspect_pdf(full_path) if str(full_path) else {"exists": False, "matched": False, "error": "not produced"}

result = {
    "normal_spliced_save": normal,
    "forced_full_save": full,
    "normal_splice_diagnostics": report.get("spliceDiagnostics"),
}
print(json.dumps(result, ensure_ascii=False, indent=2))

if not normal.get("matched"):
    raise SystemExit(
        "Arabic paragraph missing from normal exported PDF; "
        f"forced full-save matched={full.get('matched')}"
    )
