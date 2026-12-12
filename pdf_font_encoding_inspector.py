"""Read-only PDF font/CMap diagnostics for native text-edit research.

This module deliberately does not rewrite fonts, assign glyph IDs to CIDs, or
claim that a font is safe for Arabic editing. It reports the PDF-side mapping
artifacts that a future native editor must preserve.
"""
from __future__ import annotations

import re
from typing import Any


_MAX_PDF_BYTES = 50 * 1024 * 1024
_XREF_RE = re.compile(r"^(?:xref\s+)?(\d+)\s+\d+\s+R$")
_XREF_REF_RE = re.compile(r"(\d+)\s+\d+\s+R")


def _xref_from_value(value: str) -> int | None:
    match = _XREF_RE.match(value.strip())
    return int(match.group(1)) if match else None


def _xref_references(value: str) -> list[int]:
    """Return indirect object references embedded in a PDF object value."""
    return [int(match.group(1)) for match in _XREF_REF_RE.finditer(value or "")]


def _object_key(document: Any, xref: int, key: str) -> str | None:
    try:
        kind, value = document.xref_get_key(xref, key)
    except (RuntimeError, ValueError, IndexError):
        return None
    return value if kind not in ("null", "none") and value else None



def _cmap_cid_mapping_sample(data: bytes | None, *, limit: int = 64) -> list[dict[str, int]]:
    """Read a bounded sample of simple Encoding CMap charcode-to-CID entries."""
    if not data or limit < 1:
        return []
    sample = data[:4 * 1024 * 1024].decode("latin-1", errors="ignore")
    mappings: list[dict[str, int]] = []
    for block in re.findall(r"\d+\s+begincidchar\b(.*?)\bendcidchar\b", sample, re.S):
        for source, cid in re.findall(r"<([0-9A-Fa-f]+)>\s+(\d+)", block):
            mappings.append({"charcode": int(source, 16), "cid": int(cid)})
            if len(mappings) >= limit:
                return mappings
    for block in re.findall(r"\d+\s+begincidrange\b(.*?)\bendcidrange\b", sample, re.S):
        for first, last, cid_first in re.findall(
            r"<([0-9A-Fa-f]+)>\s+<([0-9A-Fa-f]+)>\s+(\d+)", block
        ):
            start, end, cid = int(first, 16), int(last, 16), int(cid_first)
            if end < start:
                continue
            count = min(end - start + 1, limit - len(mappings))
            mappings.extend(
                {"charcode": start + offset, "cid": cid + offset}
                for offset in range(count)
            )
            if len(mappings) >= limit:
                return mappings
    return mappings



def _decode_cmap_unicode(destination_hex: str) -> str:
    """Decode a ToUnicode destination string as UTF-16BE."""
    raw = bytes.fromhex(destination_hex)
    return raw.decode("utf-16-be", errors="replace")


def _cmap_unicode_mapping_sample(data: bytes | None, *, limit: int = 64) -> list[dict[str, Any]]:
    """Read bounded ToUnicode bfchar/bfrange mappings (PDF charcode -> Unicode)."""
    if not data or limit < 1:
        return []
    sample = data[:4 * 1024 * 1024].decode("latin-1", errors="ignore")
    mappings: list[dict[str, Any]] = []
    for block in re.findall(r"\d+\s+beginbfchar\b(.*?)\bendbfchar\b", sample, re.S):
        for source, destination in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            try:
                mappings.append({"charcode": int(source, 16), "unicode": _decode_cmap_unicode(destination)})
            except (ValueError, UnicodeError):
                continue
            if len(mappings) >= limit:
                return mappings
    for block in re.findall(r"\d+\s+beginbfrange\b(.*?)\bendbfrange\b", sample, re.S):
        pattern = re.compile(
            r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<([0-9A-Fa-f]+)>|\[(.*?)\])",
            re.S,
        )
        for match in pattern.finditer(block):
            start_hex, end_hex, _token, scalar_hex, array_body = match.groups()
            start, end = int(start_hex, 16), int(end_hex, 16)
            if end < start:
                continue
            count = min(end - start + 1, limit - len(mappings))
            if count <= 0:
                return mappings
            if scalar_hex is not None:
                initial = int(scalar_hex, 16)
                if len(scalar_hex) % 2:
                    continue
                width = len(scalar_hex) // 2
                for offset in range(count):
                    try:
                        encoded = (initial + offset).to_bytes(width, "big")
                        decoded = encoded.decode("utf-16-be")
                    except (OverflowError, UnicodeDecodeError):
                        continue
                    mappings.append({"charcode": start + offset, "unicode": decoded})
            else:
                destinations = re.findall(r"<([0-9A-Fa-f]+)>", array_body or "")
                for offset, destination in enumerate(destinations[:count]):
                    try:
                        mappings.append({"charcode": start + offset, "unicode": _decode_cmap_unicode(destination)})
                    except (ValueError, UnicodeError):
                        continue
            if len(mappings) >= limit:
                return mappings
    return mappings


