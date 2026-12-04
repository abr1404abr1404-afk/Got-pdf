# PDF-to-Word quality diagnostics

The PDF-to-DOCX endpoint returns the converted DOCX and a set of response headers with approximate quality indicators.

## Indicators

- **Text coverage**: percentage of extractable source PDF word tokens that also appear in the DOCX.
- **Text precision**: percentage of DOCX word tokens that also appear in the extractable source PDF.
- **Matched/source/output words**: token counts used for those percentages.
- **Structure counts**: DOCX paragraphs, tables and inline images, plus PDF image occurrences.

Text comparison uses Unicode NFKC normalization, case folding and token matching. This is intended as a warning signal, not a proof of semantic correctness or visual fidelity. Reordered text, ligatures, OCR differences, headers/footers, repeated words, Arabic shaping and complex columns can affect the scores.

## Scanned documents

If the PDF contains no extractable text, the response reports `no_extractable_source_text` and omits coverage/precision. Image counts are diagnostic only: they do not establish that every scanned page was preserved or that OCR was performed.

## Limits and privacy

The analyzer follows the converter's 20-page limit and stops source text analysis above 1.5 million extracted characters. It does not retain a copy of the source or output. The frontend displays the indicators after conversion, and users should inspect the resulting DOCX before relying on it.

## API response headers

- `X-Conversion-Analysis`
- `X-Conversion-Source-Words`, `X-Conversion-Output-Words`, `X-Conversion-Matched-Words`
- `X-Conversion-Text-Coverage`, `X-Conversion-Text-Precision` (only when measurable)
- `X-Conversion-Source-Images`, `X-Conversion-Output-Images`
- `X-Conversion-Output-Tables`, `X-Conversion-Output-Paragraphs`

These headers are exposed through CORS for the GitHub Pages frontend.


## Real Arabic benchmark — 27 November 2026

A repeatable CI test used page 1 of a 16-page public Dubai Government legal PDF. The tested page is 612 × 792 pt. These measurements describe this page only, not general accuracy across all PDFs.

| Route | Text coverage | Text precision | CER against PDF text | LibreOffice page count | Structure |
|---|---:|---:|---:|---:|---|
| Current formatted route (pdf2docx) | 98.65% | 99.32% | 35.89% | 6 | 45 paragraphs, 2 tables |
| Native-text, same-baseline merged candidate | 100.00% | 100.00% | 9.17% | 1 | 28 paragraphs, 0 tables |
| Native word-box grouping candidate | 87.84% | 78.31% | 23.64% | Not selected | 29 paragraphs |
| Scanned-page OCR reconstruction | Not measurable against native text-token coverage | Not measurable | 24.28% | Not yet round-trip measured | 35 paragraphs |

### What improved

- Merging same-baseline native PDF text fragments reduced the experimental output from 72 paragraphs to 28 without losing source word tokens on this page.
- The candidate rendered through LibreOffice to exactly one page, with page width and height matching the source exactly (0.00% size error).
- The OCR-to-Word generator now accepts original page dimensions and applies them to Word sections. A unit test verifies the page size and zero margins.
- CI now checks the candidate's one-page round-trip, exact physical page dimensions, and 100% token coverage.

### Why the candidate is not yet the production default

The source page contains table-like structures. The current converter preserved two Word tables, while the experimental native reconstruction currently produces ordinary paragraphs and no tables. The candidate therefore wins on text order and page count for this fixture but loses a structural feature that matters. It must not silently replace the current route for documents containing tables, images, multiple columns, or complex layouts.

The production route remains unchanged for selectable-text PDFs until a structure-aware hybrid is validated across multiple Arabic and bilingual fixtures. LibreOffice is a repeatable layout diagnostic, not a substitute for Microsoft Word or a visual pixel-level fidelity assessment.


## Experimental simple-page route (opt-in)

A conservative native-text reconstruction path is available behind the backend environment variable `PDF_DOCX_NATIVE_SIMPLE_PAGES=true`. It is **disabled by default**. It is considered only when every page has selectable native text, one detected column, no embedded raster images, and table detection succeeds with no tables. If any page fails a check or table detection is unavailable, the request falls back to the existing `pdf2docx` converter. The route merges same-baseline text fragments while keeping detected columns and regions separate, and preserves source page dimensions.

This gate is intentionally conservative. It is not yet approved as the default production route: the real benchmark still contains table-like structures, and the current evidence is not broad enough to establish general visual fidelity. CI unit tests cover the merge and the table/image/multi-column rejection guards; a broader multi-document benchmark and pixel-level visual comparison are still required before enabling the flag in the hosted service.


## Multi-layout and visual diagnostics

