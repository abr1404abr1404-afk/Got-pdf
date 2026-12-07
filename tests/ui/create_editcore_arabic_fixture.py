#!/usr/bin/env python3
"""Create a small searchable Arabic PDF fixture for the EditCore browser round-trip test."""
from __future__ import annotations

import sys
from pathlib import Path

import fitz

OUTPUT = Path(sys.argv[1])
FONT = Path("/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf")
if not FONT.is_file():
    raise SystemExit(f"Arabic test font not found: {FONT}")

document = fitz.open()
page = document.new_page(width=612, height=792)
html = (
    '<div dir="rtl" style="font-family: AlfalqiNotoNaskh; '
    'font-size: 26pt; text-align: right;">مرحبا بالعالم</div>'
)
css = (
    '@font-face { font-family: AlfalqiNotoNaskh; '
    f'src: url("{FONT.as_posix()}"); }}'
)
spare, scale = page.insert_htmlbox(
    fitz.Rect(60, 100, 550, 180),
    html,
    css=css,
)
if scale <= 0:
    raise SystemExit("Could not place Arabic fixture text.")
document.set_metadata({"title": "Alfalqi Arabic EditCore round-trip fixture"})
document.save(OUTPUT, garbage=4, deflate=True)
document.close()

# Verify the fixture is genuinely searchable before giving it to the browser.
check = fitz.open(OUTPUT)
import unicodedata
text = unicodedata.normalize("NFKC", check[0].get_text())
if "مرحبا بالعالم" not in text:
    raise SystemExit(f"Arabic fixture is not searchable: {text!r}")
check.close()
print(f"Created Arabic PDF fixture: {OUTPUT}")