def _cid_to_gid_mapping_sample(data: bytes | None, *, limit: int = 64) -> list[dict[str, int]]:
    """Read a bounded sample of a CIDFontType2 CIDToGIDMap stream."""
    if not data or limit < 1:
        return []
    sample = data[: 4 * 1024 * 1024]
    usable_bytes = len(sample) - (len(sample) % 2)
    return [
        {"cid": offset // 2, "glyph_id": int.from_bytes(sample[offset:offset + 2], "big")}
        for offset in range(0, min(usable_bytes, limit * 2), 2)
    ]



def _cmap_summary(data: bytes | None) -> dict[str, Any]:
    if not data:
        return {
            "present": False,
            "bytes": 0,
            "codespace_range_block_count": 0,
            "codespace_range_entry_count": 0,
            "bfchar_block_count": 0,
            "bfchar_entry_count": 0,
            "bfrange_block_count": 0,
            "bfrange_entry_count": 0,
            "cidchar_block_count": 0,
            "cidchar_entry_count": 0,
            "cidrange_block_count": 0,
            "cidrange_entry_count": 0,
            "sample_truncated": False,
        }
    sample_bytes = data[:4 * 1024 * 1024]
    sample = sample_bytes.decode("latin-1", errors="ignore")
    return {
        "present": True,
        "bytes": len(data),
        "codespace_range_block_count": len(re.findall(r"\bbegincodespacerange\b", sample)),
        "codespace_range_entry_count": sum(
            int(value) for value in re.findall(r"(\d+)\s+begincodespacerange", sample)
        ),
        "bfchar_block_count": len(re.findall(r"\bbeginbfchar\b", sample)),
        "bfchar_entry_count": sum(
            int(value) for value in re.findall(r"(\d+)\s+beginbfchar", sample)
        ),
        "bfrange_block_count": len(re.findall(r"\bbeginbfrange\b", sample)),
        "bfrange_entry_count": sum(
            int(value) for value in re.findall(r"(\d+)\s+beginbfrange", sample)
        ),
        "cidchar_block_count": len(re.findall(r"\bbegincidchar\b", sample)),
        "cidchar_entry_count": sum(int(value) for value in re.findall(r"(\d+)\s+begincidchar", sample)),
        "cidrange_block_count": len(re.findall(r"\bbegincidrange\b", sample)),
        "cidrange_entry_count": sum(int(value) for value in re.findall(r"(\d+)\s+begincidrange", sample)),
        "sample_truncated": len(data) > len(sample_bytes),
    }


def inspect_pdf_font_encodings(pdf_bytes: bytes, *, max_pages: int = 12) -> dict[str, Any]:
    """Summarize font encoding and ToUnicode CMap references without modifying PDF."""
    if not isinstance(pdf_bytes, bytes) or not pdf_bytes:
        raise ValueError("A non-empty PDF byte string is required.")
    if len(pdf_bytes) > _MAX_PDF_BYTES:
        raise ValueError("PDF exceeds the 50 MB font-inspection limit.")
    if not isinstance(max_pages, int) or isinstance(max_pages, bool) or max_pages < 1:
        raise ValueError("max_pages must be a positive integer.")
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("Input does not have a PDF header.")

    try:
        import pymupdf
    except ImportError as exc:
        raise RuntimeError("PyMuPDF is required for PDF font inspection.") from exc

    try:
        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise ValueError("Unable to open the uploaded data as a valid PDF.") from exc
    try:
        if document.page_count > max_pages:
            raise ValueError(f"PDF exceeds the {max_pages} page font-inspection limit.")
        fonts: dict[tuple[int, str], dict[str, Any]] = {}
        for page_index, page in enumerate(document):
            for item in page.get_fonts(full=True):
                xref = int(item[0]) if item and item[0] else 0
                basefont = str(item[3]) if len(item) > 3 else ""
                resource_name = str(item[4]) if len(item) > 4 else ""
                encoding = str(item[5]) if len(item) > 5 else ""
                referencer = int(item[6]) if len(item) > 6 and item[6] else 0
                key = (xref, basefont)
                entry = fonts.setdefault(key, {
                    "xref": xref,
                    "base_font": basefont,
                    "resource_names": [],
                    "encodings": [],
                    "pages": [],
                    "referencer_xrefs": [],
                    "to_unicode": {"present": False, "bytes": 0,
                                   "codespace_range_block_count": 0, "codespace_range_entry_count": 0,
                                   "bfchar_block_count": 0, "bfchar_entry_count": 0,
                                   "bfrange_block_count": 0, "bfrange_entry_count": 0,
                                   "cidchar_block_count": 0, "cidchar_entry_count": 0,
                                   "cidrange_block_count": 0, "cidrange_entry_count": 0,
                                   "unicode_mapping_sample": [], "sample_truncated": False},
                    "encoding_cmap": {"present": False, "bytes": 0,
                                      "codespace_range_block_count": 0, "codespace_range_entry_count": 0,
                                      "bfchar_block_count": 0, "bfchar_entry_count": 0,
                                      "bfrange_block_count": 0, "bfrange_entry_count": 0,
                                      "cidchar_block_count": 0, "cidchar_entry_count": 0,
                                      "cidrange_block_count": 0, "cidrange_entry_count": 0,
                                      "cid_mapping_sample": [], "unicode_mapping_sample": [], "sample_truncated": False},
                    "font_subtype": None,
                    "encoding_object": None,
                    "descendant_fonts_object": None,
                    "descendant_font_details": [],
                    "font_descriptor_xref": None,
                    "embedded_font_streams": [],
                })
                if resource_name and resource_name not in entry["resource_names"]:
                    entry["resource_names"].append(resource_name)
                if encoding and encoding not in entry["encodings"]:
                    entry["encodings"].append(encoding)
                if page_index not in entry["pages"]:
                    entry["pages"].append(page_index)
                if referencer and referencer not in entry["referencer_xrefs"]:
                    entry["referencer_xrefs"].append(referencer)
                if xref and entry["font_subtype"] is None:
                    try:
                        entry["font_subtype"] = document.xref_get_key(xref, "Subtype")[1]
                        encoding_kind, encoding_value = document.xref_get_key(xref, "Encoding")
                        entry["encoding_object"] = encoding_value
                        encoding_cmap_xref = _xref_from_value(encoding_value) if encoding_kind == "xref" else None
                        if encoding_cmap_xref:
                            encoding_cmap_bytes = document.xref_stream(encoding_cmap_xref)
                            entry["encoding_cmap"] = _cmap_summary(encoding_cmap_bytes)
                            entry["encoding_cmap"]["cid_mapping_sample"] = _cmap_cid_mapping_sample(encoding_cmap_bytes)
                        descendant_value = document.xref_get_key(xref, "DescendantFonts")[1]
                        entry["descendant_fonts_object"] = descendant_value
                        for descendant_xref in _xref_references(descendant_value):
                            descendant_subtype = _object_key(document, descendant_xref, "Subtype")
                            cid_to_gid_map = _object_key(document, descendant_xref, "CIDToGIDMap")
                            cid_to_gid_map_odd_byte_count = 0
                            cid_to_gid_map_malformed = False
                            if descendant_subtype != "/CIDFontType2":
                                cid_to_gid_map_kind = "not_applicable"
                            elif cid_to_gid_map == "/Identity":
                                cid_to_gid_map_kind = "identity"
                            elif cid_to_gid_map and _xref_references(cid_to_gid_map):
                                cid_to_gid_map_kind = "stream_reference"
                            elif cid_to_gid_map:
                                cid_to_gid_map_kind = "other"
                            else:
                                cid_to_gid_map_kind = "absent_or_default"
                            cid_to_gid_sample = []
                            cid_to_gid_sample_truncated = False
                            if cid_to_gid_map_kind == "stream_reference":
                                map_refs = _xref_references(cid_to_gid_map)
                                if map_refs:
                                    map_bytes = document.xref_stream(map_refs[0]) or b""
                                    cid_to_gid_sample = _cid_to_gid_mapping_sample(map_bytes)
                                    cid_to_gid_map_odd_byte_count = len(map_bytes) % 2
                                    cid_to_gid_map_malformed = bool(cid_to_gid_map_odd_byte_count)
                                    cid_to_gid_sample_truncated = (
                                        len(map_bytes) > 4 * 1024 * 1024
                                        or len(map_bytes) // 2 > len(cid_to_gid_sample)
                                    )
                            descendant = {
                                "xref": descendant_xref,
                                "subtype": descendant_subtype,
                                "cid_system_info": _object_key(document, descendant_xref, "CIDSystemInfo"),
                                "cid_to_gid_map": cid_to_gid_map,
                                "cid_to_gid_map_kind": cid_to_gid_map_kind,
                                "cid_to_gid_mapping_sample": cid_to_gid_sample,
                                "cid_to_gid_mapping_sample_truncated": cid_to_gid_sample_truncated,
                                "cid_to_gid_map_odd_byte_count": cid_to_gid_map_odd_byte_count,
                                "cid_to_gid_map_malformed": cid_to_gid_map_malformed,
                                "default_width_dw": _object_key(document, descendant_xref, "DW"),
                                "widths_w": _object_key(document, descendant_xref, "W"),
                                "glyph_mapping_resolved": False,
                            }
                            descriptor_value = _object_key(document, descendant_xref, "FontDescriptor") or ""
                            descriptor_refs = _xref_references(descriptor_value)
                            if descriptor_refs:
                                descriptor_xref = descriptor_refs[0]
                                descendant["font_descriptor_xref"] = descriptor_xref
                                if entry["font_descriptor_xref"] is None:
                                    entry["font_descriptor_xref"] = descriptor_xref
                                for stream_key in ("FontFile", "FontFile2", "FontFile3"):
                                    stream_refs = _xref_references(_object_key(document, descriptor_xref, stream_key) or "")
                                    if stream_refs:
                                        stream_info = {"key": stream_key, "xref": stream_refs[0]}
                                        descendant.setdefault("embedded_font_streams", []).append(stream_info)
                                        if stream_info not in entry["embedded_font_streams"]:
                                            entry["embedded_font_streams"].append(stream_info)
                            entry["descendant_font_details"].append(descendant)
                        if not entry["descendant_font_details"]:
                            descriptor_value = _object_key(document, xref, "FontDescriptor") or ""
                            descriptor_refs = _xref_references(descriptor_value)
                            if descriptor_refs:
                                descriptor_xref = descriptor_refs[0]
                                entry["font_descriptor_xref"] = descriptor_xref
                                for stream_key in ("FontFile", "FontFile2", "FontFile3"):
                                    stream_refs = _xref_references(_object_key(document, descriptor_xref, stream_key) or "")
                                    if stream_refs:
                                        stream_info = {"key": stream_key, "xref": stream_refs[0]}
                                        if stream_info not in entry["embedded_font_streams"]:
                                            entry["embedded_font_streams"].append(stream_info)
                        kind, value = document.xref_get_key(xref, "ToUnicode")
                        cmap_xref = _xref_from_value(value) if kind == "xref" else None
                        if cmap_xref:
                            to_unicode_bytes = document.xref_stream(cmap_xref)
                            entry["to_unicode"] = _cmap_summary(to_unicode_bytes)
                            entry["to_unicode"]["unicode_mapping_sample"] = _cmap_unicode_mapping_sample(to_unicode_bytes)
                    except (RuntimeError, ValueError, IndexError):
                        entry["object_inspection_error"] = True

        return {
            "mode": "read_only_pdf_font_encoding_diagnostic",
            "page_count": document.page_count,
            "font_count": len(fonts),
            "fonts": list(fonts.values()),
            "arabic_editing_ready": False,
            "glyph_to_cid_mapping_performed": False,
            "glyph_mapping_resolved": False,
            "pdf_modified": False,
            "pdf_written": False,
            "limitations": [
                "A ToUnicode CMap supports Unicode extraction; it does not prove glyph IDs map to embedded PDF character codes.",
                "The diagnostic does not parse every Encoding CMap or prove Arabic shaping, bidi order, visual placement, or round-trip fidelity.",
                "Font subset embedding and licensing rights require separate inspection.",
            ],
        }
    finally:
        document.close()


__all__ = ["inspect_pdf_font_encodings"]
