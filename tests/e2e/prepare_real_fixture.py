#!/usr/bin/env python3
"""Download and rasterize a real, public Arabic legal PDF page for browser OCR tests."""
from pathlib import Path
import re
import json
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import pymupdf

URL = "https://dlp.dubai.gov.ae/Legislation%20Ar%20Reference/2025/%D9%82%D8%A7%D9%86%D9%88%D9%86%20%D8%B1%D9%82%D9%85%20(7)%20%D9%84%D8%B3%D9%86%D8%A9%202025%20%D8%A8%D8%B4%D8%A3%D9%86%20%D8%AA%D9%86%D8%B8%D9%8A%D9%85%20%D9%85%D8%B2%D8%A7%D9%88%D9%84%D8%A9%20%D8%A3%D9%86%D8%B4%D8%B7%D8%A9%20%D8%A7%D9%84%D9%85%D9%82%D8%A7%D9%88%D9%84%D8%A7%D8%AA.pdf"
OUT = Path("tests/e2e/fixtures")
OUT.mkdir(parents=True, exist_ok=True)

# Build a paired ground-truth corpus across printed, handwritten, and
# decorative Arabic. Keep original first-sample filenames for browser E2E tests.
from PIL import Image, ImageDraw, ImageFont
from io import BytesIO

samples = []

# Use bounded retries and a second official government source if the Dubai
# host is temporarily unreachable. Both sources are authentic, text-bearing
# Arabic legal PDFs; the selected source is recorded in fixture metadata.
SECOND_URL = "https://momah.gov.sa/sites/default/files/2022-02/%D9%86%D8%B8%D8%A7%D9%85%20%D8%A7%D9%84%D8%B7%D8%B1%D9%82%20%D9%88%D8%A7%D9%84%D9%85%D8%A8%D8%A7%D9%86%D9%8A%20%D8%A7%D9%84%D9%86%D8%B3%D8%AE%D8%A9%20%D8%A7%D9%84%D9%86%D9%87%D8%A7%D8%A6%D9%8A%D8%A9.pdf"
session = requests.Session()
retry = Retry(total=2, connect=2, read=1, backoff_factor=0.6,
              status_forcelist=(429, 500, 502, 503, 504),
              allowed_methods=frozenset(["GET"]))
session.mount("https://", HTTPAdapter(max_retries=retry))
headers = {"User-Agent": "GotPDF-browser-OCR-test/1.0"}
selected_url = URL
try:
    response = session.get(URL, timeout=(12, 120), headers=headers)
    response.raise_for_status()
    if not response.content.startswith(b"%PDF-"):
        raise RuntimeError("Dubai government source did not return a PDF")
except (requests.RequestException, RuntimeError) as primary_error:
    print(f"Primary public PDF source unavailable ({primary_error}); trying official fallback.")
    selected_url = SECOND_URL
    response = session.get(
        SECOND_URL, timeout=(15, 150),
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
            "Referer": "https://www.refworld.org/",
            "Accept": "application/pdf,application/octet-stream;q=0.9,*/*;q=0.8",
        },
    )
    response.raise_for_status()
    if not response.content.startswith(b"%PDF-"):
        raise RuntimeError("Official fallback source did not return a valid PDF")
pdf_path = OUT / "real-dubai-law.pdf"
pdf_path.write_bytes(response.content)
doc = pymupdf.open(pdf_path)
# Government PDFs may begin with a cover or image-only page. Pick the first
# page with enough selectable text for conversion-quality reference checks,
# then keep the source PDF itself and its original page order unchanged.
primary_page_index = next(
    (
        index for index in range(doc.page_count)
        if len(re.sub(r"\s+", "", doc[index].get_text("text") or "")) >= 100
    ),
    None,
)
if primary_page_index is None:
    raise RuntimeError("Official Arabic PDF has no page with sufficient selectable reference text")
