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
- The page-level inspector reads the concatenated `/Contents` sequence and
  inventories page-visible font resources. It maps individual stream offsets
  only when their decoded bytes can be matched unambiguously in that sequence.
  It does not recursively inspect Form XObjects or independently prove inherited
  resource provenance.
- It reports font resource names, base-font identifiers, encoding labels, and
  whether a `/ToUnicode` entry exists. It does not validate or decode that map,
  decode glyph IDs, resolve Type 0/CID character codes, or perform Arabic
  shaping and bidirectional ordering.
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

1. Resolve inherited resource dictionaries explicitly and recursively classify
   Form XObjects, including nested forms and image Xobjects.
2. Parse font encodings and `/ToUnicode` mappings, validate their coverage, and
   reject unsupported or ambiguous glyph-to-Unicode mappings.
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


## Page-level Contents and font inventory (7 December 2026)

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

The page inspector also lists the font resources exposed by PyMuPDF for each
page, including resource name, base-font name, encoding label, and whether a
ToUnicode entry is present. This is an inventory only: it does not validate the
mapping, decode glyphs, or prove the provenance of inherited resource entries.

The remaining gates are explicit inherited-resource resolution, recursive Form
XObject analysis, font encoding and ToUnicode decoding, glyph positioning, and
Arabic shaping. A parsed page is not automatically an editable page.


## ToUnicode CMap parser prototype (7 December 2026)

The separate `pdf_cmap.py` module parses a deliberately small, read-only
subset of ToUnicode CMaps: codespace ranges, `bfchar`, and `bfrange`
(including explicit destination arrays). It validates source-code lengths,
codespace membership, duplicate mappings, UTF-16BE destinations, range
expansion limits, and overlapping codespace intervals. Unsupported
`usecmap` inheritance and unimplemented mapping sections fail closed.

The parser is wired into page font-resource inspection and the active-font
coverage diagnostic described below. It does not resolve font encodings,
Type 0 descendant fonts, inherited resources, or CMap inheritance. Coverage
is limited to text strings associated with a tracked Tf resource and does not
prove that every visible glyph on a page has a correct Unicode mapping. A
validated CMap therefore does not establish that a PDF text object can safely
be edited or that extracted text will match the visual glyphs.


## Read-only font-map validation integration (7 December 2026)

The page font inventory now follows an indirect `/ToUnicode` reference when
PyMuPDF exposes it as a normal xref reference, reads the decoded stream, and
passes it to the bounded CMap subset parser. The report records a status such
as `validated_subset`, `invalid_or_unsupported`, `stream_unreadable`, or
`absent`, plus a compact summary of validated counts and code-space ranges.
It deliberately does not copy the full mapping table into page reports.

This remains metadata validation and source-code coverage, not glyph
decoding. The analyzer associates supported text-showing byte strings with
the tracked font resource from Tf and counts codes covered or missing from
the validated ToUnicode map. It does not interpret Encoding/Differences or
CIDToGIDMap, or resolve inherited/Type 0 descendant font semantics. The
`glyph_mapping_decoded` field therefore remains false, and no editor route
uses the result.


## Active-font ToUnicode coverage trace (7 December 2026)

The content scanner now records the font resource name established by Tf on each subsequent text-showing operator. A read-only coverage pass decodes PDF literal/hex string syntax to source bytes (not Unicode), segments those bytes only against the validated CMap codespace ranges, and counts distinct source codes found in the ToUnicode mapping versus codes absent from it. It reports unsegmentable bytes and text-showing operations for which no validated map can be associated. q and Q invalidate the active-font attribution until a new Tf, because graphics-state save/restore can restore text-state parameters.

This is strictly a coverage diagnostic. It does not decode the page's glyphs, interpret simple-font Encoding/Differences or Type 0 descendant/CID semantics, validate CIDToGIDMap, inspect Form XObjects, or account for every PDF text-state and graphics-state interaction. A mapped source code is not proof that the displayed glyph is correct. glyph_mapping_decoded remains false and no editing path consumes this report.
