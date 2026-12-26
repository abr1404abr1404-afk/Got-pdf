# Arabic Glyph-to-PDF Mapping Spike

Status: **read-only research utility; not enabled in the editor or production engine manager**.

## Purpose

The native Arabic editing path needs to map the glyph IDs produced by HarfBuzz back to character codes already representable by the source PDF font. A PDF Type 0 font can involve at least three separate mappings:

1. PDF character code to CID, via an Encoding CMap or `Identity-H` / `Identity-V`.
2. CID to embedded-font glyph ID, via `CIDToGIDMap` or an explicitly declared identity map.
3. PDF character code to Unicode, via `ToUnicode`, for search, copy and extraction.

`pdf_glyph_mapping.py` implements a bounded, read-only correlation of those maps. It returns one of `candidate_code_resolved`, `ambiguous`, `unmapped`, `missing_or_conflicting_tounicode`, or `unsupported_input` for each shaped glyph. It handles explicit `cidchar` / `cidrange` and `bfchar` / `bfrange` mappings through the existing bounded CMap readers, plus explicitly selected `Identity-H` / `Identity-V` and identity CID-to-GID mappings. The low-level function requires explicit identity flags; its PDF-reading wrapper applies the PDF default CID-to-GID identity only after verifying a `/CIDFontType2` descendant.

Example use:

```python
result = map_harfbuzz_glyphs_to_pdf_codes(
    shaped_glyphs,
    encoding_identity=True,  # only when the inspected PDF says Identity-H/V
    cid_to_gid_identity=True,  # only when inspected font metadata permits it
    to_unicode_cmap=decoded_tounicode_stream,
)
```

For a real PDF font object, `inspect_pdf_font_mapping_for_glyphs(pdf_bytes, font_xref, shaped_glyphs)` reads supported streams from the selected Type 0 font and returns the same diagnostic. It rejects unsupported descendant-font types and unknown mapping forms.

Before comparing source-font HarfBuzz GIDs with `CIDToGIDMap`, use `inspect_pdf_font_face_compatibility(pdf_bytes, font_xref, harfbuzz_font_bytes, glyph_ids)`. It extracts the embedded program with PyMuPDF, reports exact SHA-256 byte identity and font metadata, and for static TrueType fonts compares decomposed outlines plus horizontal advances. This detects subset-font GID reordering without assuming that matching family names or glyph counts imply matching GIDs. A unique outline result provides a candidate source-GID-to-embedded-GID correspondence; duplicate outlines and unsupported font formats fail closed. It does not establish text-code/Unicode mapping or authorize writing.

The combined `inspect_pdf_mapping_for_shaped_glyphs(...)` applies that verification and GID remapping before reading the PDF CMaps. Use this instead of comparing source HarfBuzz GIDs directly whenever the PDF may contain a subset font. Font mismatch or ambiguous outline correspondence blocks the mapping stage.

The mapping flags must come from inspection of the actual font resources. The low-level function never infers an absent CID map as identity; the PDF wrapper follows the PDF default only for a verified CIDFontType2 font. It does not write PDF content, create missing codes, prove glyph placement, verify bidi/cluster serialization, or validate logical Unicode after saving. `candidate_mapping_complete` means only that every supplied glyph has one candidate existing code with a ToUnicode mapping; it is explicitly **not** an editing-ready or round-trip result.

## Integration observation

A local one-page Arabic PDF was generated with an embedded Noto Naskh Arabic font, `Identity-H`, and a CIDFontType2 identity mapping. HarfBuzz shaped `مرحبا بالعالم` into 13 glyph records; all 13 found unique candidate PDF codes. Yet PyMuPDF extracted presentation-form characters in reverse visual order (`ﻡﻝﺍﻉ...`) rather than the original logical Unicode sequence. This proves that code-number correspondence alone is insufficient. The writer must still preserve or construct correct logical `ToUnicode` behavior and serialization order, then pass save/reopen tests with independent extractors.

This is a diagnostic result for that locally generated sample, not a claim about every PDF reader or font. The PDFium/EditCore writer remains outside the Arabic production gate.

### Isolated PDFium charcode-and-position writer probe

