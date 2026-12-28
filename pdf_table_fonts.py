"""Allowlisted local fonts for conservative PDF table-cell writing.

Clients select a stable font identifier, never a filesystem path. Only files
shipped by the runtime image or installed at known system locations are used.
"""
from __future__ import annotations

import os
import fitz


_FONT_CANDIDATES = {
    "noto-naskh-arabic": (
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoNaskhArabicUI-Regular.ttf",
    ),
    "noto-sans-arabic": (
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
    ),
    "dejavu-sans": (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ),
}


def resolve_table_font(font_id: str, text: str) -> str:
    """Resolve an allowlisted local font with complete glyph coverage."""
    if not isinstance(font_id, str) or font_id not in _FONT_CANDIDATES:
        raise ValueError("The selected table font is not in the local allowlist.")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Replacement text must not be empty.")
    for path in _FONT_CANDIDATES[font_id]:
        if not os.path.isfile(path):
            continue
        try:
            font = fitz.Font(fontfile=path)
            if all(char.isspace() or font.has_glyph(ord(char)) for char in text):
                return path
        except Exception:
            continue
    raise ValueError("No installed allowlisted font covers every replacement character.")
