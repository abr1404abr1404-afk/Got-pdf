#!/usr/bin/env python3
"""Fetch and validate a public Arabic PDF with a genuine selectable text layer."""
from pathlib import Path
import hashlib
import json
import requests
import pymupdf

URL = "https://momah.gov.sa/sites/default/files/2022-02/%D8%A3%D8%AF%D8%A7%D8%A9%20%D8%A7%D9%84%D8%A5%D8%B5%D8%AF%D8%A7%D8%B1%20%2B%20%D8%AF%D9%84%D9%8A%D9%84%20%D8%AA%D8%AF%D9%82%D9%8A%D9%82%20%D8%AA%D8%B5%D8%A7%D9%85%D9%8A%D9%85%20%D9%85%D8%B4%D8%A7%D8%B1%D9%8A%D8%B9%20%D8%A7%D9%84%D8%B7%D8%B1%D9%82.pdf"
OUT = Path("tests/e2e/fixtures/real-editcore-arabic-source.pdf")
OUT.parent.mkdir(parents=True, exist_ok=True)
response = requests.get(URL, timeout=(20, 180), headers={"User-Agent": "GotPDF-EditCore-real-PDF-test/1.0"})
response.raise_for_status()
if not response.content.startswith(b"%PDF-"):
    raise RuntimeError("Official source did not return a PDF")
OUT.write_bytes(response.content)
doc = pymupdf.open(OUT)
if not doc.page_count:
    raise RuntimeError("Official Arabic PDF has no pages")
candidates = []
for page_no, page in enumerate(doc):
    text = page.get_text("text") or ""
    arabic = sum("\u0600" <= ch <= "\u06ff" for ch in text)
    if arabic >= 20 and len(text.strip()) >= 40:
        candidates.append({"page": page_no, "chars": len(text), "arabic_chars": arabic, "text": text})
if not candidates:
    raise RuntimeError("No page with a meaningful embedded Arabic text layer was found")
selected = max(candidates, key=lambda item: item["arabic_chars"])
source_page_count = doc.page_count
source_sha256 = hashlib.sha256(response.content).hexdigest()
# EditCore displays the first page on initial open. Isolate the selected
# authentic page so diagnostics and editable overlays refer to the same page.
one_page = pymupdf.open()
one_page.insert_pdf(doc, from_page=selected["page"], to_page=selected["page"])
tmp_path = OUT.with_suffix(".one-page.tmp.pdf")
one_page.save(tmp_path, garbage=4, deflate=True)
one_page.close()
doc.close()
tmp_path.replace(OUT)
fixture_bytes = OUT.read_bytes()
meta = {
    "source": URL,
    "source_page_count": source_page_count,
    "selected_page_zero_based": selected["page"],
    "fixture_page_count": 1,
    "source_sha256": source_sha256,
    "fixture_sha256": hashlib.sha256(fixture_bytes).hexdigest(),
    "selected_page_chars": selected["chars"],
    "selected_page_arabic_chars": selected["arabic_chars"],
    "sha256": hashlib.sha256(response.content).hexdigest(),
}
Path("tests/e2e/fixtures/real-editcore-arabic-source.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(meta, ensure_ascii=False))
