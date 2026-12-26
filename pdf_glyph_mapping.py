"""Read-only HarfBuzz-glyph to PDF-font-code mapping diagnostics.

This research utility correlates shaped glyph IDs with an existing Type 0
PDF font's Encoding CMap, CIDToGIDMap, and ToUnicode CMap. It does not create
new character codes, modify PDF bytes, validate glyph positioning, or enable
Arabic editing. Ambiguous or unsupported mappings fail closed.
"""
from __future__ import annotations

from typing import Any

from pdf_font_encoding_inspector import (
    _xref_references,
    _cmap_cid_mapping_sample,
    _cmap_unicode_mapping_sample,
)

_MAX_CMAP_BYTES = 4 * 1024 * 1024
_MAX_CMAP_ENTRIES = 100_000
_MAX_GLYPHS = 4096


def map_harfbuzz_glyphs_to_pdf_codes(
    glyphs: list[dict[str, Any]],
    *,
    encoding_cmap: bytes | None = None,
    encoding_identity: bool = False,
    cid_to_gid_map: bytes | None = None,
    cid_to_gid_identity: bool = False,
    to_unicode_cmap: bytes | None = None,
    max_entries: int = _MAX_CMAP_ENTRIES,
) -> dict[str, Any]:
    """Report whether each shaped glyph has one existing PDF character code.

    ``glyphs`` are records from the isolated HarfBuzz diagnostic and must
    contain integer ``glyph_id`` values. CMap data must be the decoded PDF
    streams. CIDToGIDMap bytes are the raw 2-byte big-endian stream. The
    identity form must be selected explicitly; an absent map is never guessed.

    This only identifies candidate existing codes. It does not prove that the
    output sequence, advances, clusters, ToUnicode extraction, or rendering
    will round-trip, and it must never be used as a production writer gate.
    """
    if not isinstance(glyphs, list) or not glyphs or len(glyphs) > _MAX_GLYPHS:
        raise ValueError("glyphs must contain between 1 and 4096 HarfBuzz glyph records.")
    if encoding_identity and encoding_cmap is not None:
        raise ValueError("Provide either an explicit Encoding CMap or Identity-H/V, not both.")
    if not encoding_identity and (not isinstance(encoding_cmap, bytes) or not encoding_cmap):
        raise ValueError("encoding_cmap or explicit encoding_identity is required.")
    if cid_to_gid_identity and cid_to_gid_map is not None:
        raise ValueError("Provide either an identity CID map or a CIDToGIDMap stream, not both.")
    if cid_to_gid_map is not None and not isinstance(cid_to_gid_map, bytes):
        raise ValueError("cid_to_gid_map must be bytes or None.")
    if to_unicode_cmap is not None and not isinstance(to_unicode_cmap, bytes):
        raise ValueError("to_unicode_cmap must be bytes or None.")
    if (not isinstance(max_entries, int) or isinstance(max_entries, bool)
            or not 1 <= max_entries <= _MAX_CMAP_ENTRIES):
        raise ValueError("max_entries must be an integer from 1 to 100000.")

    normalized_glyphs: list[dict[str, int]] = []
    for index, item in enumerate(glyphs):
        if not isinstance(item, dict):
            raise ValueError(f"glyphs[{index}] must be an object.")
        glyph_id = item.get("glyph_id")
        cluster = item.get("cluster", index)
        if (not isinstance(glyph_id, int) or isinstance(glyph_id, bool)
                or not 0 <= glyph_id <= 0xFFFFFFFF):
            raise ValueError(f"glyphs[{index}].glyph_id must be a non-negative integer.")
        if (not isinstance(cluster, int) or isinstance(cluster, bool)
                or not 0 <= cluster <= 0x7FFFFFFF):
            raise ValueError(f"glyphs[{index}].cluster must be a non-negative integer.")
        normalized_glyphs.append({"glyph_id": glyph_id, "cluster": cluster})

    cmap_too_large = bool(encoding_cmap is not None and len(encoding_cmap) > _MAX_CMAP_BYTES)
    if to_unicode_cmap is not None:
        cmap_too_large = cmap_too_large or len(to_unicode_cmap) > _MAX_CMAP_BYTES
    if cid_to_gid_map is not None:
        cmap_too_large = cmap_too_large or len(cid_to_gid_map) > _MAX_CMAP_BYTES
    if cmap_too_large:
        return _blocked_result(normalized_glyphs, "A mapping stream exceeds the 4 MiB diagnostic limit.")
    if ((encoding_cmap and b"usecmap" in encoding_cmap)
            or (to_unicode_cmap and b"usecmap" in to_unicode_cmap)):
        return _blocked_result(normalized_glyphs, "Inherited usecmap mappings are not resolved by this prototype.")

    unicode_entries = _cmap_unicode_mapping_sample(to_unicode_cmap, limit=max_entries + 1) if to_unicode_cmap else []
    if encoding_identity:
        if any(entry["charcode"] > 0xFFFF for entry in unicode_entries):
            return _blocked_result(normalized_glyphs, "Identity-H/V charcodes outside the 2-byte range are unsupported.")
        # Identity-H and Identity-V map each 2-byte character code to the same CID.
        # ToUnicode supplies the bounded set of actually declared character codes.
        encoding_entries = [
            {"charcode": entry["charcode"], "cid": entry["charcode"]}
            for entry in unicode_entries
        ]
    else:
        encoding_entries = _cmap_cid_mapping_sample(encoding_cmap, limit=max_entries + 1)
    if len(encoding_entries) > max_entries or len(unicode_entries) > max_entries:
        return _blocked_result(normalized_glyphs, "A CMap expands beyond the configured mapping-entry limit.")

    charcode_to_cid: dict[int, int] = {}
    encoding_conflicts: set[int] = set()
    for entry in encoding_entries:
        code, cid = entry["charcode"], entry["cid"]
        if code in charcode_to_cid and charcode_to_cid[code] != cid:
            encoding_conflicts.add(code)
        charcode_to_cid[code] = cid

    charcode_to_unicode: dict[int, str] = {}
    unicode_conflicts: set[int] = set()
    for entry in unicode_entries:
        code, text = entry["charcode"], entry["unicode"]
        if code in charcode_to_unicode and charcode_to_unicode[code] != text:
            unicode_conflicts.add(code)
        charcode_to_unicode[code] = text

    cid_to_gid: dict[int, int] | None
    malformed_cid_map = False
    if cid_to_gid_identity:
        cid_to_gid = None
    elif cid_to_gid_map is None:
        cid_to_gid = {}
    else:
        usable_bytes = len(cid_to_gid_map) - (len(cid_to_gid_map) % 2)
        malformed_cid_map = usable_bytes != len(cid_to_gid_map)
        cid_to_gid = {
            offset // 2: int.from_bytes(cid_to_gid_map[offset:offset + 2], "big")
            for offset in range(0, usable_bytes, 2)
        }

    by_glyph_id: dict[int, list[dict[str, Any]]] = {}
    for charcode, cid in charcode_to_cid.items():
        if charcode in encoding_conflicts:
            continue
        if cid_to_gid_identity:
            glyph_id = cid
        else:
            glyph_id = cid_to_gid.get(cid) if cid_to_gid is not None else None
        if glyph_id is None:
            continue
        by_glyph_id.setdefault(glyph_id, []).append({
            "charcode": charcode,
            "cid": cid,
            "unicode": None if charcode in unicode_conflicts else charcode_to_unicode.get(charcode),
        })

    results = []
    for shaped in normalized_glyphs:
        candidates = sorted(by_glyph_id.get(shaped["glyph_id"], []), key=lambda item: item["charcode"])
        if not candidates:
            status = "unmapped"
        elif len(candidates) != 1:
            status = "ambiguous"
        elif candidates[0]["unicode"] is None:
            status = "missing_or_conflicting_tounicode"
        else:
            status = "candidate_code_resolved"
        results.append({
            "glyph_id": shaped["glyph_id"],
            "cluster": shaped["cluster"],
            "status": status,
            "candidates": candidates[:32],
            "candidate_count": len(candidates),
            "candidates_truncated": len(candidates) > 32,
        })

    all_resolved = (
        not malformed_cid_map
        and all(item["status"] == "candidate_code_resolved" for item in results)
    )
    return {
        "mode": "read_only_glyph_code_mapping_spike",
        "glyph_count": len(results),
        "resolved_glyph_count": sum(item["status"] == "candidate_code_resolved" for item in results),
        "unmapped_glyph_count": sum(item["status"] == "unmapped" for item in results),
        "ambiguous_glyph_count": sum(item["status"] == "ambiguous" for item in results),
        "missing_tounicode_glyph_count": sum(item["status"] == "missing_or_conflicting_tounicode" for item in results),
        "candidate_mapping_complete": all_resolved,
        "encoding_entry_count": len(encoding_entries),
        "tounicode_entry_count": len(unicode_entries),
        "cid_to_gid_mapping_kind": "identity" if cid_to_gid_identity else ("stream" if cid_to_gid_map is not None else "unavailable"),
        "cid_to_gid_map_malformed": malformed_cid_map,
        "glyphs": results,
        "pdf_modified": False,
        "pdf_written": False,
        "logical_text_roundtrip_verified": False,
        "production_ready": False,
        "limitations": [
            "A candidate code match does not validate HarfBuzz cluster order, bidi extraction order, or glyph positioning.",
            "This prototype does not create new PDF character codes or rewrite text-showing operators.",
            "Unmapped, ambiguous, missing-ToUnicode, inherited-usecmap, and oversized cases must remain unsupported.",
        ],
    }


