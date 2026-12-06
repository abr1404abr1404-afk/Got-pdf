# Added Text Export and Arabic Shaping — Implementation Gate

Audit date: 2026-12-06

## Verified current browser export

The browser editor stores added text in the overlay model and exports each non-empty text overlay by:

1. Rendering the text to a browser Canvas using the selected web font, weight, colour, line breaks and the browser's bidi layout.
2. Encoding that Canvas result as PNG through `textPng()`.
3. Embedding the PNG with pdf-lib and drawing it onto the output page, including the supported overlay rotation.

This preserves the visible appearance reasonably well, but the resulting added text is **raster artwork**. It is not selectable/searchable PDF text, does not preserve glyph-level font semantics, and does not support paragraph reflow. This is distinct from the backend's searchable-PDF OCR text layer and from the existing isolated-object replacement API.

## Why a direct `drawText()` substitution is unsafe

The UI offers a set of externally loaded Arabic and Latin web fonts. pdf-lib's standard Helvetica/Times/Courier fonts are not equivalent to those selected faces. Substituting a standard font would silently change appearance and metrics. Further, pdf-lib does not perform Arabic contextual shaping or Unicode bidirectional layout for arbitrary mixed RTL/LTR text. Writing Arabic code points directly with `drawText()` can therefore produce disconnected, reordered or missing glyphs.

A correct vector-text path needs all of the following, not just a PDF drawing call:

- The exact font binary used by the overlay, with a compatible embedding/subsetting path and recorded font identity.
- Unicode cmap coverage and font fallback for every code point in the line.
- HarfBuzz shaping for Arabic joining, ligatures, marks and glyph positioning.
- Unicode Bidirectional Algorithm processing for mixed Arabic/Latin/numbers/punctuation.
- A line-layout stage that measures shaped glyph advances, applies the editor's alignment and line spacing, and maps the result into PDF points.
- Correct rotation about the overlay's visual centre, not merely rotating a text baseline.
- Reopen validation with PDF.js and an independent parser, including both rendered comparison and extracted Unicode text checks.

## Safe implementation sequence

### Stage A — preserve current behavior

Keep Canvas/PNG export as the compatibility path for all overlays. Do not replace it with built-in PDF standard fonts or claim vector text.

### Stage B — font and shaping spike (isolated prototype)

Evaluate a browser-compatible HarfBuzz build and a font embedding route against a fixed fixture set. Do not add either to the production runtime until the prototype proves:
- Arabic joining and marks are correct in PDF rendering and extraction.
- Mixed RTL/LTR text and numeric runs preserve intended order.
- The exact selected face is embedded or a documented fallback is selected.
- The output reopens in PDF.js and PyMuPDF without repair warnings.
- Bundle size, memory and export latency are measured against the current Canvas path.
- Runtime and font licenses/notices are reviewed and recorded.

### Stage C — opt-in vector export for verified cases

Only after Stage B, add an explicit per-overlay export capability decision. Vector export must be limited to cases whose font, shaping, direction, metrics and rotation are all supported. Unsupported overlays must continue through the existing raster path without changing their visible output. The decision must be observable in diagnostics and covered by tests.

### Stage D — native editing of source paragraphs

This remains a separate, later milestone. It requires reconstructing source text runs, font mappings, clipping, text matrices, reading order and paragraph boundaries. Added-overlay vector export does not constitute original-PDF paragraph editing.

## Acceptance tests before enabling vector export

- PDF.js rendering comparison against the existing Canvas output, with documented tolerances.
- PyMuPDF extraction contains the expected Unicode text in logical reading order.
- Arabic joining, diacritics, ligatures, mixed-direction runs, punctuation and numerals.
- Multiple lines, alignment modes, font weights, font fallback and missing glyph behavior.
- 0/90/180/270 degree overlay rotations with centre and bounds checks.
- Search and text selection after reopening the exported PDF.
- No regression to the existing raster path for unsupported fonts or scripts.
- Repeated export and open/save cycles do not shift geometry or lose text.

## Current decision

**No new shaping engine or font dependency is added in this change.** The current raster path remains the reliable compatibility behavior while the vector-text prototype is evaluated independently. The next implementation milestone is the isolated shaping/font prototype plus a reproducible Arabic/mixed-script fixture set; it is not a blind change to the production writer.


## Reproducible logical-text fixture corpus

The first isolated-prototype prerequisite is now checked into
[`tests/fixtures/arabic-shaping-cases.json`](../tests/fixtures/arabic-shaping-cases.json).
It contains stable cases for Arabic joining, combining marks, lam-alef forms,
mixed Arabic/Latin runs, both digit systems, paired punctuation, multiline
layout, long-line wrapping, and font fallback. The accompanying
`tests/test_arabic_shaping_fixtures.py` checks manifest integrity, unique case
IDs, exact logical-text preservation, and feature coverage.

**Scope limit:** these tests validate only the fixture data. They do not test
glyph shaping, visual correctness, PDF font embedding, text extraction, or
vector export. Those require a renderer/writer prototype and independent
PDF reopen checks; passing this manifest test must not be described as passing
the Arabic shaping milestone.


## Isolated writer spike: PyMuPDF Story