CI now runs `tests/e2e/layout_matrix.py` in addition to the public Arabic legal-PDF benchmark. The matrix creates controlled one-page PDFs for four distinct structures: simple text, ruled table, two columns, and embedded image with caption. Each case is sent through the real formatted-conversion API, the returned DOCX is inspected for editable paragraphs/tables/images, and LibreOffice round-trips it to PDF.

For one-page round-trips, the test rasterizes source and output at the same nominal scale and records normalized mean absolute pixel error plus the percentage of pixels within 24 grayscale levels. If page counts differ, visual comparison is marked not comparable rather than forcing a misleading score. When raster dimensions differ, the output is resized to source dimensions for diagnostic comparison; this is not SSIM and is not proof of layout equivalence. The matrix is synthetic and isolates layout classes; it complements, rather than replaces, the real Arabic source PDF. Its measurements must not be presented as Microsoft Word rendering fidelity.

The native simple-page route remains opt-in and disabled by default. The matrix currently evaluates the public API's production route; the results are used to identify layout regressions before any route-selection policy is widened.

## Live Arabic export rerun — 4 December 2026

The completed real-browser and Python/API workflows exercised the export paths on a public 16-page Arabic legal PDF and a separate scanned Arabic page. The results below are diagnostics for these fixtures only.

| Path / fixture | Text coverage | Text precision | Reading-sequence CER | Reading order | Result |
|---|---:|---:|---:|---|---|
| Full 16-page native-hybrid experiment | 100.00% | 100.00% | 1.39% | Preserved | Passed experimental gate |
| Formatted one-page Arabic legal PDF candidate | 100.00% | 100.00% | 9.17% | Preserved; 94.93% order similarity | Quality warning |
| Scanned-page OCR-to-DOCX | Not independently measurable from source text layer | Not independently measurable | 19.99% against paired PDF text reference | Not preserved | Quality warning |

The 16-page experiment produced 16 output pages, 5,243 matched words, and 422 paragraphs. This is a promising result for this selectable-text fixture, not proof of general layout fidelity or a reason to enable the experimental route globally.

The formatted one-page candidate produced 28 RTL paragraphs and no tables or inline images. Its 9.17% reading-sequence CER remains a warning despite full token coverage and precision. The scanned-page OCR route produced 27 RTL paragraphs and 1,245 Arabic characters, but its reading order failed the acceptance check. A successful HTTP conversion or a downloadable DOCX must not be presented as an accuracy pass.

### Same-file comparison: validated candidate versus current default

The latest repeat on the same one-page legal PDF confirms why the earlier successful result is useful, but should not be applied indiscriminately:

| Route on the one-page legal fixture | Engine | Coverage | Precision | Reading-sequence CER | Order similarity | Output structure |
|---|---|---:|---:|---:|---:|---|
| Current production default | `pdf2docx` | 98.65% | 99.32% | 39.61% | 73.90% | 6 pages, 2 Word tables |
| Explicit native-hybrid experiment | `native-hybrid-layout` | 100.00% | 100.00% | 9.17% | 94.93% | 1 page, 28 paragraphs, 0 Word tables |

The native-hybrid route is clearly better for text sequence and page count on this fixture, but it loses the source's table-like structure. The production default was therefore deliberately returned to `pdf2docx` by default; this was a structure-preservation decision, not evidence that the earlier native-hybrid result was invalid. The 16-page, table-free native-hybrid fixture separately achieved 1.39% CER and preserved all 16 pages.

**How to use the earlier success:** keep native-hybrid as a separately measured candidate and select it only when a page-level structure check can prove that no meaningful table, image, or column structure is lost. Keep `pdf2docx` as the safe fallback when structure is present or uncertain. Do not enable `PDF_DOCX_HYBRID_NATIVE_PAGES` globally based on text CER alone.

The synthetic layout matrix also completed:
- Text-only: one output page; 98.64% of pixels within 24 grayscale levels.
- Ruled table: one output page and one Word table; 97.73% pixel agreement by the same diagnostic.
- Two-column layout: parallel columns, heading outside columns, and empty gutter checks passed; 91.34% pixel agreement.
- Embedded image with caption: one inline image; 97.54% pixel agreement.
- OCR-mixed layout: 97.36% pixel agreement.

Pixel agreement is a resized raster diagnostic, not SSIM and not a claim of equivalence in Microsoft Word. The synthetic matrix complements but does not replace testing on varied real documents.

**Engineering decision:** keep the existing conservative production route for general documents. Keep native-hybrid reconstruction gated/opt-in, and retain an explicit quality warning for scanned OCR-to-Word until reading order and text accuracy improve on a larger ground-truth corpus. Do not describe scanned handwriting or OCR-based DOCX as faithful/accurate solely because conversion completed.

Evidence on the current PR head: workflow run `47413307018` (Python/API, responsive UI and PDF/Word checks) and `47413306488` (real-browser OCR and export checks), commit `3f062938`.
