"""Read-only comparison of a HarfBuzz font face with an embedded PDF font.

The diagnostic uses PyMuPDF to extract the PDF font and fontTools to compare
font identity, glyph outlines, and horizontal advances. A name or glyph count
match alone is never treated as GID compatibility. This module does not edit
PDF bytes and is not a production-writer authorization.
"""
from __future__ import annotations

from collections import defaultdict
from hashlib import sha256
from io import BytesIO
from typing import Any

_MAX_PDF_BYTES = 50 * 1024 * 1024
_MAX_FONT_BYTES = 50 * 1024 * 1024
_MAX_GLYPH_IDS = 4096


def _name_values(font: Any, name_id: int) -> list[str]:
    if "name" not in font:
        return []
    values = set()
    for record in font["name"].names:
        if record.nameID != name_id:
            continue
        try:
            value = record.toUnicode().strip()
        except Exception:
            continue
        if value:
            values.add(value)
    return sorted(values)


def _outline_fingerprint(font: Any, glyph_name: str) -> str:
    """Hash a decomposed TrueType outline, independent of glyph naming/order."""
    from fontTools.pens.recordingPen import DecomposingRecordingPen

    glyph_set = font.getGlyphSet()
    pen = DecomposingRecordingPen(glyph_set)
    glyph_set[glyph_name].draw(pen)
    # TrueType outline coordinates are integer font units. Normalizing numeric
    # values to rounded floats avoids serialization differences in pen output.
    normalized = []
    for operator, operands in pen.value:
        values = []
        for operand in operands:
            if isinstance(operand, tuple):
                values.append(tuple(round(float(value), 5) for value in operand))
            elif isinstance(operand, (int, float)):
                values.append(round(float(operand), 5))
            else:
                values.append(str(operand))
        normalized.append((operator, tuple(values)))
    return sha256(repr(normalized).encode("utf-8")).hexdigest()


