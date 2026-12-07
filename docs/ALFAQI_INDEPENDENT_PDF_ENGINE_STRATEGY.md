# Alfalqi PDF — Independent PDF Engine and Product Strategy

## Product direction

Alfalqi is **not a BentoPDF fork and does not adopt the BentoPDF application or deployment architecture**. The isolated, pinned EditCore snapshot is used by the experimental native PDF text editor, with local modifications and AGPL provenance documented in `THIRD_PARTY_NOTICES.md`. It is not the application's general viewer or deployment architecture. The native editor is an experimental backend for genuine imported-paragraph edits; Arabic/RTL support is gated by real save/reopen/search tests. We study mature PDF products to identify solved problems and proven approaches, then select independent components or implement Alfalqi-owned modules behind stable interfaces.

The goal is not to reproduce another application's interface. The goal is a stronger Arabic-first PDF workspace with a maintainable, replaceable engine stack.

## What we learn from other products

BentoPDF's public releases demonstrate useful product capabilities worth evaluating: direct text editing, object manipulation, page cut/copy/paste/replace, large-document workflows, OCR with layout/table/reading-order output, compression, and archival/conformance tools. These are capability references; the isolated EditCore snapshot is the explicitly documented exception used by the experimental native editor, not a wholesale BentoPDF adoption.

## Recommended independent architecture

| Layer | Candidate / current component | Alfalqi responsibility | Decision |
|---|---|---|---|
| Viewer and text selection | Existing PDF.js | Rendering, text layer, selection, search, thumbnails, navigation | Keep; upgrade only after regression tests |
| PDF structure and export | Existing pdf-lib | Generate pages, add text/images, forms, merge/split, serialization | Keep; do not expect it to edit arbitrary existing page text |
| Structural transformation | qpdf (Apache-2.0) | Inspect PDF objects, linearize, encrypt/decrypt where permitted, content-preserving transformations and page/object operations | Evaluate as an independent optional engine; not a renderer or text editor |
| Rendering / low-level engine | PDFium (BSD-style core; bundled dependencies have their own notices) | Benchmark rendering, text extraction/character boxes, annotations and low-level PDF operations | Build a small independent adapter and compare with PDF.js before adoption |
| Interactive object layer | Konva.js (MIT) or a small native SVG/DOM layer | Move, resize, rotate, group, snap and select Alfalqi-added text, images, stamps, signatures and shapes | Prototype Konva; this is an overlay editor, not original-PDF-text editing |
| Fonts and glyph metrics | Fontkit (@pdf-lib/fontkit) | Font inspection, metrics and embedding for generated content | Evaluate; pair with a real shaping engine for Arabic |
| Arabic shaping and bidi | HarfBuzz + Unicode Bidirectional Algorithm implementation | Correct glyph shaping, joining, ligatures, mixed RTL/LTR runs and line breaking | Required foundation for reliable Arabic editing; benchmark WASM builds and licenses |
| OCR and document understanding | Existing Tesseract/PyMuPDF pipeline; evaluate PaddleOCR or other layout-aware OCR only against a test set | Searchable PDFs, word boxes, reading order, tables and form-field suggestions | Improve existing pipeline first; add models only when measured quality improves |
| Image processing | Existing OpenCV.js / Canvas | Crop, deskew, denoise, threshold, rotate and image enhancement | Keep and measure |
| Document validation | PDF.js + independent parser; qpdf checks | Reopen exported files, validate structure, compare rendering and text | Add automated round-trip tests |

### Important boundaries

- **PDF.js is a viewer/parser**, not a full content editor. Its text layer is useful for selection and coordinates, not a safe source of editable PDF paragraphs by itself.
- **pdf-lib cannot remove or edit arbitrary existing page text**; its own documentation distinguishes form-field editing from plain page text. Keep it for creation, overlays, forms and page operations.
- **Konva moves objects in Alfalqi's overlay model**. It does not change original PDF text operators. Never label overlay movement as native text editing.
- **qpdf is a structural transformer**, not a renderer, OCR engine or semantic page-content editor.
- **PDFium is an engine, not a ready-made word-processor-like PDF editor**. An Alfalqi-owned editing layer is still needed.
- **MuPDF.js is a possible separate benchmark**, not a default dependency: its current distribution is AGPL/commercial and its exact capabilities, package terms and browser performance must be evaluated. Do not introduce it just because another product uses it.

## Current adapter milestone

The Alfalqi-owned canonical model has two read-only inspection paths: the PyMuPDF server inspection endpoint and a browser-side PDF.js text-run adapter. Separately, the experimental EditCore/PDFium editor is the current native source-paragraph editing path. The PDF.js bridge uses the existing viewer runtime and converts its text matrices through an unrotated, scale-1 viewport into the model's CropBox-local coordinate system. Both inspection paths preserve page rotation separately and use deterministic document/page identities.

