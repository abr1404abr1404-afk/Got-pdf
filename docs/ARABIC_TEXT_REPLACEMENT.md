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


## Arabic font library

The native editor now exposes 20 Arabic font families in its font selector:

- **Naskh / book text:** Amiri, Noto Naskh Arabic, Scheherazade New, Lateef, Markazi Text, Harmattan
- **Kufi / geometric:** Noto Kufi Arabic, Reem Kufi, Kufam
- **Ruqaa / calligraphic:** Aref Ruqaa, Mirza
- **Contemporary / UI:** Noto Sans Arabic, IBM Plex Sans Arabic, Cairo, Mada, Readex Pro, Tajawal, Vazirmatn, El Messiri, Rubik

Six broadly useful families (Noto Naskh Arabic, Noto Sans Arabic, Noto Kufi Arabic, Amiri, IBM Plex Sans Arabic, and Scheherazade New) are fetched when the editor starts. Other families are fetched only when selected. The font files are served from the corresponding directories in the Google Fonts repository and are licensed under the SIL Open Font License (OFL); the catalog and file names are maintained in `ARABIC_FONT_LIBRARY` in `vendor/bentopdf-editcore/editcore/app.js`.

The catalog requires an internet connection the first time a font is loaded. If a font cannot be fetched, the editor reports the failure and does not silently claim that the selected font was applied. The editor still uses embedded source-font data from the PDF when PDFium can extract it.

**Important distinction:** this library provides available font families and fallback/substitution fonts. It does not guarantee that the original font name can be inferred from every PDF, nor does it recreate a missing proprietary font exactly. The PDF's embedded font program and character mapping remain the primary evidence for the source typeface. A replacement font can change line breaks, widths, and visual appearance, so the exported PDF must be checked after substitution.

The font catalogue is not a substitute for Arabic shaping and bidirectional-layout support. A font may contain Arabic glyphs while the PDF text engine still lacks the shaping, positioning, or encoding information required by a particular document.


## Arabic font catalogue

The editor exposes 44 Arabic-script font families from Google Fonts. The catalogue is grouped in the native font selector and loads each TTF on demand, with a small core set preloaded. The additional families include Almarai, Alexandria, Alkalami, Amiri Quran, Badeen Display, Baloo Bhaijaan 2, Beiruti, Blaka, Changa, Fustat, Gulzar, Jomhuria, Katibeh, Lalezar, Lemonada, Marhey, Noto Nastaliq Urdu, Rakkas, Ruwudu, Zain, Qahiri, Vibes, Parastoo, and Playpen Sans Arabic.

The family names in the selector are candidates for substitution and fallback, not proof that a source PDF's embedded font has been identified. The actual embedded font program and character coverage remain authoritative. Some families target Urdu or decorative display use and may not cover every Arabic diacritic or glyph. Variable-font loading in the browser does not by itself prove PDFium embedding/export compatibility; validate individual families through real edit/export/reopen tests before relying on them for production documents. First-time font downloads require an internet connection.