A test-only prototype now evaluates the existing PyMuPDF dependency's
HTML/Story writer path through `Page.insert_htmlbox()`. It uses the CI-installed
Noto Naskh Arabic font via a local font archive and the fixed fixture corpus.
The prototype is isolated in `tests/test_arabic_shaping_prototype.py`; it is
not imported by application code and does not change browser export.

The prototype checks four independent properties:

1. Each fixture can be laid out into a PDF page without a failed layout result.
2. The expected Noto Naskh font appears in each page's embedded-font inventory.
3. Reopened PDF text extraction is compared with the fixture's normalized
   logical Unicode text, and any mismatch remains an explicit blocking gate.
4. The generated PDF reopens and rasterizes with the expected page count.

This is a deliberately narrow feasibility probe, not production approval.
It does not yet compare rendered glyph shapes against the browser Canvas
baseline, measure bundle/memory/export latency, validate all available UI
fonts or weights, or cover rotated overlays and fallback fonts. A passing
prototype is evidence for this one PyMuPDF/Story/font combination only; it
does not enable vector export and does not establish source-paragraph editing.
The browser Canvas/PNG route remains the production compatibility path.


### Prototype finding: visual shaping is not enough

A local run of the prototype produced rendered pages and embedded the Noto
Naskh font, but the extracted text did **not** preserve the original logical
Unicode sequence consistently. Examples included Arabic presentation-form
characters, unexpected glyph-code values around lam-alef forms, and reordered
or split mixed-direction runs. The test therefore records and explicitly
expects this known extraction gap rather than treating it as a passing vector
text milestone. It now classifies the observed extraction defects (Arabic
presentation-form output, non-whitespace control-code artifacts, and logical
Unicode mismatch) and asserts that joining, diacritics, and lam-alef fixtures
remain affected. This makes the blocker specific rather than allowing an
unrelated whitespace-only mismatch to satisfy the gate.

This is a substantive blocker: a PDF that looks shaped but cannot reliably
round-trip its logical Unicode text is not acceptable as searchable/selectable
vector text. The Story route remains an experimental renderer candidate only.
The next investigation must establish a correct glyph-to-Unicode mapping /
ToUnicode strategy or use a writer that preserves logical text, then validate
the same reopened-PDF fixtures. No production export switch is approved.


## Independent reference-writer probe: LibreOffice

A second isolated experiment now exports the same fixed corpus through
LibreOffice Writer (DOCX to PDF), then reopens the PDF with PyMuPDF to check
page count, font use, rasterization, and logical Unicode extraction. The test
lives in `tests/test_arabic_shaping_libreoffice_probe.py` and is test-only.
LibreOffice is already present in the CI validation image for document
conversion, but this probe does not add it to the product runtime or select it
as the production PDF overlay writer.

The experiment answers a narrower question: can a mature shaping/layout
pipeline produce a PDF text layer whose Unicode mapping round-trips correctly
for the same Arabic/mixed-script cases? Even a passing result is only a
reference point; it does not justify adopting LibreOffice as a heavyweight
runtime dependency, and it does not replace PDF.js rendering, search/selection,
latency, memory, or licensing evaluation.


### LibreOffice probe finding

The first CI run of the LibreOffice probe produced a PDF and rendered all fixture
pages, but PyMuPDF text extraction diverged from the expected logical strings
in seven of the nine cases. The observed gaps include combining-mark duplication
or reordering, split/reordered mixed Arabic-Latin and numeric runs, and altered
multiline reading order. The test now characterizes those known mismatches
instead of failing the entire CI suite or incorrectly treating the writer as
Unicode-safe.

This result is specifically a **PyMuPDF extraction comparison**. It does not
by itself prove that the PDF's ToUnicode CMaps are invalid: a separate extractor
such as PDF.js or Poppler must be compared before attributing the defect to the
writer rather than extraction-order reconstruction. LibreOffice is therefore
not accepted as a production writer; the next probe should compare at least two
independent PDF text extractors and inspect the generated PDF's font/CMap data.


The CI-only reference probe also invokes Poppler's `pdftotext` (installed as
a system test utility, not a Python or product runtime dependency) on each
generated page. Its per-fixture mismatch summary is reported separately from
PyMuPDF so we can distinguish writer-level mapping problems from one
extractor's reading-order reconstruction. Neither extractor's output is assumed
to be authoritative without agreement and visual checks.


### Latest Poppler result and next diagnostic

On CI head `8b8012a41ad427a1dd6d801ce50c4f1d296915ac`, Poppler's
`pdftotext` output differed from the expected logical text in **all nine
fixtures**. This is a stronger warning than the earlier PyMuPDF-only result,
but it still does not prove that the PDF's ToUnicode maps are invalid: the
fixture comparison also includes bidi ordering, whitespace, and line-break
normalization, and neither extractor is a specification oracle.

The follow-up test change records, for every fixture, the expected text and
both PyMuPDF and Poppler extracted strings alongside separate match flags.
The next investigation is to compare these outputs with PDF.js text extraction
and inspect the actual font dictionaries/ToUnicode CMaps before deciding
whether the defect is in the writer, the extractors, or the fixture's reading
order. Until that investigation passes, neither LibreOffice nor PyMuPDF Story
is approved as a production vector-text writer.