def _blocked_result(glyphs: list[dict[str, int]], reason: str) -> dict[str, Any]:
    return {
        "mode": "read_only_glyph_code_mapping_spike",
        "glyph_count": len(glyphs),
        "resolved_glyph_count": 0,
        "unmapped_glyph_count": 0,
        "ambiguous_glyph_count": 0,
        "missing_tounicode_glyph_count": 0,
        "candidate_mapping_complete": False,
        "encoding_entry_count": 0,
        "tounicode_entry_count": 0,
        "cid_to_gid_mapping_kind": "not_evaluated",
        "cid_to_gid_map_malformed": False,
        "glyphs": [{
            "glyph_id": item["glyph_id"],
            "cluster": item["cluster"],
            "status": "unsupported_input",
            "candidates": [],
            "candidate_count": 0,
            "candidates_truncated": False,
        } for item in glyphs],
        "pdf_modified": False,
        "pdf_written": False,
        "logical_text_roundtrip_verified": False,
        "production_ready": False,
        "limitations": [reason],
    }


def inspect_pdf_font_mapping_for_glyphs(
    pdf_bytes: bytes,
    font_xref: int,
    glyphs: list[dict[str, Any]],
    *,
    max_pages: int = 12,
) -> dict[str, Any]:
    """Read a Type 0 PDF font's actual maps and correlate supplied glyph IDs.

    This is a diagnostics-only convenience wrapper. It accepts one font xref
    from the same PDF revision that produced the HarfBuzz font bytes. It does
    not modify that PDF or establish output text/visual round-trip correctness.
    """
    if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("Input must be non-empty PDF bytes with a PDF header.")
    if len(pdf_bytes) > 50 * 1024 * 1024:
        raise ValueError("PDF exceeds the 50 MiB glyph-mapping inspection limit.")
    if (not isinstance(font_xref, int) or isinstance(font_xref, bool)
            or font_xref < 1):
        raise ValueError("font_xref must be a positive PDF object number.")
    if (not isinstance(max_pages, int) or isinstance(max_pages, bool)
            or max_pages < 1 or max_pages > 200):
        raise ValueError("max_pages must be an integer from 1 to 200.")
    if not isinstance(glyphs, list) or not glyphs or len(glyphs) > _MAX_GLYPHS:
        raise ValueError("glyphs must contain between 1 and 4096 HarfBuzz glyph records.")
    checked_glyphs: list[dict[str, int]] = []
    for index, item in enumerate(glyphs):
        if not isinstance(item, dict):
            raise ValueError(f"glyphs[{index}] must be an object.")
        glyph_id, cluster = item.get("glyph_id"), item.get("cluster", index)
        if (not isinstance(glyph_id, int) or isinstance(glyph_id, bool)
                or not 0 <= glyph_id <= 0xFFFFFFFF):
            raise ValueError(f"glyphs[{index}].glyph_id must be a non-negative integer.")
        if (not isinstance(cluster, int) or isinstance(cluster, bool)
                or not 0 <= cluster <= 0x7FFFFFFF):
            raise ValueError(f"glyphs[{index}].cluster must be a non-negative integer.")
        checked_glyphs.append({"glyph_id": glyph_id, "cluster": cluster})
    try:
        import pymupdf
    except ImportError as exc:
        raise RuntimeError("PyMuPDF is required for PDF font mapping inspection.") from exc
    try:
        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise ValueError("Unable to open the supplied data as a valid PDF.") from exc
    try:
        if document.page_count > max_pages:
            raise ValueError(f"PDF exceeds the {max_pages} page font-mapping limit.")
        if font_xref >= document.xref_length():
            raise ValueError("font_xref is outside the PDF object table.")
        subtype_kind, subtype = document.xref_get_key(font_xref, "Subtype")
        if subtype_kind != "name" or subtype != "/Type0":
            raise ValueError("Only composite Type 0 fonts are supported by this diagnostic.")

        encoding_kind, encoding_value = document.xref_get_key(font_xref, "Encoding")
        encoding_cmap = None
        encoding_identity = False
        if encoding_kind == "name" and encoding_value in ("/Identity-H", "/Identity-V"):
            encoding_identity = True
        elif encoding_kind == "xref":
            encoding_refs = _xref_references(encoding_value)
            if not encoding_refs:
                raise ValueError("Encoding CMap reference is malformed.")
            encoding_cmap = document.xref_stream(encoding_refs[0])
            if not encoding_cmap:
                raise ValueError("Encoding CMap stream is empty or unreadable.")
        else:
            return _blocked_result(checked_glyphs, "The font's named Encoding CMap is not supported by this prototype.")

        descendant_kind, descendant_value = document.xref_get_key(font_xref, "DescendantFonts")
        descendants = _xref_references(descendant_value)
        if descendant_kind not in ("array", "xref") or len(descendants) != 1:
            return _blocked_result(checked_glyphs, "The font does not have exactly one supported descendant CID font.")
        descendant_xref = descendants[0]
        descendant_kind, descendant_subtype = document.xref_get_key(descendant_xref, "Subtype")
        if descendant_kind != "name" or descendant_subtype != "/CIDFontType2":
            return _blocked_result(checked_glyphs, "Only CIDFontType2 descendants with TrueType glyph IDs are supported.")

        cid_kind, cid_value = document.xref_get_key(descendant_xref, "CIDToGIDMap")
        cid_to_gid_map = None
        cid_to_gid_identity = False
        if cid_kind == "name" and cid_value == "/Identity":
            cid_to_gid_identity = True
        elif cid_kind == "xref":
            cid_refs = _xref_references(cid_value)
            if not cid_refs:
                return _blocked_result(checked_glyphs, "CIDToGIDMap stream reference is malformed.")
            cid_to_gid_map = document.xref_stream(cid_refs[0]) or b""
        elif cid_kind in ("null", "none"):
            # The PDF default for CIDFontType2 is an identity CID-to-GID map.
            cid_to_gid_identity = True
        else:
            return _blocked_result(checked_glyphs, "The font uses an unsupported CIDToGIDMap representation.")

        unicode_kind, unicode_value = document.xref_get_key(font_xref, "ToUnicode")
        unicode_refs = _xref_references(unicode_value) if unicode_kind == "xref" else []
        if not unicode_refs:
            return _blocked_result(checked_glyphs, "The font has no readable ToUnicode CMap.")
        to_unicode_cmap = document.xref_stream(unicode_refs[0])
        if not to_unicode_cmap:
            return _blocked_result(checked_glyphs, "The font's ToUnicode CMap stream is empty or unreadable.")

        result = map_harfbuzz_glyphs_to_pdf_codes(
            checked_glyphs,
            encoding_cmap=encoding_cmap,
            encoding_identity=encoding_identity,
            cid_to_gid_map=cid_to_gid_map,
            cid_to_gid_identity=cid_to_gid_identity,
            to_unicode_cmap=to_unicode_cmap,
        )
        result["font_xref"] = font_xref
        result["font_subtype"] = subtype
        result["descendant_font_xref"] = descendant_xref
        return result
    finally:
        document.close()


