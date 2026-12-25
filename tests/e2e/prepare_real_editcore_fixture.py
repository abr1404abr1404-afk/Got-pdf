#!/usr/bin/env python3
"""Fetch and validate public Saudi Arabic PDFs with genuine selectable text layers."""
from pathlib import Path
import hashlib
import json
import requests
import pymupdf

SOURCES = [
    {
        "name": "real-editcore-arabic-source",
        "url": "https://momah.gov.sa/sites/default/files/2022-02/%D8%A3%D8%AF%D8%A7%D8%A9%20%D8%A7%D9%84%D8%A5%D8%B5%D8%AF%D8%A7%D8%B1%20%2B%20%D8%AF%D9%84%D9%8A%D9%84%20%D8%AA%D8%AF%D9%82%D9%8A%D9%82%20%D8%AA%D8%B5%D8%A7%D9%85%D9%8A%D9%85%20%D9%85%D8%B4%D8%A7%D8%B1%D9%8A%D8%B9%20%D8%A7%D9%84%D8%B7%D8%B1%D9%82.pdf",
    },
    {
        "name": "real-editcore-arabic-moe",
        "url": "https://www.moe.gov.sa/media/uploads/2c/2c54ba8ebc30f4a056cd7b515c6cf35fc6df4f05363e82fec4a806ed4eb098a4.pdf",
    },
]

OUT_DIR = Path("tests/e2e/fixtures")
OUT_DIR.mkdir(parents=True, exist_ok=True)

for source in SOURCES:
    response = requests.get(
        source["url"], timeout=(20, 180),
        headers={"User-Agent": "GotPDF-EditCore-real-PDF-test/1.0"},
    )
    response.raise_for_status()
    if not response.content.startswith(b"%PDF-"):
        raise RuntimeError(f'{source["name"]}: source did not return a PDF')

    doc = pymupdf.open(stream=response.content, filetype="pdf")
    if not doc.page_count:
        raise RuntimeError(f'{source["name"]}: PDF has no pages')

    source_page_count = doc.page_count
    candidates = []
    for page_no, page in enumerate(doc):
        text = page.get_text("text") or ""
        arabic = sum("\u0600" <= ch <= "\u06ff" for ch in text)
        if arabic >= 20 and len(text.strip()) >= 40:
            candidates.append({
                "page": page_no, "chars": len(text), "arabic_chars": arabic,
            })
    if not candidates:
        doc.close()
        raise RuntimeError(f'{source["name"]}: no meaningful embedded Arabic text layer')

    selected = max(candidates, key=lambda item: item["arabic_chars"])
    one_page = pymupdf.open()
    one_page.insert_pdf(doc, from_page=selected["page"], to_page=selected["page"])
    doc.close()

    out = OUT_DIR / f'{source["name"]}.pdf'
    tmp = out.with_suffix(".one-page.tmp.pdf")
    one_page.save(tmp, garbage=4, deflate=True)
    one_page.close()
    tmp.replace(out)

    fixture_bytes = out.read_bytes()
    fixture_doc = pymupdf.open(out)
    selected_text = fixture_doc[0].get_text("text") or ""
    fixture_doc.close()
    if sum("\u0600" <= ch <= "\u06ff" for ch in selected_text) < 20:
        raise RuntimeError(f'{source["name"]}: isolated fixture lost its Arabic text layer')

    meta = {
        "name": source["name"],
        "source": source["url"],
        "source_page_count": source_page_count,
        "selected_page_zero_based": selected["page"],
        "fixture_page_count": 1,
        "source_sha256": hashlib.sha256(response.content).hexdigest(),
        "fixture_sha256": hashlib.sha256(fixture_bytes).hexdigest(),
        "selected_page_chars": len(selected_text),
        "selected_page_arabic_chars": sum("\u0600" <= ch <= "\u06ff" for ch in selected_text),
    }
    (OUT_DIR / f'{source["name"]}.json').write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(meta, ensure_ascii=False))
