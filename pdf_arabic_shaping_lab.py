"""Experimental HarfBuzz diagnostics for Arabic PDF text-edit research.

This module shapes Unicode text with a supplied OpenType font and reports
glyph IDs, clusters, advances, and offsets. It does NOT map glyph IDs to PDF
font charcodes/CIDs, modify PDF content streams, or establish PDF round-trip
support. Keep it outside production editing paths.
"""
from __future__ import annotations

import importlib
from typing import Any


def shape_arabic_text(
    font_bytes: bytes,
    text: str,
    *,
    language: str = "ar",
) -> dict[str, Any]:
    """Return HarfBuzz RTL shaping diagnostics for a Unicode Arabic string."""
    if not isinstance(font_bytes, bytes) or not font_bytes:
        raise ValueError("font_bytes must contain a non-empty OpenType font.")
    if not isinstance(text, str) or not text:
        raise ValueError("text must be a non-empty Unicode string.")
    if "\\x00" in text:
        raise ValueError("text must not contain NUL characters.")
    if not isinstance(language, str) or not language.strip():
        raise ValueError("language must be a non-empty BCP-47-like tag.")

    try:
        hb = importlib.import_module("uharfbuzz")
    except ImportError as exc:
        raise RuntimeError(
            "Arabic shaping diagnostics require the optional uharfbuzz package."
        ) from exc

    blob = hb.Blob(font_bytes)
    face = hb.Face(blob)
    font = hb.Font(face)
    upem = int(face.upem)
    if upem <= 0:
        raise ValueError("The supplied font has an invalid units-per-em value.")
    hb.ot_font_set_funcs(font)
    font.scale = (upem, upem)

    buffer = hb.Buffer()
    buffer.add_str(text)
    buffer.direction = "rtl"
    buffer.script = "Arab"
    buffer.language = language
    hb.shape(font, buffer)

    glyphs = []
    for info, position in zip(buffer.glyph_infos, buffer.glyph_positions):
        glyphs.append({
            "glyph_id": int(info.codepoint),
            "cluster": int(info.cluster),
            "x_advance": int(position.x_advance),
            "y_advance": int(position.y_advance),
            "x_offset": int(position.x_offset),
            "y_offset": int(position.y_offset),
        })

    return {
        "text": text,
        "direction": "rtl",
        "script": "Arab",
        "language": language,
        "font_upem": upem,
        "glyph_count": len(glyphs),
        "glyphs": glyphs,
        "pdf_font_mapping": "not_performed",
        "pdf_write": False,
        "production_ready": False,
    }


__all__ = ["shape_arabic_text"]
