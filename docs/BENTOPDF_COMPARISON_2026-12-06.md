# Alfalqi PDF vs BentoPDF — capability comparison

**Assessment date:** 6 December 2026  
**Alfalqi branch assessed:** `feature/bentopdf-editor-engine-plan`, including the editor-engine planning work and the quarter-turn geometry tests in this branch.  
**Comparator:** BentoPDF public product and documentation, including release notes for v2.8.8.  
**Method:** Public product documentation and release notes were compared with repository source, tests, and CI. This is a capability/architecture comparison, not a timed performance benchmark or a legal audit.

## Executive summary

Alfalqi PDF and BentoPDF are not at the same stage in the specific area of native PDF text editing.

- **BentoPDF currently leads in breadth of ready-to-use browser PDF utilities**: its public tools reference lists 130+ tools across editing, conversion, organization, optimization, and security.
- **BentoPDF also publicly announced actual in-place paragraph text editing in v2.8.8**, including live reflow, styling, RTL/LTR controls, find/replace, and object manipulation. This is materially beyond Alfalqi's current overlay editing and document-model groundwork.
- **Alfalqi's differentiating strength is its existing Arabic/document-intelligence workflow**: hybrid OCR routing, OCR review/correction, searchable PDF, PDF-to-Word, document/table extraction, and backend processing paths. Availability of optional workers still depends on deployment configuration.
- **The current Alfalqi branch is an engineering foundation, not a finished replacement for BentoPDF's editor.** It adds a normalized document model, conservative reconciliation, snapshot validation, operation transactions, and round-trip tests for user-added rotated overlays. It does not yet edit imported PDF text in place or reflow paragraphs.

The correct conclusion is not “Alfalqi is better” or “BentoPDF is better” in every dimension: BentoPDF is ahead as a broad, mature browser PDF toolbox and native text editor; Alfalqi has a stronger existing emphasis on Arabic OCR/document conversion workflows and is building a more explicit backend-aware document-operation architecture.

## Capability matrix

| Area | Alfalqi PDF (verified in repository) | BentoPDF (publicly documented) | Assessment |
|---|---|---|---|
| PDF viewing and page navigation | PDF.js viewer, zoom, thumbnails, search and page operations | PDF Editor plus extensive page tools | Both cover core workflows; BentoPDF offers a larger catalog |
| Add text/images/annotations | Existing text/image overlays, signatures, marks, shapes and annotations | PDF Editor supports annotations, highlights, comments, shapes and images | Both support added content; added overlays are not equivalent to editing original text |
| Move/resize/rotate user-added objects | Existing overlays support geometry and rotation; this branch adds transaction/model safeguards and quarter-turn tests | v2.8.8 release notes describe align, distribute, rotate, flip, duplicate and z-order controls | Both document object manipulation; test parity and edge cases still need direct measurement |
| Edit original PDF text | Limited isolated-object backend operations; Arabic replacement uses rendered artwork plus an invisible Unicode layer; no general paragraph reflow | v2.8.8 release notes announce in-place paragraph editing, live reflow, font matching, styling, RTL/LTR, find/replace and spell-check | **BentoPDF leads clearly** on the publicly announced native text-editing feature |
| Arabic OCR | Tesseract and optional PaddleOCR/other worker adapters, Arabic review/correction and quality benchmarks | OCR/searchable PDF is listed; offline OCR requires self-hosted worker, language data and text-layer fonts | **Alfalqi has more explicit Arabic OCR orchestration in this repository**; quality must be judged on the same corpus |
| Searchable PDF | Backend route adds OCR text layer after user review | OCR PDF is listed among browser tools | Both advertise searchable PDF; privacy/data path differs |
| PDF to Word | Existing PDF-to-DOCX conversion and Arabic real-document CI validation | PDF-to-Word is listed in tools reference | Both offer it; output fidelity needs a shared benchmark corpus |
| Tables and document extraction | OCR/table detection, layout analysis, DOCX/XLSX export and assistant extraction routes | PDF-to-CSV/Excel, table extraction, Markdown/JSON/AI-preparation tools listed | Different breadth; Alfalqi has explicit Arabic table/OCR review flow, BentoPDF lists more export targets |
| Page/file utilities | Merge/split/rotate/reorder and a range of conversion/security utilities already exist | 130+ tools listed, including extensive format conversion, page organization, metadata, attachments and repair | BentoPDF leads in breadth of catalog |
| Processing location | Hybrid: some browser-local operations, while OCR/conversion/inspection APIs send a user-approved copy to configured backend | Public docs state processing occurs locally in browser using WebAssembly and files do not leave device | BentoPDF has a simpler local-only privacy proposition; Alfalqi must explain which actions are local vs server-side |
| Architecture in this branch | Shared snapshot model, source fingerprints, reconciliation, strict snapshot codec, operation transactions, read-only imported objects and engine planner | Public release/docs describe a browser-based toolset and editor capabilities | Alfalqi's current branch has a deliberate document-model/transaction foundation, but it is not yet feature parity |
| Deployment | Static web app plus optional FastAPI/worker services; actual service availability depends on deployment | Browser app and self-hosted Docker build are documented | Different operational models; compare real deployed configurations, not repository claims alone |

