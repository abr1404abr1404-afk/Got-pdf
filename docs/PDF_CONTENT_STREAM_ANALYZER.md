# PDF content-stream text operator analysis

**Status:** read-only prototype; not enabled as a PDF editing path.

## Purpose

A PDF page's visible text is represented by content-stream operators and font
resources, not by an editable paragraph object. The first safe step toward any
in-place editor is to locate text-showing operators without confusing literal
strings, comments, arrays, dictionaries, or binary image data with operators.

The module `pdf_content_stream.py` provides a bounded syntax scanner. It records
byte offsets for text objects and text-state/showing operators such as `Tf`,
`Tm`, `Td`, `Tc`, `Tw`, `Tz`, `TL`, `Tr`, `Ts`, `Tj`, `TJ`, `'`,
and `"`. String operands remain byte ranges into the original stream; they are
not guessed to be Unicode text.

## Deliberate limits

- Read-only: no PDF object, stream, resource dictionary, or file is changed.
- Inline images (`BI … ID … EI`) are rejected before their binary payload can be
  mistaken for operators.
- Unterminated strings, malformed arrays/dictionaries, unbalanced `BT`/`ET`,
  invalid operands for known text operators, and excessive input sizes fail closed.
- The scanner does not resolve page `/Contents` arrays or resource inheritance;
  callers must provide one already-decoded content byte sequence.
- It does not decode font encodings, glyph IDs, `/ToUnicode` CMaps, Type 0/CID
  fonts, or Arabic shaping and bidirectional order.
- It does not calculate the resulting visual position. That requires the full
  graphics state and text state, including the current transformation matrix,
  text matrix and line matrix, font metrics, character/word spacing, horizontal
  scaling, leading, rise, render mode, and text clipping behavior.
- A valid lexical result is not proof that an operation is safe to rewrite.

## Why this is not yet an editor

Changing a string in `Tj` or `TJ` without resolving the exact font program,
encoding, glyph widths, and text-state effects can shift subsequent glyphs or
change extraction behavior. Even a correctly tokenized operator may be nested
among marked content, clipping, transparency, and graphics-state operations.
Therefore this prototype exposes source byte ranges only and has no writer API.

## Next validation gates

1. Read a page's complete `/Contents` sequence and inherited resources without
   changing object references, including pages with multiple content streams.
2. Resolve the exact font resource and parse its encoding and `/ToUnicode`
   mapping; reject unsupported or ambiguous mappings.
3. Model text state and graphics state across operators, including `q/Q`,
   `cm`, marked content, clipping, and form XObjects.
4. Build round-trip parser fixtures for literal/hex strings, nested arrays,
   escaped strings, comments, split streams, and real-world PDFs from more than
   one producer.
5. Only then prototype a narrowly scoped writer for one explicitly supported
   text-showing form, with before/after extraction checks and rendered-page
   comparison outside the intended glyph region.

No current user-facing text replacement route calls this analyzer. Existing
isolated replacement remains subject to its separate restrictions and must not
be described as general in-place PDF paragraph editing.


## Page-level Contents sequence support (7 December 2026)

The analyzer now has a read-only PDF entry point, inspect_pdf_content_streams.
It obtains the complete page content sequence with PyMuPDF's read_contents()
method and lists each Contents xref. When the decoded individual streams
concatenate to exactly the same bytes, it also records the byte range and
SHA-256 for each original stream. If that mapping cannot be proven, the ranges
are omitted.

The parser now rejects inline images at the BI operator before consuming the
binary payload, rejects Do until Form/Image XObjects can be recursively
classified, and rejects unknown operators instead of treating them as inert.
Text string operands for the double-quote operator may be literal or
hexadecimal. The tool does not call clean_contents() or update_stream() and
exposes no writer API.

This closes only the first input-reading gate. It still does not resolve
inherited resource dictionaries, nested Form XObjects, font encodings,
ToUnicode CMaps, glyph positioning, or Arabic shaping. A parsed page is not
automatically an editable page.
