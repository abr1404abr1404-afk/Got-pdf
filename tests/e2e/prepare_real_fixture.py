#!/usr/bin/env python3
"""Download and rasterize a real, public Arabic legal PDF page for browser OCR tests."""
from pathlib import Path
import json
import requests
import pymupdf

URL = "https://dlp.dubai.gov.ae/Legislation%20Ar%20Reference/2025/%D9%82%D8%A7%D9%86%D9%88%D9%86%20%D8%B1%D9%82%D9%85%20(7)%20%D9%84%D8%B3%D9%86%D8%A9%202025%20%D8%A8%D8%B4%D8%A3%D9%86%20%D8%AA%D9%86%D8%B8%D9%8A%D9%85%20%D9%85%D8%B2%D8%A7%D9%88%D9%84%D8%A9%20%D8%A3%D9%86%D8%B4%D8%B7%D8%A9%20%D8%A7%D9%84%D9%85%D9%82%D8%A7%D9%88%D9%84%D8%A7%D8%AA.pdf"
OUT = Path("tests/e2e/fixtures")
OUT.mkdir(parents=True, exist_ok=True)

# Authentic handwritten Arabic page from the public Muharaf research dataset.
# Keep its paired transcription as ground truth for character error rate.
MUHARAF_ROWS = "https://datasets-server.huggingface.co/rows?dataset=TheRealOKAI%2Fmuharaf-public-pages&config=default&split=train&offset=0&length=1"
rows_response = requests.get(MUHARAF_ROWS, timeout=(20, 120), headers={"User-Agent": "GotPDF-handwriting-ocr-test/1.0"})
rows_response.raise_for_status()
rows = rows_response.json().get("rows") or []
if not rows:
    raise RuntimeError("Muharaf public dataset returned no handwritten rows")
row = rows[0].get("row", {})
image_info = row.get("image") or {}
image_url = image_info.get("src") or image_info.get("url")
if not image_url:
    raise RuntimeError("Muharaf row did not include a downloadable image URL")
image_response = requests.get(image_url, timeout=(20, 180), headers={"User-Agent": "GotPDF-handwriting-ocr-test/1.0"})
image_response.raise_for_status()
from PIL import Image
from io import BytesIO
handwriting_path = OUT / "real-muharaf-handwriting.png"
with Image.open(BytesIO(image_response.content)) as handwritten:
    handwritten.convert("RGB").save(handwriting_path, format="PNG")
handwriting_reference = str(row.get("text") or "").strip()
if len(handwriting_reference) < 8:
    raise RuntimeError("Muharaf sample has no usable paired transcription")
(OUT / "real-muharaf-handwriting.txt").write_text(handwriting_reference, encoding="utf-8")
response = requests.get(URL, timeout=(20, 180), headers={"User-Agent": "GotPDF-browser-ocr-test/1.0"})
response.raise_for_status()
pdf_path = OUT / "real-dubai-law.pdf"
pdf_path.write_bytes(response.content)
doc = pymupdf.open(pdf_path)
page = doc[0]
pix = page.get_pixmap(matrix=pymupdf.Matrix(2.5, 2.5), alpha=False)
image_path = OUT / "real-dubai-law-page1.png"
pix.save(image_path)
(OUT / "real-dubai-law-page1.txt").write_text(page.get_text("text"), encoding="utf-8")
metadata = {"source": URL, "page": 1, "pdf_bytes": len(response.content),
            "image_width": pix.width, "image_height": pix.height,
            "reference_chars": len(page.get_text("text"))}
(OUT / "fixture-metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
manifest = {
    "language": "ara",
    "samples": [{
        "id": "dubai-law-page1-real-raster",
        "image": "real-dubai-law-page1.png",
        "reference": page.get_text("text"),
        "category": "printed_legal",
        "language": "ara"
    }, {
        "id": "muharaf-real-handwritten-arabic-page",
        "image": "real-muharaf-handwriting.png",
        "reference": handwriting_reference,
        "category": "handwritten_manuscript",
        "language": "ara",
        "source": "TheRealOKAI/muharaf-public-pages"
    }]
}
(OUT / "ocr-ground-truth-manifest.json").write_text(
    json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
)
# Derive a disposable form fixture from the same authentic public PDF.
# The added AcroForm fields let the browser test the complete fill/import/flatten/save path.
form_doc = pymupdf.open(pdf_path)
form_page = form_doc[0]
page_rect = form_page.rect
field_y = max(24, page_rect.height - 64)
text_widget = pymupdf.Widget()
text_widget.field_name = "applicant_name"
text_widget.field_label = "applicant_name"
text_widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
text_widget.rect = pymupdf.Rect(36, field_y, min(page_rect.width - 36, 280), field_y + 22)
text_widget.text_font = "Helv"
text_widget.text_fontsize = 10
form_page.add_widget(text_widget)
check_widget = pymupdf.Widget()
check_widget.field_name = "agree_terms"
check_widget.field_label = "agree_terms"
check_widget.field_type = pymupdf.PDF_WIDGET_TYPE_CHECKBOX
check_widget.rect = pymupdf.Rect(min(page_rect.width - 70, 300), field_y, min(page_rect.width - 50, 320), field_y + 20)
form_page.add_widget(check_widget)
form_path = OUT / "real-dubai-law-form.pdf"
form_doc.save(form_path, garbage=4, deflate=True)
form_doc.close()

doc.close()
print(json.dumps({**metadata, "form_fixture": str(form_path)}, ensure_ascii=False))
