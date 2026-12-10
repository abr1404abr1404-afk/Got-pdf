#!/usr/bin/env python3
"""Verify that the real EditCore Arabic text edit survives PDF export."""
import json
import re
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT / "tests" / "e2e" / "artifacts"
REPORT = ARTIFACTS / "editcore-arabic-roundtrip.json"
PDF = ARTIFACTS / "editcore-arabic-roundtrip.pdf"

if not REPORT.is_file() or not PDF.is_file():
    raise SystemExit("Missing browser editor round-trip artifacts")

report = json.loads(REPORT.read_text(encoding="utf-8"))
expected = str(report.get("committed") or "")
if len(expected.strip()) < 4:
    raise SystemExit("The committed Arabic paragraph is unexpectedly short")

with pymupdf.open(PDF) as document:
    extracted = "\n".join(page.get_text("text") or "" for page in document)

def compact(value: str) -> str:
    # PDF text extractors may omit punctuation or reorder diacritics around
    # Arabic glyphs. Compare the underlying letter/number stream instead of
    # requiring identical whitespace and punctuation serialization.
    value = re.sub(r"[\u200B\u200E\u200F\u2060\uFEFF]", "", value)
    return "".join(
        ch for ch in value
        if __import__("unicodedata").category(ch)[0] in {"L", "N"}
    )

needle = compact(expected)
haystack = compact(extracted)
if needle not in haystack:
    raise SystemExit(
        "Edited Arabic paragraph was not found in the exported PDF text layer. "
        f"Expected {expected!r}; extracted sample {extracted[:1200]!r}"
    )

print(json.dumps({
    "status": "passed",
    "exported_pdf": str(PDF),
    "arabic_edit_survived_pdf_export": True,
    "expected_characters": len(expected),
    "extracted_characters": len(extracted),
}, ensure_ascii=False, indent=2))
