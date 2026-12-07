#!/usr/bin/env python3
"""Create a searchable Arabic/RTL regression PDF for the EditCore round-trip test."""
from __future__ import annotations

import sys
import unicodedata
from pathlib import Path

import fitz

OUTPUT = Path(sys.argv[1])
FONT = Path("/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf")
if not FONT.is_file():
    raise SystemExit(f"Arabic test font not found: {FONT}")

PARAGRAPHS = [
    "مرحبا بالعالم",
    "السَّلَامُ عَلَيْكُمْ",
    "رقم الطلب 12345 - Order A-17",
    "الأرقام العربية ١٢٣٤٥ واللاتينية 67890",
    "علامات الترقيم: (اختبار)، [نص]؛ نهاية.",
]

document = fitz.open()
page = document.new_page(width=612, height=792)
css = (
    '@font-face { font-family: AlfalqiNotoNaskh; '
    f'src: url("{FONT.as_posix()}"); }}'
)
for index, paragraph in enumerate(PARAGRAPHS):
    top = 55 + index * 125
    html = (
        '<div dir="rtl" style="font-family: AlfalqiNotoNaskh; '
        'font-size: 22pt; text-align: right;">'
        + paragraph
        + "</div>"
    )
    spare, scale = page.insert_htmlbox(
        fitz.Rect(45, top, 565, top + 85),
        html,
        css=css,
    )
    if scale <= 0:
        raise SystemExit(f"Could not place Arabic fixture paragraph {index + 1}.")

document.set_metadata({"title": "Alfalqi Arabic and RTL EditCore regression fixture"})
document.save(OUTPUT, garbage=4, deflate=True)
document.close()

# Verify the fixture is genuinely searchable before giving it to the browser.
check = fitz.open(OUTPUT)
extracted = unicodedata.normalize("NFKC", check[0].get_text())
for paragraph in PARAGRAPHS:
    normalized = unicodedata.normalize("NFKC", paragraph)
    if normalized not in extracted:
        raise SystemExit(
            f"Arabic fixture paragraph is not searchable: {paragraph!r}; "
            f"extracted text: {extracted!r}"
        )
check.close()
print(f"Created Arabic/RTL PDF fixture with {len(PARAGRAPHS)} searchable paragraphs: {OUTPUT}")