`tests/test_pdfium_arabic_charcode_spike.py` now exercises PDFium's experimental `FPDFText_SetCharcodes` and `FPDFText_SetPositions` on a generated Noto Naskh Arabic text object. It resolves all 13 HarfBuzz glyphs through the embedded font, writes existing PDF character codes, supplies cumulative RTL positions from HarfBuzz advances, saves, and reopens the output. The prototype is test-only and is not connected to the adapter, manager, or UI.

Recorded local result: the output reopened with one page and unchanged page geometry; all 1,297 changed rendered pixels were within the selected text object's original bounds. Text extraction was not consistent across readers: PyMuPDF returned presentation forms in reversed visual sequence, PDFium returned `مرحبا بالعالم` (with a nonbreaking space), and Poppler returned reordered presentation forms. This fails the logical-Unicode gate despite the PDFium result and localized rendering change. The experiment also does not yet compare the edited rendering with a trusted shaping reference or validate glyph offsets, mixed bidi, marks, multiple spans, overlap, fonts with subset GID remapping, or other PDF viewers.

The setter signatures and semantics were checked against PDFium's [public `fpdf_edit.h`](https://pdfium.googlesource.com/pdfium/+/main/public/fpdf_edit.h) and its [SetPositions embedder tests](https://pdfium.googlesource.com/pdfium/+/master/fpdfsdk/fpdf_edit_embeddertest.cpp). PDFium explicitly marks these setter APIs experimental; the existence of an API and one passing save/reopen test is not production approval.

## Safety and test gate

- CMap streams are bounded to 4 MiB; glyph lists to 4096; expanded map entries to 100,000.
- Conflicting duplicate mappings, missing Unicode maps, ambiguous glyph matches, inherited `usecmap` inputs, and malformed CID-to-GID byte streams do not produce a complete candidate mapping.
- PDF bytes are never changed. `pdf_written`, `logical_text_roundtrip_verified`, and `production_ready` remain false.
- Tests cover unique and ambiguous mappings, missing maps, explicit identity mappings, `Identity-H`, a real embedded Noto Arabic font/PDF mapping integration fixture, conflicting entries, malformed streams, limits, and invalid input. The optional integration test skips cleanly when HarfBuzz or the Noto fixture font is unavailable.
- `tests/test_pdf_glyph_mapping_font_matrix.py` exercises five installed families (Noto Naskh, Noto Sans Arabic, Noto Kufi Arabic, Noto Nastaliq Urdu, and Scheherazade) against diacritic/ligature, mixed Arabic/Latin/Persian, and long-joining stress text. After routing every case through verified font identity/GID matching, all 15 source-to-embedded font comparisons passed. Only 2 of 15 font/text pairs had complete PDF-code mappings; in total, 1,826 of 4,378 shaped glyph records had candidate codes. The other records remain unmapped and are rejected rather than guessed. These are diagnostic results for PDFs generated by the local PyMuPDF fixture, not a general font compatibility score.
- The matrix's unittest passing means that each result has a verified source-to-embedded GID correspondence and remains internally consistent. It does **not** mean that all shaped glyphs have existing PDF codes, nor that round-trip or production readiness has been established.
- `tests/test_pdf_font_face_compatibility.py` additionally verifies exact font-byte identity, rejects a different Noto Arabic family, and creates a real subset with fontTools to confirm that source HarfBuzz GIDs can be matched to embedded subset glyphs by outline and advance when their GID numbering differs.

## Next required milestone

The first font-identity diagnostic now uses PyMuPDF extraction and outline/advance matching for static TrueType subsets, and the combined read-only path remaps verified GIDs before CMap lookup. A narrow PDFium writer probe can write codes and advances and preserve the rest of a synthetic page, but independent extractors disagree on the saved text. Remaining unmapped codes cannot be repaired by a read-only analyzer: a writer must either reuse valid source codes with exact `ToUnicode` behavior or deliberately create a safe new encoding and ToUnicode mapping in the PDF. Next, compare this PDFium output with a trusted visual shaping reference, establish whether/how to correct ToUnicode without damaging source resources, and expand to marks, clusters, mixed bidi, and subset fonts. Do not enable the capability or change user-facing claims until font identity, visual fidelity, Unicode round-trip across independent extractors, and untouched-object integrity pass for the Arabic corpus in `tests/fixtures/arabic-shaping-cases.json`.
