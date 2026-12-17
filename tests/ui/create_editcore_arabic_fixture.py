#!/usr/bin/env python3
"""Create a searchable Arabic/RTL regression PDF for the EditCore round-trip test."""
from __future__ import annotations

import sys
import unicodedata
from pathlib import Path

import fitz

OUTPUT = Path(sys.argv[1])
FONT = Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf")
if not FONT.is_file():
    raise SystemExit(f"Arabic test font not found: {FONT}")

PARAGRAPHS = [
    "مرحبا بالعالم",
    "السَّلَامُ عَلَيْكُمْ",
    "Order A-17 — رقم الطلب 12345 المرجع العربي",
    "الأرقام العربية ١٢٣٤٥ واللاتينية 67890",
    "علامات الترقيم: (اختبار)، [نص]؛ نهاية.",
    "Customer Invoice A-17 — رقم الطلب 12345",
]

document = fitz.open()
page = document.new_page(width=612, height=792)
css = (
    '@font-face { font-family: AlfalqiNotoNaskh; '
    f'src: url("{FONT.as_posix()}"); }}'
)
for index, paragraph in enumerate(PARAGRAPHS):
    top = 55 + index * 125
    direction = "auto" if index == len(PARAGRAPHS) - 1 else "rtl"
    alignment = "start" if direction == "auto" else "right"
    html = (
        f'<div dir="{direction}" style="font-family: AlfalqiNotoNaskh; '
        f'font-size: 22pt; text-align: {alignment};">'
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

# Verify searchable base characters, Latin runs, digits, and diacritics.
# PDF text extraction can expose RTL glyphs in visual order, so this fixture
# checks Unicode content without assuming punctuation or digit run order.
check = fitz.open(OUTPUT)
extracted = unicodedata.normalize("NFKC", check[0].get_text())
plain = "".join(
    ch for ch in extracted
    if not unicodedata.combining(ch) and not ch.isspace()
)
required = [
    "مرحبا بالعالم",
    "السلام عليكم",
    "رقم الطلب",
    "OrderA-17",
    "CustomerInvoiceA-17",
    "المرجع العربي",
    "الأرقام العربية",
    "واللاتينية67890",
    "علامات الترقيم",
    "اختبار",
]
for phrase in required:
    normalized = "".join(
        ch for ch in unicodedata.normalize("NFKC", phrase)
        if not unicodedata.combining(ch) and not ch.isspace()
    )
    if normalized not in plain:
        raise SystemExit(
            f"Arabic fixture content is not searchable: {phrase!r}; "
            f"extracted text: {extracted!r}"
        )
for digit in "١٢٣٤٥":
    if digit not in extracted:
        raise SystemExit(f"Arabic-Indic digit {digit!r} missing: {extracted!r}")
mark_count = sum(unicodedata.combining(ch) != 0 for ch in extracted)
expected_mark_count = sum(
    unicodedata.combining(ch) != 0 for ch in PARAGRAPHS[1]
)
if mark_count < expected_mark_count:
    raise SystemExit(
        f"Arabic diacritics missing: expected at least {expected_mark_count}, "
        f"found {mark_count}: {extracted!r}"
    )
check.close()
print(f"Created Arabic/RTL PDF fixture with {len(PARAGRAPHS)} searchable paragraphs: {OUTPUT}")
