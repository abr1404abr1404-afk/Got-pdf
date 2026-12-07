"""Conservative, read-only lexer for PDF page content streams.

This module records byte ranges for text-showing operators. It deliberately does
not decode glyphs, infer Unicode, resolve fonts, or rewrite a PDF content stream.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

MAX_CONTENT_STREAM_BYTES = 8 * 1024 * 1024
MAX_CONTENT_TOKENS = 200_000
MAX_COMPOSITE_DEPTH = 32
MAX_PENDING_OPERANDS = 1_024

_WHITESPACE = b"\x00\t\n\f\r "
_DELIMITERS = b"()<>[]{}/%"
_HEX_DIGITS = b"0123456789abcdefABCDEF"
_NUMBER = re.compile(rb"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)\Z")

_TEXT_OPERATORS = frozenset({
    "Tc", "Tw", "Tz", "TL", "Tf", "Tr", "Ts",
    "Td", "TD", "Tm", "T*",
    "Tj", "TJ", "'", '"',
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
        _require_operands(operator, operands, ("number", "number", "literal_string"))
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

        if operator == "BI":
            raise UnsupportedContentStream("inline images are not supported by this analyzer")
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