page_indices = [primary_page_index] + [
    index for index in range(doc.page_count) if index != primary_page_index
][:4]
for sample_index, page_index in enumerate(page_indices):
    page = doc[page_index]
    pix = page.get_pixmap(matrix=pymupdf.Matrix(2.5, 2.5), alpha=False)
    image_name = "real-dubai-law-page" + str(sample_index + 1) + ".png"
    text_name = "real-dubai-law-page" + str(sample_index + 1) + ".txt"
    pix.save(OUT / image_name)
    if sample_index == 0:
        # The OCR fixture stays full-resolution; use a bounded-size copy only
        # for the browser save-flow image-overlay test to avoid embedding a
        # multi-megapixel PNG in the exported PDF.
        with Image.open(OUT / image_name) as source_image:
            source_image.thumbnail((640, 900))
            source_image.save(OUT / "real-dubai-law-page1-save-test.png", format="PNG", optimize=True)
    reference = page.get_text("text")
    (OUT / text_name).write_text(reference, encoding="utf-8")
    samples.append({
        "id": "dubai-law-page" + str(sample_index + 1) + "-real-raster",
        "image": image_name,
        "reference": reference,
        "category": "printed_legal",
        "language": "ara"
    })
    if sample_index == 0:
        metadata = {"source": selected_url, "requested_source": URL, "page": page_index + 1, "pdf_bytes": len(response.content),
                    "image_width": pix.width, "image_height": pix.height,
                    "reference_chars": len(reference), "selected_as_primary_sample": True}
        (OUT / "fixture-metadata.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )

# Five paired handwriting pages from the public Muharaf research dataset.
MUHARAF_ROWS = "https://datasets-server.huggingface.co/rows?dataset=TheRealOKAI%2Fmuharaf-public-pages&config=default&split=train&offset=0&length=12"
rows_response = requests.get(MUHARAF_ROWS, timeout=(20, 120), headers={"User-Agent": "GotPDF-handwriting-ocr-test/1.0"})
rows_response.raise_for_status()
rows = rows_response.json().get("rows") or []
handwriting_count = 0
for row_index, item in enumerate(rows):
    row = item.get("row", {})
    image_info = row.get("image") or {}
    image_url = image_info.get("src") or image_info.get("url")
    reference = str(row.get("text") or "").strip()
    if not image_url or len(reference) < 8:
        continue
    try:
        image_response = requests.get(image_url, timeout=(20, 180), headers={"User-Agent": "GotPDF-handwriting-ocr-test/1.0"})
        image_response.raise_for_status()
        with Image.open(BytesIO(image_response.content)) as handwritten:
            image_name = "real-muharaf-handwriting.png" if handwriting_count == 0 else f"real-muharaf-handwriting-{handwriting_count + 1}.png"
            handwritten.convert("RGB").save(OUT / image_name, format="PNG")
    except Exception:
        continue
    text_name = "real-muharaf-handwriting.txt" if handwriting_count == 0 else f"real-muharaf-handwriting-{handwriting_count + 1}.txt"
    (OUT / text_name).write_text(reference, encoding="utf-8")
    handwriting_count += 1
    samples.append({
        "id": f"muharaf-real-handwritten-arabic-page-{handwriting_count}",
        "image": image_name,
        "reference": reference,
        "category": "handwritten_manuscript",
        "language": "ara",
        "source": "TheRealOKAI/muharaf-public-pages"
    })
    if handwriting_count >= 5:
        break
if handwriting_count < 5:
    raise RuntimeError(f"Muharaf returned only {handwriting_count} usable paired handwriting samples; need 5")

# Five deterministic decorative Arabic title-card samples. Text references are
# authored alongside each image, so CER/WER are measured against exact strings.
font_candidates = [
    Path("/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf"),
    Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
]
font_path = next((candidate for candidate in font_candidates if candidate.is_file()), None)
if font_path is None:
    raise RuntimeError("No supported Arabic font found for decorative OCR fixtures")
decorative_texts = [
    ["الفلقي للوثائق الرقمية", "تنظيم الوثائق وحفظ الحقوق", "دقة القراءة وجودة التحرير"],
    ["منصة تحرير ملفات PDF", "النص العربي يحتاج عناية", "حافظ على ترتيب الكلمات"],
    ["مركز المعرفة الرقمية", "قراءة النصوص وتنسيقها", "مراجعة دقيقة قبل التصدير"],
    ["إدارة المستندات", "تحويل الصور إلى نصوص", "وضوح الخط أساس الدقة"],
    ["أدوات عربية متقدمة", "استخراج النص وتحريره", "نتائج قابلة للمراجعة"],
]
for index, lines in enumerate(decorative_texts, start=1):
    canvas = Image.new("RGB", (1200, 700), (246, 249, 247))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((28, 28, 1172, 672), radius=32, outline=(16, 116, 105), width=8)
    draw.rounded_rectangle((52, 52, 1148, 648), radius=24, outline=(186, 210, 204), width=3)
    font = ImageFont.truetype(str(font_path), 64 if index % 2 else 58)
    small_font = ImageFont.truetype(str(font_path), 46)
    draw.text((600, 170), lines[0], font=font, fill=(8, 112, 102), anchor="mm", direction="rtl", language="ar", stroke_width=1)
    draw.line((190, 255, 1010, 255), fill=(180, 145, 76), width=5)
    draw.text((600, 365), lines[1], font=small_font, fill=(39, 52, 58), anchor="mm", direction="rtl", language="ar")
    draw.text((600, 505), lines[2], font=small_font, fill=(39, 52, 58), anchor="mm", direction="rtl", language="ar")
    image_name = f"decorative-arabic-{index}.png"
    canvas.save(OUT / image_name, format="PNG")
    samples.append({
        "id": f"decorative-arabic-title-card-{index}",
        "image": image_name,
        "reference": "\n".join(lines),
        "category": "decorative_arabic",
        "language": "ara",
        "source": "Generated deterministic paired fixture with known exact text"
    })

manifest = {"language": "ara", "samples": samples}
(OUT / "ocr-ground-truth-manifest.json").write_text(
    json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
)
# Derive a disposable form fixture from the same authentic public PDF.
# The added AcroForm fields let the browser test the complete fill/import/flatten/save path.
form_doc = pymupdf.open(pdf_path)
form_page = form_doc[primary_page_index]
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

# Validate a second independent source when the primary Dubai PDF was used.
# If the official fallback supplied the primary fixture, record that the second
# source is the same document rather than falsely claiming independence.
if selected_url == SECOND_URL:
    second_metadata = {
        "source": SECOND_URL,
        "independent_validation": False,
        "reason": "Official fallback already supplied the primary real-PDF fixture",
    }
else:
    second_response = session.get(
        SECOND_URL, timeout=(15, 150),
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
            "Referer": "https://www.refworld.org/",
            "Accept": "application/pdf,application/octet-stream;q=0.9,*/*;q=0.8",
        },
    )
    second_response.raise_for_status()
    second_pdf_path = OUT / "real-roads-buildings-arabic.pdf"
    second_pdf_path.write_bytes(second_response.content)
    if not second_response.content.startswith(b"%PDF-"):
        raise RuntimeError("Independent Arabic PDF fixture is not a valid PDF")
    second_doc = pymupdf.open(stream=second_response.content, filetype="pdf")
    if second_doc.page_count < 3:
        raise RuntimeError("Independent Arabic PDF fixture must contain at least 3 pages")
    second_page_indices = sorted({
        0, 1, 2, second_doc.page_count // 2, second_doc.page_count - 1,
    })
    second_page_text = [
        second_doc[index].get_text("text") or ""
        for index in second_page_indices
    ]
    if sum(len(value) for value in second_page_text) < 300:
        raise RuntimeError("Independent Arabic PDF fixture has insufficient extractable text")
    second_metadata = {
        "source": SECOND_URL,
        "independent_validation": True,
        "document": "Roads and Buildings regulation (Arabic), Ministry of Municipal Rural Affairs and Housing",
        "page_count": second_doc.page_count,
        "tested_pages": len(second_page_text),
        "tested_source_pages": [index + 1 for index in second_page_indices],
        "reference_chars": sum(len(value) for value in second_page_text),
        "arabic_chars": sum(
            1 for value in second_page_text for char in value
            if "\u0600" <= char <= "\u06ff"
        ),
    }
    second_doc.close()
(OUT / "independent-arabic-pdf-metadata.json").write_text(
    json.dumps(second_metadata, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(json.dumps({
    **metadata,
    "form_fixture": str(form_path),
    "primary_sample_page": primary_page_index + 1,
    "independent_arabic_pdf": second_metadata,
}, ensure_ascii=False))