## What the current Alfalqi development actually adds

The current branch adds engineering foundations around the existing product:

1. **Canonical document model:** stable object identifiers, page geometry, source fingerprinting, revisions and provenance.
2. **Read-only source inspection:** PyMuPDF and PDF.js adapters describe imported text, images, paths, annotations, widgets and links without pretending that every imported object is editable.
3. **Conservative reconciliation:** matches browser snapshots to backend inspection results and rejects ambiguous matches.
4. **Strict snapshot validation:** size/count limits, schema checks, provenance checks and source binding.
5. **Operation transactions:** add/move/resize/rotate/delete for Alfalqi-created objects, with revision checks and bounded undo/redo history.
6. **Rotation safety:** geometry checks, page-rotation guards, export safeguards and PDF.js/PyMuPDF round-trip tests for a rotated user-added image.
7. **Engine planning:** records capability/engine choices without claiming that every candidate engine is installed or used at runtime.

These are useful foundations, but they are not yet a complete general-purpose editor. In particular, the imported PDF content remains read-only in the new model, and the added text overlay export path is raster artwork rather than native selectable vector text.

## What is still missing before claiming parity

- A safe PDF writer for supported imported text runs and paragraphs, including font mapping, glyph shaping, bidi, clipping, transparency, and overlap handling.
- True Arabic paragraph editing with correct shaping, line breaking, mixed RTL/LTR runs, diacritics and live reflow.
- A persistent object graph that survives save/reopen and reconciles safely after edits.
- A broad fixture suite covering rotated/cropped pages, mixed page sizes, embedded fonts, scanned pages, forms, annotations, transparency and malformed PDFs.
- A shared quality benchmark for output visual similarity, text extraction, Arabic CER/WER, file size, and runtime.
- A privacy-by-operation UI that clearly distinguishes local processing from backend upload and explains consent before transfer.
- Reproducible browser dependencies and pinned/checksummed CDN assets.

## Recommended next priorities

1. Keep imported PDF objects read-only until the writer can prove safe output on a representative fixture suite.
2. Extend rotation round-trip tests from one image and one angle to 0/90/180/270 degrees, multiple object aspect ratios, mixed page sizes, and cropped/rotated pages.
3. Benchmark Alfalqi and BentoPDF on the same Arabic and English PDFs for rendering fidelity, text extraction, OCR CER/WER, Word conversion, file size and latency. Do not infer speed from architecture descriptions.
4. Deliver native editing in small, testable stages: isolated simple Latin spans first, then Arabic shaping/bidi, then paragraph reflow only after the writer passes the fixture suite.
5. Preserve Alfalqi's Arabic OCR and document-conversion workflows while modularizing the large browser entry point.
6. Publish a clear capability table in the UI so “overlay”, “replace isolated text”, and “native paragraph editing” are never presented as the same feature.

## Sources

- BentoPDF official tools reference: https://www.bentopdf.com/docs/tools
- BentoPDF getting started and privacy/self-hosting overview: https://www.bentopdf.com/docs/getting-started
- BentoPDF v2.8.8 release notes announcing text editing and object controls: https://github.com/alam00000/bentopdf/releases
- BentoPDF licensing page: https://www.bentopdf.com/licensing
- Alfalqi repository capability inventory: `docs/ENGINE_CAPABILITY_INVENTORY.md`
- Alfalqi engine strategy: `docs/ALFAQI_INDEPENDENT_PDF_ENGINE_STRATEGY.md`

**Important:** BentoPDF claims are attributed to its current public docs/release notes. Alfalqi claims are limited to code and tests in the assessed branch. No BentoPDF code was copied, forked, or used as an implementation dependency.


## Round-trip verification expansion — 6 December 2026

The browser/PDF.js and independent PyMuPDF round-trip fixture has been expanded from a single 90-degree case to four actual PDF pages at 0, 90, 180, and 270 degrees. Each page uses the same asymmetric image with distinct red and blue corner markers. The checks verify page count, page dimensions, rotated image bounds, centre preservation, and marker orientation after reopening and rasterizing the saved PDF. This is an automated synthetic-fixture test; it does not yet cover arbitrary angles, mixed page sizes, CropBox offsets, pre-rotated source pages, or preservation of arbitrary original document content.

The existing `buildPdf` path already copies source pages into a new PDF buffer and draws supported user-added image/text/annotation overlays into that output. Text overlays are rasterized to PNG; this is not native selectable text. This round-trip suite validates image placement geometry and orientation only, not all overlay types or full document fidelity. Imported source objects remain read-only in the new document model.
