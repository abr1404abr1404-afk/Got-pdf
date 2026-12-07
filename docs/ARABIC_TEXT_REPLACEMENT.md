# Arabic PDF Text Editing — Validation Gate

## Current status

The native EditCore/PDFium editor is available again as an experimental client-side editor for existing PDF paragraphs. It can open source PDFs, expose eligible paragraphs for editing, and export modified PDF bytes. This is genuine source-content editing, not an overlay.

Arabic and RTL support are the product's primary acceptance target. It must not be described as broadly verified until the browser round-trip suite passes and the wider Arabic regression matrix is complete. Scanned pages, unsupported encodings, unsupported font programs, and non-editable PDF structures can still remain read-only.

The separate Alfalqi-owned PyMuPDF text-replacement path remains disabled for Arabic. Its earlier visual-shaping experiment produced unreliable Unicode extraction for some ligatures and must not be used as a substitute for native source-text editing.

## Required browser round-trip

The CI browser test generates a searchable five-paragraph RTL PDF with an embedded Noto Sans Arabic font. The fixture covers ordinary Arabic, combining diacritics, mixed Arabic/Latin text, Arabic-Indic and Latin digits, and punctuation. It opens the document in the real PDFium/WASM engine, edits an existing source paragraph, exports the PDF, reopens it, and verifies editable paragraph reconstruction plus preservation of Arabic/Latin content, digits, and diacritics in text extraction.

The fixture also exercises PDF text extraction where RTL glyph runs may be returned in visual order; assertions check Unicode content and mark preservation without incorrectly assuming that every extractor returns logical reading order. This remains a regression baseline, not proof of support for every Arabic PDF. Keep it in CI and continue expanding it with additional font programs and encodings.

## Full Arabic release criteria

1. Correct visual joining and shaping for beginning, middle, end, and isolated letter forms.
2. Correct RTL paragraph order and mixed Arabic/Latin/numeral ordering.
3. Correct Unicode extraction and PDF text search after saving and reopening.
4. Correct handling of diacritics, punctuation, Arabic-Indic digits, Latin digits, and common ligatures.
5. Preservation of neighboring text, images, vector objects, annotations, links, and page geometry.
6. A supported Arabic font is embedded when substitution is required, and its license is reviewed.
7. No clipping or silent overflow; reject unsafe edits instead of silently changing size or layout.
8. Regression coverage for multiple Arabic font families, subsets, encodings, rotations, and mixed-direction paragraphs.
9. The original input bytes remain unchanged; export creates a separate output file.

## Safe current behavior

Only paragraphs that the engine marks editable may be changed. Unsupported or ambiguous content must remain untouched. Users should retain the original PDF until the exported document has been reopened and checked. The editor remains client-side; PDFs are not sent to the Alfalqi API by this workflow.
