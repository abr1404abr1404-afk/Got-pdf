"""Strict, read-only parser for the useful subset of PDF ToUnicode CMaps.

Only codespace ranges, bfchar, and bfrange are accepted. Unsupported CMap
constructs fail closed; this module never edits a PDF or guesses glyph meaning.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

MAX_CMAP_BYTES = 2 * 1024 * 1024
MAX_CMAP_TOKENS = 200_000
MAX_MAPPINGS = 100_000
MAX_SOURCE_CODE_BYTES = 4
MAX_DESTINATION_BYTES = 16

_TOKEN = re.compile(
    rb"\s+|%[^\r\n]*|<([0-9A-Fa-f\s]*)>|\((?:\\\\.|[^\\\\)])*\)|"
    rb"\[|\]|[{}]|[+-]?[0-9]+|[A-Za-z][A-Za-z0-9_]*|/[^\s<>\[\](){}%/]+"
)


class CMapSyntaxError(ValueError):
    """The CMap is malformed, ambiguous, or outside the supported subset."""


@dataclass(frozen=True)
class _Token:
    kind: str
    value: Any
    offset: int


def _tokens(data: bytes) -> list[_Token]:
    result: list[_Token] = []
    pos = 0
    while pos < len(data):
        match = _TOKEN.match(data, pos)
        if match is None:
            raise CMapSyntaxError(f"unsupported CMap byte at offset {pos}")
        raw = match.group(0)
        start = pos
        pos = match.end()
        if raw.isspace() or raw.startswith(b"%"):
            continue
        if raw.startswith(b"<"):
            digits = re.sub(rb"\s+", b"", match.group(1) or b"")
            if len(digits) % 2:
                digits += b"0"
            try:
                value = bytes.fromhex(digits.decode("ascii"))
            except ValueError as exc:
                raise CMapSyntaxError("invalid hexadecimal CMap string") from exc
            result.append(_Token("hex", value, start))
        elif raw.startswith(b"("):
            result.append(_Token("literal", raw, start))
        elif raw == b"[":
            result.append(_Token("lbracket", raw, start))
        elif raw == b"]":
            result.append(_Token("rbracket", raw, start))
        elif raw in (b"{", b"}"):
            result.append(_Token("brace", raw, start))
        elif re.fullmatch(rb"[+-]?[0-9]+", raw):
            result.append(_Token("integer", int(raw), start))
        elif raw.startswith(b"/"):
            result.append(_Token("name", raw[1:].decode("ascii"), start))
        else:
            result.append(_Token("word", raw.decode("ascii"), start))
        if len(result) > MAX_CMAP_TOKENS:
            raise CMapSyntaxError("CMap token limit exceeded")
    return result


def _decode_unicode(value: bytes) -> str:
    if not value or len(value) > MAX_DESTINATION_BYTES or len(value) % 2:
        raise CMapSyntaxError("destination must be a bounded UTF-16BE string")
    try:
        decoded = value.decode("utf-16-be", errors="strict")
    except UnicodeDecodeError as exc:
        raise CMapSyntaxError("invalid UTF-16BE destination") from exc
    if not decoded or "\x00" in decoded:
        raise CMapSyntaxError("empty or NUL-containing Unicode destination")
    return decoded


def _valid_source(value: bytes) -> bool:
    return 1 <= len(value) <= MAX_SOURCE_CODE_BYTES


def parse_tounicode_cmap(data: bytes | bytearray | memoryview) -> dict[str, Any]:
    """Parse a bounded ToUnicode CMap into validated source-byte mappings.

    Supports codespacerange, bfchar, and bfRange (including destination arrays).
    It rejects usecmap, duplicate source mappings, overlapping code spaces,
    invalid UTF-16BE, oversized ranges, and all unknown CMap operators.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("CMap input must be bytes-like")
    source = bytes(data)
    if not source or len(source) > MAX_CMAP_BYTES:
        raise CMapSyntaxError("CMap is empty or exceeds the size limit")

    tokens = _tokens(source)
    words = [i for i, token in enumerate(tokens) if token.kind == "word"]
    try:
        start = next(i for i in words if tokens[i].value == "begincmap")
    except StopIteration as exc:
        raise CMapSyntaxError("missing begincmap") from exc
    try:
        end = next(i for i in words if i > start and tokens[i].value == "endcmap")
    except StopIteration as exc:
        raise CMapSyntaxError("missing endcmap") from exc

    body = tokens[start + 1:end]
    mappings: dict[bytes, str] = {}
    code_spaces: list[tuple[bytes, bytes]] = []
    section_counts = {"codespacerange": 0, "bfchar": 0, "bfrange": 0}
    index = 0

    def take(kind: str) -> _Token:
        nonlocal index
        if index >= len(body) or body[index].kind != kind:
            actual = body[index].kind if index < len(body) else "end"
            raise CMapSyntaxError(f"expected {kind}, found {actual}")
        token = body[index]
        index += 1
        return token

    def take_hex() -> bytes:
        return take("hex").value

    def add_mapping(code: bytes, text: str) -> None:
        if not _valid_source(code):
            raise CMapSyntaxError("source character code length is unsupported")
        if code in mappings:
            raise CMapSyntaxError("duplicate source character mapping")
        if len(mappings) >= MAX_MAPPINGS:
            raise CMapSyntaxError("CMap mapping limit exceeded")
        mappings[code] = text

    while index < len(body):
        token = body[index]
        if token.kind == "word" and token.value == "usecmap":
            raise CMapSyntaxError("usecmap inheritance is not supported")
        is_section = (
            token.kind == "integer" and index + 1 < len(body)
            and body[index + 1].kind == "word"
            and body[index + 1].value in {
                "begincodespacerange", "beginbfchar", "beginbfrange"
            }
        )
        if not is_section:
            if token.kind == "word" and token.value.startswith("begin") and token.value != "begin":
                raise CMapSyntaxError(f"unsupported CMap section: {token.value}")
            index += 1
            continue
        if is_section:
            count = take("integer").value
            if count < 0 or count > MAX_MAPPINGS:
                raise CMapSyntaxError("invalid CMap section count")
            operator = take("word").value
            if operator == "begincodespacerange":
                section_counts["codespacerange"] += 1
                for _ in range(count):
                    low, high = take_hex(), take_hex()
                    if not _valid_source(low) or len(low) != len(high) or low > high:
                        raise CMapSyntaxError("invalid codespace range")
                    code_spaces.append((low, high))
                if take("word").value != "endcodespacerange":
                    raise CMapSyntaxError("missing endcodespacerange")
            elif operator == "beginbfchar":
                section_counts["bfchar"] += 1
                for _ in range(count):
                    code = take_hex()
                    text = _decode_unicode(take_hex())
                    add_mapping(code, text)
                if take("word").value != "endbfchar":
                    raise CMapSyntaxError("missing endbfchar")
            elif operator == "beginbfrange":
                section_counts["bfrange"] += 1
                for _ in range(count):
                    first, last = take_hex(), take_hex()
                    if (not _valid_source(first) or len(first) != len(last)
                            or first > last):
                        raise CMapSyntaxError("invalid bfrange source interval")
                    low, high = int.from_bytes(first, "big"), int.from_bytes(last, "big")
                    span = high - low + 1
                    if span > MAX_MAPPINGS or len(mappings) + span > MAX_MAPPINGS:
                        raise CMapSyntaxError("bfrange expansion limit exceeded")
                    if index < len(body) and body[index].kind == "lbracket":
                        index += 1
                        destinations: list[str] = []
                        while index < len(body) and body[index].kind != "rbracket":
                            destinations.append(_decode_unicode(take_hex()))
                            if len(destinations) > span:
                                raise CMapSyntaxError("too many bfrange array destinations")
                        take("rbracket")
                        if len(destinations) != span:
                            raise CMapSyntaxError("bfrange array length does not match source range")
                        for offset, text in enumerate(destinations):
                            add_mapping((low + offset).to_bytes(len(first), "big"), text)
                    else:
                        destination = take_hex()
                        _decode_unicode(destination)
                        destination_value = int.from_bytes(destination, "big")
                        destination_limit = (1 << (8 * len(destination))) - 1
                        if destination_value + span - 1 > destination_limit:
                            raise CMapSyntaxError("bfrange destination increment overflows its UTF-16BE string")
                        for offset in range(span):
                            value = destination_value + offset
                            encoded = value.to_bytes(len(destination), "big")
                            text = _decode_unicode(encoded)
                            add_mapping((low + offset).to_bytes(len(first), "big"), text)
                if take("word").value != "endbfrange":
                    raise CMapSyntaxError("missing endbfrange")
            else:
                raise CMapSyntaxError(f"unsupported CMap section: {operator}")
        else:
            token = body[index]
            if token.kind == "word" and token.value == "usecmap":
                raise CMapSyntaxError("usecmap inheritance is not supported")
            # Prolog dictionary metadata and PostScript setup are not interpreted.
            if token.kind in {"name", "word"}:
                index += 1
            else:
                raise CMapSyntaxError(f"unexpected token in CMap body: {token.kind}")

    if not code_spaces:
        raise CMapSyntaxError("CMap has no codespace ranges")
    for i, (low_a, high_a) in enumerate(code_spaces):
        for low_b, high_b in code_spaces[i + 1:]:
            if len(low_a) == len(low_b):
                overlaps = not (high_a < low_b or high_b < low_a)
            else:
                short_low, short_high, long_low, long_high = (
                    (low_a, high_a, low_b, high_b)
                    if len(low_a) < len(low_b)
                    else (low_b, high_b, low_a, high_a)
                )
                suffix_bits = 8 * (len(long_low) - len(short_low))
                long_prefix_low = int.from_bytes(long_low, "big") >> suffix_bits
                long_prefix_high = int.from_bytes(long_high, "big") >> suffix_bits
                short_start = int.from_bytes(short_low, "big")
                short_end = int.from_bytes(short_high, "big")
                overlaps = not (long_prefix_high < short_start or short_end < long_prefix_low)
            if overlaps:
                raise CMapSyntaxError("overlapping or prefix-ambiguous codespace ranges")
    for code in mappings:
        if not any(len(code) == len(low) and low <= code <= high
                   for low, high in code_spaces):
            raise CMapSyntaxError("mapping source is outside all codespace ranges")

    return {
        "mapping_count": len(mappings),
        "codespace_ranges": [
            {"low": low.hex().upper(), "high": high.hex().upper()}
            for low, high in code_spaces
        ],
        "section_counts": section_counts,
        "mappings": {code.hex().upper(): text for code, text in mappings.items()},
        "validated": True,
        "read_only": True,
    }