def inspect_pdf_mapping_for_shaped_glyphs(
    pdf_bytes: bytes,
    font_xref: int,
    glyphs: list[dict[str, Any]],
    harfbuzz_font_bytes: bytes,
    *,
    max_pages: int = 12,
) -> dict[str, Any]:
    """Verify source/embedded glyph identity before resolving PDF charcodes.

    This avoids comparing source-font GIDs directly with a subset font's GIDs.
    Each source glyph must have one verified embedded-font outline/advance
    match. Missing PDF codes remain unmapped; this function never invents them.
    """
    if not isinstance(glyphs, list) or not glyphs or len(glyphs) > _MAX_GLYPHS:
        raise ValueError("glyphs must contain between 1 and 4096 HarfBuzz glyph records.")
    checked: list[dict[str, int]] = []
    for index, item in enumerate(glyphs):
        if not isinstance(item, dict):
            raise ValueError(f"glyphs[{index}] must be an object.")
        glyph_id, cluster = item.get("glyph_id"), item.get("cluster", index)
        if (not isinstance(glyph_id, int) or isinstance(glyph_id, bool)
                or not 0 <= glyph_id <= 0xFFFFFFFF):
            raise ValueError(f"glyphs[{index}].glyph_id must be a non-negative integer.")
        if (not isinstance(cluster, int) or isinstance(cluster, bool)
                or not 0 <= cluster <= 0x7FFFFFFF):
            raise ValueError(f"glyphs[{index}].cluster must be a non-negative integer.")
        checked.append({"glyph_id": glyph_id, "cluster": cluster})

    from pdf_font_face_compatibility import inspect_pdf_font_face_compatibility

    face_report = inspect_pdf_font_face_compatibility(
        pdf_bytes,
        font_xref,
        harfbuzz_font_bytes,
        [item["glyph_id"] for item in checked],
        max_pages=max_pages,
    )
    if not face_report.get("glyph_id_compatibility_complete"):
        result = _blocked_result(
            checked,
            "HarfBuzz source GIDs could not each be uniquely matched to the embedded PDF font by outline and advance.",
        )
        result["font_compatibility"] = face_report
        result["glyph_id_compatibility_complete"] = False
        return result

    remapped_glyphs: list[dict[str, int]] = []
    for item, face_item in zip(checked, face_report["glyph_ids"]):
        candidates = face_item["embedded_glyph_ids"]
        if len(candidates) != 1:
            result = _blocked_result(checked, "A HarfBuzz glyph has no unique embedded-font GID.")
            result["font_compatibility"] = face_report
            result["glyph_id_compatibility_complete"] = False
            return result
        remapped_glyphs.append({"glyph_id": candidates[0], "cluster": item["cluster"]})

    result = inspect_pdf_font_mapping_for_glyphs(
        pdf_bytes, font_xref, remapped_glyphs, max_pages=max_pages
    )
    result["font_compatibility"] = face_report
    result["glyph_id_compatibility_complete"] = True
    for source_item, embedded_item, mapped_item in zip(
        checked, remapped_glyphs, result["glyphs"]
    ):
        mapped_item["source_glyph_id"] = source_item["glyph_id"]
        mapped_item["embedded_glyph_id"] = embedded_item["glyph_id"]
    result["limitations"] = list(result.get("limitations", [])) + [
        "Font outline/advance matching establishes only a candidate GID correspondence; it does not prove PDF text ordering, shaping positions, or Unicode round-trip."
    ]
    return result


__all__ = [
    "inspect_pdf_font_mapping_for_glyphs",
    "inspect_pdf_mapping_for_shaped_glyphs",
    "map_harfbuzz_glyphs_to_pdf_codes",
]
