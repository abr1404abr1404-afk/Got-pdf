"""Conservative, read-only lexer for PDF page content streams.

This module records byte ranges for text-showing operators. It deliberately does
not decode glyphs, infer Unicode, resolve fonts, or rewrite a PDF content stream.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

import pymupdf

from pdf_cmap import CMapSyntaxError, parse_tounicode_cmap

MAX_CONTENT_STREAM_BYTES = 8 * 1024 * 1024
MAX_CONTENT_TOKENS = 200_000
MAX_COMPOSITE_DEPTH = 32
MAX_PENDING_OPERANDS = 1_024
MAX_CONTENT_STREAMS_PER_PAGE = 128
MAX_TOTAL_CONTENT_BYTES = 32 * 1024 * 1024

_WHITESPACE = b"\x00\t\n\f\r "
_DELIMITERS = b"()<>[]{}/%"
_HEX_DIGITS = b"0123456789abcdefABCDEF"
_NUMBER = re.compile(rb"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)\Z")

_TEXT_OPERATORS = frozenset({
    "Tc", "Tw", "Tz", "TL", "Tf", "Tr", "Ts",
    "Td", "TD", "Tm", "T*",
    "Tj", "TJ", "'", '"',
})

# PDF 1.7 content-stream operators. Unknown operators cannot be assumed inert.
_CONTENT_OPERATORS = frozenset({
    "w", "J", "j", "M", "d", "ri", "i", "gs",
    "q", "Q", "cm",
    "m", "l", "c", "v", "y", "h", "re",
    "S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n",
    "W", "W*",
    "BT", "ET", "Tc", "Tw", "Tz", "TL", "Tf", "Tr", "Ts",
    "Td", "TD", "Tm", "T*", "Tj", "TJ", "'", '"',
    "d0", "d1",
    "CS", "cs", "SC", "SCN", "sc", "scn", "G", "g",
    "RG", "rg", "K", "k",
    "sh", "Do",
    "MP", "DP", "BMC", "BDC", "EMC",
    "BX", "EX", "BI", "ID", "EI",
})


class ContentStreamSyntaxError(ValueError):
    """The supplied content stream is malformed or ambiguous."""


class UnsupportedContentStream(ContentStreamSyntaxError):
    """The stream uses a construct this conservative analyzer will not scan."""


@dataclass(frozen=True)
class _Token:
    kind: str
    start: int
    end: int
    raw: bytes
    items: tuple[Any, ...] = ()


class _Scanner:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.length = len(data)
        self.position = 0
        self.token_count = 0

    def _bump(self) -> None:
        self.token_count += 1
        if self.token_count > MAX_CONTENT_TOKENS:
            raise UnsupportedContentStream("content stream token limit exceeded")

    def _skip_space_and_comments(self) -> None:
        while self.position < self.length:
            current = self.data[self.position]
            if current in _WHITESPACE:
                self.position += 1
                continue
            if current == ord("%"):
                while self.position < self.length and self.data[self.position] not in (10, 13):
                    self.position += 1
                continue
            break

    def _read_literal_string(self) -> _Token:
        start = self.position
        self.position += 1
        nesting = 1
        while self.position < self.length:
            current = self.data[self.position]
            if current == ord("\\"):
                self.position += 1
                if self.position >= self.length:
                    raise ContentStreamSyntaxError("unterminated escape in literal string")
                escaped = self.data[self.position]
                if escaped == 13:
                    self.position += 1
                    if self.position < self.length and self.data[self.position] == 10:
                        self.position += 1
                elif escaped == 10:
                    self.position += 1
                else:
                    self.position += 1
                continue
            if current == ord("("):
                nesting += 1
            elif current == ord(")"):
                nesting -= 1
                if nesting == 0:
                    self.position += 1
                    raw = self.data[start:self.position]
                    return _Token("literal_string", start, self.position, raw)
            self.position += 1
        raise ContentStreamSyntaxError("unterminated literal string")

    def _read_hex_string(self) -> _Token:
        start = self.position
        self.position += 1
        while self.position < self.length:
            current = self.data[self.position]
            if current == ord(">"):
                self.position += 1
                return _Token("hex_string", start, self.position, self.data[start:self.position])
            if current not in _WHITESPACE and current not in _HEX_DIGITS:
                raise ContentStreamSyntaxError("invalid byte in hexadecimal string")
            self.position += 1
        raise ContentStreamSyntaxError("unterminated hexadecimal string")

    def _read_name(self) -> _Token:
        start = self.position
        self.position += 1
        while self.position < self.length:
            current = self.data[self.position]
            if current in _WHITESPACE or current in _DELIMITERS:
                break
            if current == ord("#"):
                if (self.position + 2 >= self.length
                        or self.data[self.position + 1] not in _HEX_DIGITS
                        or self.data[self.position + 2] not in _HEX_DIGITS):
                    raise ContentStreamSyntaxError("invalid hexadecimal escape in name")
                self.position += 3
            else:
                self.position += 1
        return _Token("name", start, self.position, self.data[start:self.position])

    def _read_array(self, depth: int) -> _Token:
        start = self.position
        self.position += 1
        items: list[_Token] = []
        while True:
            self._skip_space_and_comments()
            if self.position >= self.length:
                raise ContentStreamSyntaxError("unterminated array")
            if self.data[self.position] == ord("]"):
                self.position += 1
                return _Token("array", start, self.position, self.data[start:self.position], tuple(items))
            item = self._read_object(depth + 1)
            if item.kind == "keyword":
                raise ContentStreamSyntaxError("operator-like token is not valid inside an array")
            items.append(item)

    def _read_dictionary(self, depth: int) -> _Token:
        start = self.position
        self.position += 2
        pairs: list[tuple[_Token, _Token]] = []
        while True:
            self._skip_space_and_comments()
            if self.position >= self.length:
                raise ContentStreamSyntaxError("unterminated dictionary")
            if self.data.startswith(b">>", self.position):
                self.position += 2
                return _Token("dictionary", start, self.position, self.data[start:self.position], tuple(pairs))
            key = self._read_object(depth + 1)
            if key.kind != "name":
                raise ContentStreamSyntaxError("dictionary key is not a name")
            value = self._read_object(depth + 1)
            if value.kind == "keyword":
                raise ContentStreamSyntaxError("operator-like token is not valid as a dictionary value")
            pairs.append((key, value))

    def _read_atom(self) -> _Token:
        start = self.position
        while self.position < self.length:
            current = self.data[self.position]
            if current in _WHITESPACE or current in _DELIMITERS:
                break
            self.position += 1
        if self.position == start:
            raise ContentStreamSyntaxError("unexpected delimiter")
        raw = self.data[start:self.position]
        if len(raw) > 256:
            raise UnsupportedContentStream("oversized atom")
        if raw in (b"true", b"false", b"null"):
            return _Token("keyword_value", start, self.position, raw)
        if _NUMBER.fullmatch(raw):
            return _Token("number", start, self.position, raw)
        try:
            raw.decode("ascii")
        except UnicodeDecodeError as exc:
            raise ContentStreamSyntaxError("non-ASCII operator or atom") from exc
        return _Token("keyword", start, self.position, raw)

    def _read_object(self, depth: int = 0) -> _Token:
        if depth > MAX_COMPOSITE_DEPTH:
            raise UnsupportedContentStream("composite nesting limit exceeded")
        self._skip_space_and_comments()
        if self.position >= self.length:
            raise ContentStreamSyntaxError("unexpected end of content stream")
        self._bump()
        current = self.data[self.position]
        if current == ord("("):
            return self._read_literal_string()
        if current == ord("/"):
            return self._read_name()
        if current == ord("["):
            return self._read_array(depth)
        if self.data.startswith(b"<<", self.position):
            return self._read_dictionary(depth)
        if current == ord("<"):
            return self._read_hex_string()
        if current in (ord(")"), ord("]"), ord(">")):
            raise ContentStreamSyntaxError("unmatched closing delimiter")
        return self._read_atom()


def _is_string(token: _Token) -> bool:
    return token.kind in {"literal_string", "hex_string"}


def _require_operands(operator: str, operands: tuple[_Token, ...],
                      expected: tuple[str, ...]) -> None:
    if len(operands) != len(expected):
        raise ContentStreamSyntaxError(f"wrong operand count for {operator}")
    for token, kind in zip(operands, expected):
        if token.kind != kind:
            raise ContentStreamSyntaxError(f"wrong operand type for {operator}")


def _validate_text_operator(operator: str, operands: tuple[_Token, ...]) -> list[list[int]]:
    string_spans: list[list[int]] = []
    if operator in {"Tj", "'"}:
        if len(operands) != 1 or not _is_string(operands[0]):
            raise ContentStreamSyntaxError(f"invalid string operand for {operator}")
        string_spans.append([operands[0].start, operands[0].end])
    elif operator == '"':
        if (len(operands) != 3 or operands[0].kind != "number"
                or operands[1].kind != "number" or not _is_string(operands[2])):
            raise ContentStreamSyntaxError('invalid string operands for "')
        string_spans.append([operands[2].start, operands[2].end])
    elif operator == "TJ":
        _require_operands(operator, operands, ("array",))
        for item in operands[0].items:
            if _is_string(item):
                string_spans.append([item.start, item.end])
            elif item.kind != "number":
                raise ContentStreamSyntaxError("TJ array may contain only strings and numbers")
    elif operator == "Tf":
        _require_operands(operator, operands, ("name", "number"))
    elif operator == "Tm":
        _require_operands(operator, operands, ("number",) * 6)
    elif operator in {"Td", "TD"}:
        _require_operands(operator, operands, ("number", "number"))
    elif operator in {"Tc", "Tw", "Tz", "TL", "Tr", "Ts"}:
        _require_operands(operator, operands, ("number",))
    elif operator == "T*":
        _require_operands(operator, operands, ())
    return string_spans


def analyze_pdf_content_stream(content: bytes | bytearray | memoryview) -> dict[str, Any]:
    """Analyze text operators and their original byte spans without modifying content.

    Inline images, malformed syntax, unbalanced text objects and unsupported text
    operand forms are rejected. String bytes are not decoded as Unicode.
    """
    if not isinstance(content, (bytes, bytearray, memoryview)):
        raise TypeError("content must be bytes-like")
    data = bytes(content)
    if len(data) > MAX_CONTENT_STREAM_BYTES:
        raise UnsupportedContentStream("content stream exceeds the size limit")

    scanner = _Scanner(data)
    pending: list[_Token] = []
    text_operations: list[dict[str, Any]] = []
    text_objects: list[dict[str, int]] = []
    active_text_object: dict[str, int] | None = None
    active_font_resource: str | None = None

    while True:
        scanner._skip_space_and_comments()
        if scanner.position >= scanner.length:
            break
        token = scanner._read_object()
        if token.kind != "keyword":
            pending.append(token)
            if len(pending) > MAX_PENDING_OPERANDS:
                raise UnsupportedContentStream("too many pending operands")
            continue

        try:
            operator = token.raw.decode("ascii")
        except UnicodeDecodeError as exc:
            raise ContentStreamSyntaxError("non-ASCII operator") from exc
        operands = tuple(pending)
        pending.clear()

        if operator not in _CONTENT_OPERATORS:
            raise UnsupportedContentStream(f"unknown content-stream operator: {operator}")
        if operator == "BI":
            # Stop at BI itself: inline-image payload bytes are not PDF tokens.
            raise UnsupportedContentStream("inline images are not supported by this analyzer")
        if operator in {"ID", "EI"}:
            raise ContentStreamSyntaxError(f"unexpected inline-image marker: {operator}")
        if operator == "Do":
            # A Form XObject may draw additional text outside this page stream.
            raise UnsupportedContentStream("XObject invocation requires recursive resource analysis")
        if operator == "BT":
            if active_text_object is not None:
                raise ContentStreamSyntaxError("nested BT operator")
            if operands:
                raise ContentStreamSyntaxError("BT must not have operands")
            active_text_object = {
                "index": len(text_objects),
                "start": token.start,
                "end": -1,
                "operation_count": 0,
            }
            continue
        if operator in {"q", "Q"}:
            # q/Q save and restore graphics state, including text-state parameters.
            # Do not attribute following strings until a fresh Tf establishes the font.
            active_font_resource = None
            continue
        if operator == "ET":
            if active_text_object is None:
                raise ContentStreamSyntaxError("ET without a matching BT")
            if operands:
                raise ContentStreamSyntaxError("ET must not have operands")
            active_text_object["end"] = token.end
            text_objects.append(active_text_object)
            active_text_object = None
            continue
        if operator in _TEXT_OPERATORS:
            if active_text_object is None:
                raise ContentStreamSyntaxError(f"text operator {operator} is outside BT/ET")
            string_spans = _validate_text_operator(operator, operands)
            if operator == "Tf":
                raw_name = operands[0].raw[1:]
                try:
                    active_font_resource = re.sub(
                        rb"#([0-9A-Fa-f]{2})",
                        lambda match: bytes([int(match.group(1), 16)]),
                        raw_name,
                    ).decode("latin-1")
                except (ValueError, UnicodeDecodeError):
                    active_font_resource = None
            active_text_object["operation_count"] += 1
            operand_spans = [[item.start, item.end] for item in operands]
            operation_start = min((item.start for item in operands), default=token.start)
            text_operations.append({
                "operator": operator,
                "text_object_index": active_text_object["index"],
                "byte_range": [operation_start, token.end],
                "operator_span": [token.start, token.end],
                "operand_spans": operand_spans,
                "operand_types": [item.kind for item in operands],
                "string_spans": string_spans,
                "font_resource_name": active_font_resource,
            })

    if pending:
        raise ContentStreamSyntaxError("dangling operands at end of content stream")
    if active_text_object is not None:
        raise ContentStreamSyntaxError("BT without a matching ET")

    return {
        "content_bytes": len(data),
        "text_object_count": len(text_objects),
        "text_objects": text_objects,
        "text_operation_count": len(text_operations),
        "text_operations": text_operations,
    }



def _decode_pdf_string_token(raw: bytes) -> bytes:
    """Decode PDF literal/hex string syntax into source bytes, without text decoding."""
    if raw.startswith(b"<") and raw.endswith(b">"):
        digits = re.sub(rb"\s+", b"", raw[1:-1])
        if len(digits) % 2:
            digits += b"0"
        try:
            return bytes.fromhex(digits.decode("ascii"))
        except ValueError as exc:
            raise ContentStreamSyntaxError("invalid hexadecimal text string") from exc
    if not (raw.startswith(b"(") and raw.endswith(b")")):
        raise ContentStreamSyntaxError("unsupported PDF text string token")
    source = raw[1:-1]
    output = bytearray()
    index = 0
    escapes = {
        ord("n"): 10, ord("r"): 13, ord("t"): 9,
        ord("b"): 8, ord("f"): 12,
        ord("("): 40, ord(")"): 41, ord("\\"): 92,
    }
    while index < len(source):
        value = source[index]
        index += 1
        if value != ord("\\"):
            output.append(value)
            continue
        if index >= len(source):
            raise ContentStreamSyntaxError("trailing escape in PDF text string")
        escaped = source[index]
        index += 1
        if escaped in escapes:
            output.append(escapes[escaped])
        elif escaped in (10, 13):
            if escaped == 13 and index < len(source) and source[index] == 10:
                index += 1
        elif ord("0") <= escaped <= ord("7"):
            octal = bytearray([escaped])
            for _ in range(2):
                if index < len(source) and ord("0") <= source[index] <= ord("7"):
                    octal.append(source[index])
                    index += 1
                else:
                    break
            output.append(int(octal, 8) & 0xFF)
        else:
            output.append(escaped)
    return bytes(output)


def _segment_tounicode_codes(data: bytes,
                             codespaces: list[dict[str, str]]) -> tuple[list[bytes], int]:
    """Split source bytes only where exactly one validated codespace length matches."""
    ranges = [
        (bytes.fromhex(item["low"]), bytes.fromhex(item["high"]))
        for item in codespaces
    ]
    codes: list[bytes] = []
    offset = 0
    undecodable = 0
    while offset < len(data):
        matches = []
        for low, high in ranges:
            length = len(low)
            if offset + length > len(data):
                continue
            candidate = data[offset:offset + length]
            if low <= candidate <= high:
                matches.append(candidate)
        if len(matches) != 1:
            undecodable += len(data) - offset
            break
        codes.append(matches[0])
        offset += len(matches[0])
    return codes, undecodable


def _trace_tounicode_coverage(content: bytes, analysis: dict[str, Any],
                              font_resources: list[dict[str, Any]]) -> dict[str, Any]:
    """Report source-code coverage by active Tf resource; never claim glyph decoding."""
    fonts = {item.get("resource_name", ""): item for item in font_resources}
    stats: dict[str, dict[str, Any]] = {}
    undecodable_operations = 0
    text_operations = 0
    for operation in analysis.get("text_operations", []):
        if operation["operator"] not in {"Tj", "TJ", "'", '"'}:
            continue
        text_operations += 1
        resource_name = operation.get("font_resource_name")
        font = fonts.get(resource_name or "")
        mappings = (font or {}).get("_to_unicode_mappings")
        summary = (font or {}).get("to_unicode_summary")
        if not font or mappings is None or not summary:
            undecodable_operations += 1
            continue
        item = stats.setdefault(resource_name, {
            "font_resource_name": resource_name,
            "distinct_source_code_count": 0,
            "mapped_source_code_count": 0,
            "missing_source_code_count": 0,
            "undecodable_byte_count": 0,
        })
        seen: set[str] = item.setdefault("_seen", set())
        for start, end in operation.get("string_spans", []):
            raw = _decode_pdf_string_token(content[start:end])
            codes, undecodable = _segment_tounicode_codes(
                raw, summary["codespace_ranges"]
            )
            item["undecodable_byte_count"] += undecodable
            for code in codes:
                key = code.hex().upper()
                if key in seen:
                    continue
                seen.add(key)
                item["distinct_source_code_count"] += 1
                if key in mappings:
                    item["mapped_source_code_count"] += 1
                else:
                    item["missing_source_code_count"] += 1
    font_reports = []
    for item in stats.values():
        item.pop("_seen", None)
        font_reports.append(item)
    return {
        "text_showing_operation_count": text_operations,
        "operations_without_validated_font_map": undecodable_operations,
        "fonts": font_reports,
        "glyph_mapping_decoded": False,
        "read_only": True,
    }


def _inspect_page_font_resources(document: pymupdf.Document,
                                  page: pymupdf.Page) -> list[dict[str, Any]]:
    """Inventory page-visible fonts and validate direct ToUnicode streams read-only."""
    resources: list[dict[str, Any]] = []
    try:
        fonts = page.get_fonts(full=True)
    except Exception:
        return resources

    for entry in fonts:
        if len(entry) < 6:
            continue
        xref, extension, font_type, base_font, resource_name, encoding, *tail = entry
        font_xref = int(xref or 0)
        to_unicode_kind = "unavailable"
        to_unicode_ref: int | None = None
        cmap_status = "absent"
        cmap_summary: dict[str, Any] | None = None

        if font_xref > 0:
            try:
                to_unicode_kind, value = document.xref_get_key(font_xref, "ToUnicode")
                if to_unicode_kind == "xref":
                    match = re.fullmatch(r"\s*(\d+)\s+\d+\s+R\s*", str(value))
                    if not match:
                        cmap_status = "unsupported_reference"
                    else:
                        to_unicode_ref = int(match.group(1))
                        if not 0 < to_unicode_ref < document.xref_length():
                            cmap_status = "invalid_reference"
                        else:
                            try:
                                cmap_bytes = document.xref_stream(to_unicode_ref)
                            except Exception:
                                cmap_bytes = None
                            if cmap_bytes is None:
                                cmap_status = "stream_unreadable"
                            elif len(cmap_bytes) > 2 * 1024 * 1024:
                                cmap_status = "stream_too_large"
                            else:
                                try:
                                    parsed = parse_tounicode_cmap(cmap_bytes)
                                    cmap_summary = {
                                        "mapping_count": parsed["mapping_count"],
                                        "codespace_ranges": parsed["codespace_ranges"],
                                        "section_counts": parsed["section_counts"],
                                        "validated": True,
                                    }
                                    cmap_status = "validated_subset"
                                except CMapSyntaxError:
                                    cmap_status = "invalid_or_unsupported"
                elif to_unicode_kind == "null":
                    cmap_status = "absent"
                else:
                    cmap_status = "unsupported_entry_kind"
            except Exception:
                to_unicode_kind = "unreadable"
                cmap_status = "inspection_error"

        resources.append({
            "xref": font_xref,
            "resource_name": str(resource_name or ""),
            "base_font": str(base_font or ""),
            "font_type": str(font_type or ""),
            "extension": str(extension or ""),
            "encoding": str(encoding or ""),
            "referencer_xref": int(tail[0]) if tail and str(tail[0]).lstrip("-").isdigit() else None,
            "to_unicode_present": to_unicode_kind == "xref",
            "to_unicode_entry_kind": to_unicode_kind,
            "to_unicode_xref": to_unicode_ref,
            "to_unicode_status": cmap_status,
            "to_unicode_summary": cmap_summary,
            "_to_unicode_mappings": parsed["mappings"] if cmap_status == "validated_subset" else None,
            "glyph_mapping_decoded": False,
        })
    return resources


def inspect_pdf_content_streams(data: bytes | bytearray | memoryview) -> dict[str, Any]:
    """Read every page's complete Contents sequence and trace supported text operators.

    Offsets refer to Page.read_contents()'s concatenated byte sequence. Per-stream
    offsets are returned only if concatenating decoded xref streams reproduces
    that exact sequence. This function never calls clean_contents() or
    update_stream(), and never changes the source document.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("PDF input must be bytes-like")
    source = bytes(data)
    if not source.startswith(b"%PDF-"):
        raise ValueError("المدخل ليس ملف PDF صالحًا.")
    try:
        document = pymupdf.open(stream=source, filetype="pdf")
    except Exception as exc:
        raise ValueError("تعذّر فتح ملف PDF لتحليل تدفقات المحتوى.") from exc
    if document.needs_pass:
        document.close()
        raise ValueError("افتح الملف المحمي بكلمة المرور أولًا.")
    if not 1 <= document.page_count <= 200:
        document.close()
        raise ValueError("عدد صفحات الملف خارج الحد المسموح.")

    pages: list[dict[str, Any]] = []
    total_bytes = 0
    try:
        for page_index in range(document.page_count):
            page = document.load_page(page_index)
            try:
                content = page.read_contents()
                xrefs = [int(xref) for xref in page.get_contents()]
            except Exception as exc:
                pages.append({
                    "page": page_index + 1,
                    "analysis_error": "page_content_sequence_unreadable",
                    "error_type": type(exc).__name__,
                    "text_operations": [],
                    "rewriting_enabled": False,
                })
                continue

            total_bytes += len(content)
            if total_bytes > MAX_TOTAL_CONTENT_BYTES:
                pages.append({
                    "page": page_index + 1,
                    "content_bytes": len(content),
                    "content_xrefs": xrefs,
                    "analysis_error": "document_content_byte_budget_exceeded",
                    "text_operations": [],
                    "rewriting_enabled": False,
                })
                break

            segments: list[dict[str, Any]] = []
            stream_offsets_are_mappable = len(xrefs) <= MAX_CONTENT_STREAMS_PER_PAGE
            stream_mapping_error: str | None = None
            search_offset = 0
            if not stream_offsets_are_mappable:
                stream_mapping_error = "too_many_content_streams"
            else:
                for xref in xrefs:
                    try:
                        stream_data = document.xref_stream(xref)
                    except Exception:
                        stream_data = None
                    if stream_data is None:
                        stream_mapping_error = "content_stream_xref_unreadable"
                        break
                    stream_data = bytes(stream_data)
                    if not stream_data:
                        stream_mapping_error = "empty_content_stream_has_ambiguous_offset"
                        break
                    if len(stream_data) > MAX_CONTENT_STREAM_BYTES:
                        stream_mapping_error = "content_stream_exceeds_size_limit"
                        break

                    start = content.find(stream_data, search_offset)
                    if start < 0:
                        stream_mapping_error = "decoded_stream_not_found_in_page_sequence"
                        break
                    separator = content[search_offset:start]
                    if any(value not in _WHITESPACE for value in separator):
                        stream_mapping_error = "non_whitespace_between_decoded_streams"
                        break

                    segment = {
                        "xref": xref,
                        "byte_range": [start, start + len(stream_data)],
                        "byte_length": len(stream_data),
                        "sha256": hashlib.sha256(stream_data).hexdigest(),
                    }
                    if separator:
                        segment["separator_before_range"] = [search_offset, start]
                    segments.append(segment)
                    search_offset = start + len(stream_data)

                if stream_mapping_error is None:
                    trailing = content[search_offset:]
                    if any(value not in _WHITESPACE for value in trailing):
                        stream_mapping_error = "non_whitespace_after_decoded_streams"

            stream_offsets_are_mappable = stream_mapping_error is None
            if not stream_offsets_are_mappable:
                segments = []

            font_resources = _inspect_page_font_resources(document, page)
            page_report: dict[str, Any] = {
                "page": page_index + 1,
                "font_resources": font_resources,
                "content_xrefs": xrefs,
                "content_bytes": len(content),
                "content_sha256": hashlib.sha256(content).hexdigest(),
                "stream_offsets_are_mappable": stream_offsets_are_mappable,
                "stream_mapping_error": stream_mapping_error,
                "stream_segments": segments,
                "rewriting_enabled": False,
            }
            try:
                page_report["analysis"] = analyze_pdf_content_stream(content)
                page_report["analysis_status"] = "parsed"
                page_report["tounicode_coverage"] = _trace_tounicode_coverage(
                    content, page_report["analysis"], font_resources
                )
                for font in font_resources:
                    font.pop("_to_unicode_mappings", None)
            except UnsupportedContentStream as exc:
                page_report["analysis_status"] = "unsupported"
                page_report["analysis_error"] = str(exc)
                page_report["text_operations"] = []
            except ContentStreamSyntaxError as exc:
                page_report["analysis_status"] = "malformed"
                page_report["analysis_error"] = str(exc)
                page_report["text_operations"] = []
            pages.append(page_report)

        return {
            "source_sha256": hashlib.sha256(source).hexdigest(),
            "page_count": document.page_count,
            "total_content_bytes": total_bytes,
            "pages": pages,
            "read_only": True,
            "rewriting_enabled": False,
        }
    finally:
        document.close()