A high-level read-only inspection entry point now composes the PyMuPDF snapshot adapter with the paragraph model (`pdf_text_inspection.py`). It returns the canonical snapshot and page-filterable paragraph records in one result, with integration coverage for source-byte immutability, source hashing, paragraph grouping, and column separation. This Alfalqi inspection API is read-only and does not rewrite PDF content. It is not the EditCore native editor.\n\nThis is not yet a live multi-engine editor: the browser adapter is an explicit inspection API and is not automatically run during file opening; a conservative in-memory text reconciliation primitive now exists in `document_reconciliation.py`. A typed, bounded transaction journal with undo/redo now exists for Alfalqi-created objects in `document_operations.py`. A session facade (`pdf_editor_session.py`) now composes read-only PDF inspection with that journal and exposes add/move/resize/rotate/delete plus undo/redo for Alfalqi-owned overlay objects. Its integration tests verify that imported text remains read-only, page bounds are enforced, and branching after undo clears redo. The facade is in-memory only and does not export or rewrite PDF bytes. It caps retained history and validates rotated object extents against page bounds. It is not yet wired to the browser UI or PDF writer. Automatic cross-engine snapshot assembly and all source-content writers remain outstanding. Text-run bounds are approximations and must not be treated as glyph-accurate editing geometry. All imported objects remain read-only.\n\nA renderer-neutral overlay preview contract now exists in `pdf_overlay_render_plan.py`. It converts only Alfalqi-owned overlay objects into deterministic page-local draw commands, sorts by z-order, records the object rotation origin, keeps page rotation separate, validates a narrow style schema, and excludes imported source objects. This is a preview plan only: it does not rasterize or serialize a PDF and does not depend on the vendored EditCore. A guarded read-only API endpoint (`POST /api/pdf/document/overlay-preview`) now accepts a PDF plus a bounded operation transaction and returns the plan for one page; integration tests verify Arabic overlay output and rejection of edits targeting imported objects.

## Alfalqi-owned text editing system

Build a modular editing pipeline instead of importing another application's editor:

1. Parse page text into positioned glyph/character runs with font, size, transform, color and writing-direction metadata.
2. Group runs into words, lines, paragraphs and columns using geometry and reading-order heuristics.
3. Detect editability and confidence. Mark complex/unsupported constructs as read-only instead of silently damaging them.
4. Edit through a DOM-based rich-text surface aligned to page coordinates; use Konva only for object selection/transforms if the prototype proves useful.
5. Shape text with HarfBuzz and bidi processing; resolve font fallback and embedding through a dedicated font service.
6. Rebuild only the affected content region where feasible, preserving unrelated objects, clipping, transparency, links and annotations.
7. Export to a new PDF buffer, reopen with independent parsers, compare rendered pages, and retain the original until the user accepts the result.

The first milestone should be reliable movement/resize/rotate of added objects. Native editing of existing paragraphs is a later milestone because it requires reconstruction of font metrics, glyph mapping, text matrices, clipping, reading order and line wrapping.

## User-facing capabilities to prioritize

### Foundation
- Smooth zoom, fit modes, page thumbnails, page labels, bookmarks and outline navigation.
- Multi-page selection with cut/copy/paste/duplicate/replace/reorder.
- Undo/redo with a unified command history.
- Reliable autosave/recovery and non-destructive export.

### Editing and markup
- Select, move, resize, rotate, align, distribute, group and lock added objects.
- Text boxes with Arabic shaping, font controls, color, line spacing and RTL/LTR direction.
- Comments, highlights, underline, strikeout, freehand drawing, stamps and signatures.
- Forms: create, fill, validate and flatten, with clear separation from ordinary page text.
- Redaction workflow that removes underlying content, not just paints a black rectangle.

### Document intelligence
- OCR with word-level coordinates, confidence, reading order and table detection.
- Searchable PDF output and correction of OCR text before export.
- Compare two PDF versions and highlight visual/text differences.
- Batch processing, page-range rules, file-size-aware splitting and ZIP output.
- Compression profiles with a preview of quality/size tradeoffs.
- Accessibility checks and PDF/A validation as later, independently tested modules.

## Delivery plan

1. Inventory actual frontend/backend dependencies, versions, CDN imports, WASM assets and licenses.
2. Add a repeatable test corpus: Arabic, mixed RTL/LTR, embedded/subset fonts, scans, forms, tables, columns, rotated text, annotations and large PDFs.
3. Benchmark current PDF.js/pdf-lib/PyMuPDF against PDFium and qpdf on rendering fidelity, text geometry, memory, speed and output integrity.
4. Prototype the overlay object model and command history without touching original page content.
5. Add font/shaping proof-of-concept for Arabic before promising rich-text editing.
6. Design the Alfalqi-owned native text editing adapter behind a feature flag.
7. Add automated round-trip, visual-diff, search/copy/print and browser tests.
8. Release gradually; preserve existing workflows and keep unsupported constructs read-only.

## Licensing policy

The current project direction remains AGPL-3.0-only for this open development phase. That is a project-level choice, not a reason to adopt BentoPDF. Each independent dependency keeps its own license and notices. PDFium's core license does not automatically cover every bundled third-party library; WASM builds and transitive dependencies must be inventoried. qpdf is Apache-2.0. Konva is MIT. PDF.js is Apache-2.0. Verify the exact version, package, build flags, bundled assets and notices before shipping.

A future change to Alfalqi's project license cannot relicense third-party dependencies. Any future alternative or commercial distribution must be reviewed component by component.

## References

- PDF.js architecture and viewer layers: https://mozilla.github.io/pdf.js/getting_started/
- pdf-lib capabilities and limitations: https://github.com/Hopding/pdf-lib
- PDFium source and license: https://github.com/PDFium/PDFium
- qpdf capabilities and Apache-2.0 license: https://qpdf.sourceforge.io/
- Konva interaction, transforms and canvas model: https://konvajs.org/docs/overview.html
- MuPDF.js API and licensing: https://mupdfjs.readthedocs.io/en/latest/faq/index.html
- BentoPDF releases (capability research only): https://github.com/alam00000/bentopdf/releases

This document is an engineering direction, not a completed dependency audit or a claim that these candidates have already been added to the application.