def inspect_pdf_font_face_compatibility(
    pdf_bytes: bytes,
    font_xref: int,
    harfbuzz_font_bytes: bytes,
    glyph_ids: list[int] | None = None,
    *,
    max_pages: int = 12,
) -> dict[str, Any]:
    """Compare HarfBuzz's source face with the embedded font referenced by xref.

    For static TrueType `glyf` fonts, requested GIDs are compared by decomposed
    outline and horizontal advance. This can detect glyph-ID reordering in
    subset fonts. Duplicate identical outlines remain ambiguous. CFF, variable,
    collection, malformed, oversized, or otherwise unsupported fonts fail
    closed. `pdf_modified` and `production_ready` are always false.
    """
    if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("pdf_bytes must contain a PDF header.")
    if len(pdf_bytes) > _MAX_PDF_BYTES:
        raise ValueError("PDF exceeds the 50 MiB face-compatibility limit.")
    if not isinstance(font_xref, int) or isinstance(font_xref, bool) or font_xref < 1:
        raise ValueError("font_xref must be a positive integer.")
    if not isinstance(harfbuzz_font_bytes, bytes) or not harfbuzz_font_bytes:
        raise ValueError("harfbuzz_font_bytes must be non-empty bytes.")
    if len(harfbuzz_font_bytes) > _MAX_FONT_BYTES:
        raise ValueError("HarfBuzz font exceeds the 50 MiB face-compatibility limit.")
    if glyph_ids is not None:
        if not isinstance(glyph_ids, list) or not glyph_ids or len(glyph_ids) > _MAX_GLYPH_IDS:
            raise ValueError("glyph_ids must be omitted or contain 1 to 4096 IDs.")
        for index, glyph_id in enumerate(glyph_ids):
            if not isinstance(glyph_id, int) or isinstance(glyph_id, bool) or glyph_id < 0:
                raise ValueError(f"glyph_ids[{index}] must be a non-negative integer.")
    if not isinstance(max_pages, int) or isinstance(max_pages, bool) or not 1 <= max_pages <= 200:
        raise ValueError("max_pages must be an integer from 1 to 200.")

    try:
        import pymupdf
    except ImportError as exc:
        raise RuntimeError("PyMuPDF is required to extract the embedded PDF font.") from exc
    try:
        from fontTools.ttLib import TTFont
    except ImportError as exc:
        raise RuntimeError("fontTools is required for glyph-outline comparison.") from exc

    try:
        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError("Unable to open the supplied PDF.") from exc
    try:
        if document.page_count > max_pages:
            raise ValueError(f"PDF exceeds the {max_pages} page face-compatibility limit.")
        if font_xref >= document.xref_length():
            raise ValueError("font_xref is outside the PDF object table.")
        name, extension, font_type, embedded_bytes = document.extract_font(font_xref)
        if not embedded_bytes:
            return _unsupported("PyMuPDF did not extract an embedded font program.", name=name, extension=extension)
        if len(embedded_bytes) > _MAX_FONT_BYTES:
            return _unsupported("Embedded font exceeds the 50 MiB comparison limit.", name=name, extension=extension)
        embedded_bytes = bytes(embedded_bytes)
    finally:
        document.close()

    try:
        source_font = TTFont(BytesIO(harfbuzz_font_bytes), lazy=False, recalcBBoxes=False, recalcTimestamp=False)
        pdf_font = TTFont(BytesIO(embedded_bytes), lazy=False, recalcBBoxes=False, recalcTimestamp=False)
    except Exception as exc:
        return _unsupported(f"Font parsing failed: {type(exc).__name__}.", name=name, extension=extension)

    try:
        required = ("head", "maxp", "hmtx", "glyf", "hhea")
        if any(tag not in source_font for tag in required) or any(tag not in pdf_font for tag in required):
            return _unsupported("Outline comparison currently supports static TrueType glyf fonts only.", name=name, extension=extension)
        if "fvar" in source_font or "fvar" in pdf_font:
            return _unsupported("Variable fonts are not compared because axis instances may alter outlines.", name=name, extension=extension)

        source_order = source_font.getGlyphOrder()
        pdf_order = pdf_font.getGlyphOrder()
        if len(source_order) > 65535 or len(pdf_order) > 65535:
            return _unsupported("A font glyph inventory exceeds the supported limit.", name=name, extension=extension)
        requested = list(range(len(source_order))) if glyph_ids is None else glyph_ids
        invalid = [glyph_id for glyph_id in requested if glyph_id >= len(source_order)]
        if invalid:
            raise ValueError(f"Requested glyph ID {invalid[0]} is outside the HarfBuzz source font.")

        exact_bytes = sha256(harfbuzz_font_bytes).digest() == sha256(embedded_bytes).digest()
        source_upem = int(source_font["head"].unitsPerEm)
        pdf_upem = int(pdf_font["head"].unitsPerEm)
        source_family = _name_values(source_font, 1)
        pdf_family = _name_values(pdf_font, 1)
        source_subfamily = _name_values(source_font, 2)
        pdf_subfamily = _name_values(pdf_font, 2)
        source_postscript = _name_values(source_font, 6)
        pdf_postscript = _name_values(pdf_font, 6)

        result = {
            "mode": "read_only_pdf_embedded_font_compatibility",
            "font_xref": font_xref,
            "pdf_font_name": name,
            "pdf_font_extension": extension,
            "pdf_font_type": font_type,
            "source_sha256": sha256(harfbuzz_font_bytes).hexdigest(),
            "embedded_sha256": sha256(embedded_bytes).hexdigest(),
            "exact_font_bytes_match": exact_bytes,
            "source_family_names": source_family,
            "embedded_family_names": pdf_family,
            "family_name_overlap": bool(set(source_family) & set(pdf_family)),
            "source_subfamily_names": source_subfamily,
            "embedded_subfamily_names": pdf_subfamily,
            "source_postscript_names": source_postscript,
            "embedded_postscript_names": pdf_postscript,
            "units_per_em_match": source_upem == pdf_upem,
            "source_units_per_em": source_upem,
            "embedded_units_per_em": pdf_upem,
            "source_glyph_count": len(source_order),
            "embedded_glyph_count": len(pdf_order),
            "glyph_ids": [],
            "glyph_id_compatibility_complete": False,
            "pdf_modified": False,
            "production_ready": False,
        }
        if not result["units_per_em_match"]:
            result["limitations"] = ["Units-per-em differs; source glyph metrics cannot be directly compared."]
            return result

        source_hmtx = source_font["hmtx"].metrics
        pdf_hmtx = pdf_font["hmtx"].metrics
        pdf_outline_index: dict[tuple[str, int], list[int]] = defaultdict(list)
        pdf_fingerprints: dict[str, str] = {}
        for pdf_gid, glyph_name in enumerate(pdf_order):
            fingerprint = _outline_fingerprint(pdf_font, glyph_name)
            pdf_fingerprints[glyph_name] = fingerprint
            advance = int(pdf_hmtx[glyph_name][0])
            pdf_outline_index[(fingerprint, advance)].append(pdf_gid)

        per_glyph = []
        for source_gid in requested:
            source_name = source_order[source_gid]
            fingerprint = _outline_fingerprint(source_font, source_name)
            source_advance = int(source_hmtx[source_name][0])
            candidate_gids = pdf_outline_index.get((fingerprint, source_advance), [])
            if exact_bytes and source_gid < len(pdf_order):
                candidate_gids = [source_gid]
                status = "exact_gid_and_font_bytes"
            elif len(candidate_gids) == 1:
                status = "unique_outline_and_advance_match"
            elif len(candidate_gids) > 1:
                status = "ambiguous_duplicate_outlines"
            else:
                status = "no_outline_and_advance_match"
            per_glyph.append({
                "source_glyph_id": source_gid,
                "source_glyph_name": source_name,
                "embedded_glyph_ids": candidate_gids[:32],
                "candidate_count": len(candidate_gids),
                "status": status,
            })
        complete = all(
            item["status"] in ("exact_gid_and_font_bytes", "unique_outline_and_advance_match")
            for item in per_glyph
        )
        result["glyph_ids"] = per_glyph
        result["glyph_id_compatibility_complete"] = complete
        result["limitations"] = [
            "Outline equality does not prove Unicode/ToUnicode correctness, shaping order, positioning, or PDF round-trip.",
            "Only static TrueType glyf outlines and horizontal advances are compared; CFF, variable fonts, color glyphs, and vertical metrics are unsupported.",
            "A glyph-name/family-name match alone is never used to infer GID compatibility.",
        ]
        return result
    finally:
        source_font.close()
        pdf_font.close()


def _unsupported(reason: str, **metadata: Any) -> dict[str, Any]:
    return {
        "mode": "read_only_pdf_embedded_font_compatibility",
        **metadata,
        "glyph_ids": [],
        "glyph_id_compatibility_complete": False,
        "pdf_modified": False,
        "production_ready": False,
        "limitations": [reason],
    }


__all__ = ["inspect_pdf_font_face_compatibility"]
