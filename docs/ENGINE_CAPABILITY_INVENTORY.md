# Alfalqi PDF — Verified Capability & Engine Inventory

> Audit date: 2026-12-06  
> Audited baseline: `main` at `b2010158a101a15aa118710011853473cdc4c16e`  
> Scope: source-level inspection of the browser entry point, Python API, worker services, requirements, tests, and CI. This is not a runtime SBOM and does not claim that optional remote workers are deployed or reachable.

## 1. Executive findings

Alfalqi already has a substantial browser editor and a multi-engine document/OCR backend. The next step is **not** to replace it or add a pile of PDF libraries. The missing architectural piece is a general document-editing orchestration layer that can coordinate specialized engines against one logical document while preserving a single transaction history and a validated output.

Verified findings:

- The browser entry point is a large monolithic `index.html` (about 696 KB; 4,830 lines in the audited revision).
- Browser PDF viewing and text extraction use PDF.js 3.11.174 from CDN; PDF generation and edits use pdf-lib 1.17.1.
- Browser OCR dynamically loads Tesseract.js 5.1.1. OpenCV.js is dynamically loaded from the floating `4.x` URL for scan detection/cropping. JSZip 3.10.1 is dynamically loaded for ZIP packaging. ZXing code is embedded in the HTML as a text/plain module.
- The Python API is FastAPI and directly imports PyMuPDF, OpenCV, NumPy, pytesseract and Pillow. OCR routing and worker adapters are already separate modules.
- OCR has more than one recognition path (Tesseract, local/remote PaddleOCR, optional EasyOCR/Surya workers, PaddleOCR-VL, and the Muharaf line-segmentation worker). Their availability depends on deployment configuration; repository presence is not proof that a worker is running.
- There are 21 FastAPI routes in `main.py` in the audited revision, including object inspection/editing, image operations, redaction, compression, OCR, searchable PDF, conversion, and comparison.
- No `package.json`, npm lockfile, or browser dependency lockfile exists in the default-branch tree. CDN versions and external worker URLs therefore need a reproducible asset/version policy.
- The source has an Arabic replacement path, but the documented implementation renders visible Arabic as raster artwork and adds an invisible Unicode layer. This is not native editable Arabic text and does not provide paragraph reflow.

## 2. Browser-side inventory

| Component | Verified source/version | Current responsibility | Status / limitation |
|---|---|---|---|
| PDF.js | CDN `pdf.min.js` and worker `3.11.174` | Load/render pages, text extraction/search, page viewports and thumbnails | Current viewer foundation; not a native PDF content editor |
| pdf-lib | CDN `1.17.1` | Save/export, add overlays and drawing content, manipulate forms and document structures used by the editor | Keep for its supported operations; does not rewrite arbitrary original text runs as a word processor |
| Tesseract.js | Dynamically loaded `5.1.1` | Browser OCR and word/line recognition | Local fallback path; recognition quality depends on language data, page profile and browser resources |
| OpenCV.js | Dynamically loaded from `https://docs.opencv.org/4.x/opencv.js` | Scan-edge detection, perspective correction and image processing | URL is floating rather than pinned; pin and checksum a tested build before relying on deterministic behavior |
| JSZip | Dynamically loaded `3.10.1` | ZIP packaging | Optional utility, not a PDF engine |
| ZXing | Inline `zxmod` block | Barcode/QR-related decoding capability | Embedded code; provenance/license should be recorded separately |
| DOM/CSS/Canvas | Native browser APIs | Page overlays, image/text objects, annotations, scanning UI and touch interactions | Existing behavior must be preserved during modularization |
| IndexedDB | Browser API in `index.html` | Local PDF version snapshots/history and recovery-related state | Local browser storage; not a server-side document transaction store |
| Viewer upgrade | `viewer-upgrade.js` | Page navigation dock, page count and zoom controls | Separate small module |
| Experience toolbar | `experience-toolbar.js` | Organizes existing actions into responsive tabs | Separate small module |

### Verified browser capabilities

- Render and navigate PDF pages, zoom, thumbnails, page search and local version comparison.
- Add/edit text overlays and images; place signatures, marks, shapes and annotation tools.
- Reorder/remove pages, rotate pages under the current restrictions, and insert images as PDF pages.
- Review and correct OCR output, export recognized content, and create searchable PDFs through the backend route.
- Fill supported PDF form fields and export with pdf-lib.
- Local PDF history and comparison are implemented in the browser.
- The UI uses a hybrid toolbar and dedicated mobile interaction tests. Mobile touch/scroll behavior is a release constraint.

### Browser gaps to address

- The main editor remains embedded in a single very large HTML file; feature boundaries and independent module tests are difficult.
- There is no verified common object/document model shared by browser editing and backend PDF transformations.
- Browser CDN assets are not all pinned reproducibly (notably OpenCV `4.x`), and there is no JS lockfile or build manifest.
- Overlay movement is not the same as modifying original PDF text operators.
- No verified browser-native paragraph reflow engine is present.

## 3. Python API and PDF operation inventory

### Direct runtime requirements

From `requirements.txt` and `requirements-free.txt`:

- FastAPI `0.115.12`, Uvicorn `>=0.30,<1`, python-multipart `>=0.0.9`
- Pillow `>=10.3`, NumPy `>=1.26,<2`, OpenCV headless `>=4.10,<5`
- pytesseract `>=0.3.13`, PyMuPDF `>=1.28.0`
- httpx `>=0.27,<1`, python-docx `>=1.1,<2`, openpyxl `>=3.1,<4`
- pdf2docx `>=0.5.8,<0.6`
- Full `requirements.txt` additionally declares PaddlePaddle `3.2.0` and PaddleOCR `>=3.3,<4`; these are absent from `requirements-free.txt`.

Important: PyMuPDF is declared with a lower bound but no upper bound in these requirement files. CI currently installs it with `<2`. The production resolution must be frozen and checked against the deployed image before a release or license/SBOM claim.

### PDF and document modules

| Module | Verified responsibility |
|---|---|
| `pdf_image_tools.py` | Image listing/editing, page object inspection, isolated text and vector operations |
| `pdf_tools.py` | PyMuPDF-based PDF compression |
| `pdf_batch.py` | Bounded multi-file compression and ZIP report |
| `pdf_compare.py` | Text, geometry and rendered-page comparison |
| `pdf_security.py` | Password-authenticated PDF unlocking with permission checks |
| `redaction.py` | Permanent redaction pipeline |
| `searchable_pdf.py` | Adds OCR text layer to PDF |
| `pdf_to_docx.py` | Native-text/OCR-aware PDF-to-DOCX conversion |
| `document_layout.py` | Layout and table-region analysis |
| `text_style.py` | Text style analysis |
| `image_cleanup.py` | Text-removal preview and image reconstruction helpers |
| `office_conversion.py` | Office conversion response and output validation helpers |
| `document_export.py` | DOCX/XLSX creation |

### Verified API routes

The audited `main.py` declares these 21 routes:

- `GET /api/health`
- `POST /api/convert/office-to-pdf`
- `POST /api/pdf/searchable`
- `POST /api/pdf/unlock`
- `POST /api/convert/pdf-to-docx`
- `POST /api/pdf/objects/inspect`
- `POST /api/pdf/objects/edit`
- `POST /api/pdf/images/list`
- `POST /api/pdf/images/edit`
- `POST /api/pdf/redact`
- `POST /api/compress/pdf`
- `POST /api/compress/pdf/batch`
- `POST /api/export/docx`
- `POST /api/export/xlsx`
- `POST /api/assistant/chat`
- `POST /api/assistant/extract`
- `POST /api/image/text-cleanup/preview`
- `POST /api/document/parse`
- `POST /api/ocr/image`
- `POST /api/ocr/pdf`
- `POST /api/pdf/compare`

The route list is a source inventory, not an availability/SLA guarantee for deployed services.

## 4. Existing object editing: precise current boundary

The object inspection documentation and implementation establish the following bounded operations:

- Inspect text spans, embedded raster images, vector drawings and annotations with page-relative normalized coordinates.
- Delete selected isolated text spans through a guarded redaction path.
- Replace an isolated Latin text span under strict width/font/overlap restrictions.
- Replace an isolated Arabic span through visible RAQM-rendered raster artwork plus an invisible Unicode text layer. This is a compatibility bridge, **not native editable Arabic text**; diacritics are not fully preserved in the searchable layer and visual styling is approximate.
- Move, scale, recolor and restyle only supported isolated simple vector paths (not arbitrary grouped/complex paths).
- Move, resize, rotate and enhance supported isolated embedded raster image occurrences.
- Reject stale selections, overlaps and unsupported cases conservatively; return a new PDF instead of overwriting the input.

The inspection IDs are request-local and must be refreshed after transformations. This is not yet a persistent semantic object graph. The object inspection documentation should be kept synchronized with the implementation as these operations evolve.

## 5. Browser added-text export boundary

The browser's current `buildPdf()` writer renders added text overlays through `textPng()` to PNG before embedding them with pdf-lib. This preserves the selected browser font and bidi-rendered appearance, but the overlay is raster artwork rather than selectable/searchable PDF text. It is not native paragraph editing. Do not replace it with pdf-lib standard fonts as a shortcut: the UI offers multiple web fonts and Arabic requires shaping plus bidi processing.

The implementation gate, staged prototype plan and acceptance tests are documented in [Added Text Export and Arabic Shaping](./ADDED_TEXT_EXPORT_AND_ARABIC_SHAPING.md). No new shaping engine or font dependency is approved until rendering, extraction, performance and license checks pass.

## 6. OCR and document-intelligence inventory

| Component | Role | Deployment status |
|---|---|---|
| Tesseract / pytesseract | Baseline local recognition | Direct dependency; system executable and traineddata are deployment assets |
| PaddleOCR | Optional local recognition | Full requirements only; heavy dependency, explicit opt-in |
| PaddleOCR remote adapter | Optional remote recognition | Requires configured URL/credentials and reachable worker |
| EasyOCR worker | Optional recognition service | Dedicated worker files and benchmark workflow exist |
| Surya worker | Optional recognition candidate | Dedicated Docker/requirements/workflow exist; model and weight terms need separate review |
| PaddleOCR-VL | Document parsing / visual-language OCR client and worker | Optional configured service |
| Muharaf worker | Experimental line segmentation/detection | Separate service, tests and container workflow |
| OCR routing/quality/fusion | Page profiling, engine selection, quality retry and region fusion | Existing reusable orchestration, scoped to OCR rather than all PDF edits |

Relevant modules include `ocr_engine_selection.py`, `ocr_routing.py`, `ocr_quality.py`, `ocr_region_fusion.py`, `optional_ocr_workers.py`, and `paddle_vl_client.py`.

Do not assume that every optional worker is active in production. Verify each deployment's environment variables, container image, health endpoint, model availability and credentials.

## 6. Existing quality infrastructure

The repository already has:

- Python unit/API tests for PDF operations, OCR routing, OCR quality, redaction, comparison, compression, image editing, searchable PDF, document layout and conversion.
- Arabic OCR fixtures and benchmark scripts, including real-PDF and layout-matrix workflows.
- Frontend static validation in `scripts/check_frontend.mjs`.
- Browser/device emulation tests and mobile editor interaction tests.
- CI workflows for Python checks, OCR workers, frontend static checks, device emulation and optional live OCR benchmarks.

Before adding a new engine, record the baseline workflow status and run the focused test suite on the same fixtures. A passing syntax check alone is not sufficient.

## 7. Major architectural gaps

1. **No general PDF engine orchestrator.** Existing OCR routing selects OCR engines, but there is no equivalent cross-engine planner for render, inspect, transform, reconstruct, validate and export.
2. **No shared semantic document IR.** Browser state, PyMuPDF object inspection and OCR line/word structures are separate representations. Their coordinate spaces and identities are not yet governed by one versioned contract.
3. **No persistent object identity.** Inspection IDs are request-local; a multi-step edit needs stable identities plus content fingerprints and stale-object detection.
4. **No unified transaction/command history across engines.** Local browser history and backend operations are not a single undo/redo journal.
5. **Native paragraph editing is incomplete.** Existing isolated text replacement does not provide arbitrary paragraph selection, line wrapping, column reflow, font substitution management or robust preservation of complex PDF operators.
6. **Arabic replacement remains a special-case raster/text-layer technique.** It is not a full native glyph-level editor with exact Unicode, font, shaping, search and reflow guarantees.
7. **Dependency reproducibility is incomplete.** Browser CDN dependencies, WASM assets, OCR model weights, external executables and worker images need a single resolved inventory and checksums.
8. **License inventory is source-level only.** Transitive dependencies, OS packages, model weights, fonts and deployed binaries still need a generated SBOM and per-asset review.
9. **Documentation drift exists.** Some older object-editing documentation describes a narrower first milestone than the later Arabic replacement implementation. Code, tests and documentation need one authoritative capability matrix.

## 8. Target architecture: one logical document, multiple specialized engines

The requirement is not that every engine rewrite the PDF bytes in sequence. That would risk dropping objects or invalidating offsets, annotations, forms and metadata. Instead, the Alfalqi coordinator must own a logical document session and route each operation to the engine that has the required capability.

### Core components

1. **Document Session & Immutable Source** — retain original bytes, file fingerprint, encryption state, page geometry and revision IDs.
2. **Canonical Document IR** — normalized pages, text runs/glyphs, images, vector paths, annotations, form fields, metadata, coordinate-space identifiers, provenance and confidence.
3. **Capability Registry** — each adapter declares supported input types, operations, script/language coverage, limitations, version, license and resource requirements.
4. **Operation Planner (DAG)** — plans dependencies and execution order per operation/page/region; supports multiple engines in one transaction and avoids unnecessary full-document rewrites.
5. **Engine Adapters** — isolate PDF.js, pdf-lib, PyMuPDF, OCR workers and future qpdf/PDFium/MuPDF/HarfBuzz components behind Alfalqi-owned contracts.
6. **Command Journal** — records semantic operations, before/after state, engine provenance, undo data and conflict checks.
7. **Reconstruction & Commit** — materializes only the required changes into a new PDF buffer, preserving untouched objects where feasible.
8. **Independent Validation Gate** — reopen output with an independent parser, verify text extraction/search, page count, geometry, forms/annotations, render comparison and integrity before accepting the transaction.

### Engine-routing principles

- Route by operation and content, not by brand or by a fixed "all engines must run" sequence.
- Several engines may participate in one file transaction when their capabilities are complementary.
- Keep the canonical document model authoritative; engines exchange normalized results, not undocumented mutable state.
- Do not pass one engine's output blindly to the next. Every byte-level transformation must declare what it preserves and what it may rewrite.
- Use immutable snapshots and explicit intermediate artifacts; reject conflicting edits or stale object fingerprints.
- Preserve unsupported or uncertain constructs unchanged and mark them read-only rather than flattening or damaging them silently.
- Keep OCR routing as a specialized sub-planner inside the wider document operation planner.
- The final PDF is accepted only after independent structural, semantic and visual validation.

## 9. Next implementation sequence

### Step 1 — baseline verification
- Record the exact main/PR heads and current CI results.
- Run Python tests, frontend static checks and focused mobile E2E tests.
- Build a representative corpus with Arabic and mixed RTL/LTR, subset/embedded fonts, Type3 fonts, forms, annotations, transparency, rotated text, tables, columns, scans and large files.

### Step 2 — contracts before new engines
- Define versioned page/object/text-run/image/path/annotation/form schemas.
- Define coordinate transforms among PDF points, normalized page coordinates, rendered pixels and CSS pixels.
- Define stable IDs from page identity + object fingerprint + geometry, with stale-object detection.
- Define engine capability manifests and normalized result provenance.

### Step 3 — coordinator prototype
- Build a dry-run planner first: input operation -> required capabilities -> candidate adapters -> plan -> risk/warnings.
- Add a transaction executor only for existing operations initially.
- Keep output non-destructive and compare it against the original.

### Step 4 — benchmark candidate engines
- Evaluate qpdf for structural operations, PDFium for rendering/text geometry and MuPDF only under a separate licensing decision.
- Benchmark identical fixtures, not marketing claims. Compare fidelity, Unicode extraction, object preservation, latency, memory, browser bundle size and operational cost.
- Evaluate HarfBuzz with font fallback/embedding as a separate Arabic text-layout foundation.
- Do not add Konva until an isolated prototype proves value over existing DOM/SVG overlays; never treat it as original-PDF text editing.

### Step 5 — native text editing
- Build glyph/run extraction, paragraph/column grouping, Arabic shaping and bidi handling.
- Implement editability confidence and safe read-only fallback.
- Reconstruct only the affected region and validate search/copy/rendering after reopen.
- Expand from isolated text spans to lines, paragraphs and multi-column flow only as each tier passes the golden corpus.

## 10. Immediate non-goals

- Do not replace the current PDF.js/pdf-lib viewer/export path wholesale.
- Do not add qpdf, PDFium, MuPDF.js, Konva or HarfBuzz as runtime dependencies just to make the dependency list longer.
- Do not chain PDF byte transformations without an explicit preservation contract.
- Do not claim exact native Arabic editing while visible text is rasterized.
- Do not remove existing OCR workers, routes, local history or mobile behaviors before parity tests.
- Do not merge or deploy this audit-only step as a runtime release.

## 11. Acceptance criteria for the first code milestone

The first runtime milestone should be a **read-only operation planner** that can inspect a PDF and explain which existing/future adapters would be used for a requested task, why they are selected, which objects are at risk, and what validation is required. It must not modify the PDF. Its tests should cover capability selection, coordinate-space declarations, missing adapters, unsupported objects, stale fingerprints and deterministic plan output.


## 9. Canonical multi-engine document model (PR #41 implementation)

The feature branch now contains `document_model.py`, an engine-neutral, read-only data contract:

- Stable document/page/object identifiers, including deterministic object identity derived from document, page, engine source reference and source fingerprint.
- Canonical geometry in PDF points using an unrotated CropBox space with top-left origin; page rotation is kept as separate metadata so adapters must convert coordinates explicitly.
- One logical object can retain provenance references from multiple engines (for example, PyMuPDF extraction and PDF.js text-layer geometry).
- Immutable page/object/snapshot records with revision number, schema version, source SHA-256, confidence and editability flags.
- Validation for malformed identifiers, geometry, page indexes, duplicate IDs, engine provenance and confidence values.

The model contract itself does not parse, edit, or serialize PDF bytes. It is now consumed by a read-only PyMuPDF API adapter and a separate browser-side PDF.js text adapter. Both Docker images include the Python model and PyMuPDF adapter; the PDF.js bridge remains a browser asset.


## 10. First connected engine adapter

The feature branch now includes `pymupdf_adapter.py` and `POST /api/pdf/document/inspect`.

- The endpoint accepts a PDF upload, enforces the configured upload/page limits, and returns a canonical snapshot.
- The PyMuPDF adapter extracts native text spans, image placements, vector drawing bounds, annotations, form widgets and links, plus page dimensions/rotation, CropBox metadata, font attributes, text direction, and source provenance.
- Deterministic source fingerprints and object IDs let the model reconcile references from different engines.
- Input bytes are never modified; the endpoint is inspection-only and marks imported source text objects as not yet editable.
- Tests generate PDFs in memory and cover extraction, stable IDs, malformed uploads, encryption and page limits.

This is the first real parser connected to the shared model, not yet a multi-engine editing transaction. OCR regions and PDF.js cross-reference adapters remain to be added. The current PyMuPDF import marks all source objects read-only until an operation-specific writer can prove it preserves the original object semantics. Native paragraph rewriting is still not implemented.


## 11. Browser-side PDF.js text adapter (PR #41 prototype)

The feature branch adds `pdfjs-document-adapter.js`, loaded after the existing PDF.js 3.11.174 runtime.

- Exposes `window.AlFaqiPdfJsAdapter.inspect(pdfBytes, pdfjsLib)` to create a canonical-schema snapshot of positioned PDF.js text runs.
- Converts PDF.js text matrices through a scale-1, rotation-0 viewport into unrotated CropBox coordinates with a top-left origin; page rotation and original view-box coordinates remain metadata.
- Uses the same deterministic UUIDv5 document/page identity scheme as the PyMuPDF adapter, and the model's SHA-256-based object-ID construction for engine-specific source objects.
- Preserves text direction, font name/size, transform, line-end marker and PDF.js source index as provenance.
- The bridge is read-only: imported text objects have `editable=false`; geometry is explicitly marked as a text-run approximation, not a glyph-accurate editable paragraph.
- The adapter does not change the existing PDF opening/rendering path. It is invoked only when the user explicitly selects the new **فحص المحركات** toolbar action; it is never run automatically on file open.

Automated Node tests cover affine matrix composition, non-zero CropBox offsets, RTL text metadata, rotated-page metadata, read-only flags, byte immutability and invalid input. The next step is cross-engine reconciliation against PyMuPDF snapshots using text, geometry and source fingerprints before any editing writer is enabled.


## 12. Conservative cross-engine reconciliation prototype

The branch adds `document_reconciliation.py` with `reconcile_document_snapshots(primary, secondary)`.

- Requires matching source SHA-256, canonical document ID, page IDs, page count, page rotation and compatible page dimensions before comparing objects.
- Merges PDF.js provenance into a PyMuPDF text object only when normalized NFC text matches exactly and the text-run geometry is sufficiently close.
- Uses one-to-one candidate assignment and refuses near-ties, preserving ambiguous repeated words as separate records instead of guessing.
- Keeps the primary engine's geometry/text and all source objects read-only; unmatched secondary objects remain in the resulting snapshot.
- Tests cover Arabic whitespace normalization, provenance merge, duplicate-text ambiguity and different-source rejection.

The branch now exposes this primitive through an explicit `POST /api/pdf/document/reconcile` inspection endpoint. The endpoint re-reads the uploaded PDF with PyMuPDF, validates the browser snapshot against the exact SHA-256 source hash, enforces bounded multipart payload/page/object limits, accepts PDF.js text records only, and rejects records outside the supplied page geometry. Only matched PDF.js provenance is merged into the server-owned PyMuPDF snapshot; unmatched browser-only records are excluded from the API result. A hard candidate-comparison budget treats oversized duplicate-text buckets as ambiguous rather than performing unbounded quadratic work. The editor now exposes this as an explicit **فحص المحركات** toolbar action: it inspects each currently loaded source PDF in PDF.js, submits the matching source bytes and snapshot to the API, and stores the returned reconciled snapshot on the in-memory document record. It is never run automatically on file open, and results are not persisted into the PDF or recovery project. It does not merge arbitrary object kinds, perform fuzzy OCR matching, or authorize any PDF content writer.


## 8. Transactional operation model — first domain milestone

The feature branch now includes `document_operations.py`, a pure domain layer over the canonical `DocumentSnapshot`. It does not call a PDF engine and does not read or write PDF bytes.

Verified in source and unit tests:

- Typed operations: add, move, resize, rotate and delete.
- A transaction is bound to a document ID and an expected revision. Transactions are applied atomically: if any operation fails, the original snapshot and history remain unchanged.
- Revision checks reject stale transactions. Every successful commit, undo and redo creates a new monotonically increasing revision.
- The bounded in-memory journal supports undo/redo; a new commit after undo clears the redo branch.
- Operation and transaction values expose JSON-compatible `to_dict()` serialization for audit/export integration.
- Mutation is limited to objects explicitly marked as Alfalqi-created (`editable=true`, no engine source references, and metadata origin `alfalqi_user`). Imported PDF objects remain read-only even if a caller changes the editable flag while retaining source provenance or a non-user origin.
- Move preserves dimensions; add/move/resize validate positive dimensions and page clipping, including the rotated axis-aligned extent. Rotation is checked against the page before its transform is committed, while canonical bounds remain the unrotated object frame.
- The journal retains at most 100 transactions and 100 operations per transaction; callers cannot opt into an unbounded history.
- CI compiles the module, unittest discovery includes its focused suite, and both runtime Docker images package the module.

**Current boundary:** this is an in-memory domain model and testable transaction journal, not a deployed editing API or a PDF writer. The existing browser undo/redo stack remains separate and has not yet been replaced or wired to this journal. No imported text/image/vector object is made editable. No output PDF is generated by this module. The next integration step must bind the browser-created overlay model to this contract, then add a separate pdf-lib writer that creates a new output buffer and validates it through PDF.js and PyMuPDF before offering download.

### Transaction payload boundary

`DocumentOperation.from_dict()` and `OperationTransaction.from_dict()` now provide a strict JSON-compatible decoding boundary for persisted or future API-supplied transactions. Unknown/missing fields are rejected; the payload is capped at 2 MB and 100 operations; `add` payloads cannot smuggle source-engine references or claim non-user provenance. This is still a domain decoder, not a public HTTP endpoint or a PDF writer.

### Rotation of user-created overlay objects

The browser editor now supports 15-degree rotation controls for user-added text and images. Rotation is rendered on the object itself (not on the PDF page), checked against the page's rotated axis-aligned bounds, and exported through the existing pdf-lib writer using a center-preserving transform. Existing page-snapshot undo/redo includes the rotation property, so the UI does not introduce a competing history stack. Dragging and image resizing clamp or reject changes that would push a rotated object outside the visible page. Imported PDF content remains unchanged and read-only.

Verification is covered by Node geometry tests for angle normalization, rotated extents, page-bound clamping and PDF coordinate transforms, plus the existing browser/device emulation suite. The generated PDF visual round-trip still requires E2E validation before this feature should be treated as production-ready.

## 4. Native PDF text editing — capability gate (7 December 2026)

The object inspector now exposes an editability record for each extracted text
span. This is a capability hint, not a guarantee that a particular operation
will succeed; the writer must still validate the exact font, geometry, overlaps,
interactive objects, page rotation, and post-edit text preservation.

- native_pdf_text_object is currently a **candidate** for simple horizontal
  Latin spans on unrotated pages. The existing isolated writer removes only the
  selected text through a transparent/no-fill redaction path and inserts a
  selectable PDF text object. It does not paint a white rectangle over the
  page. It still does not rewrite the original text-showing operator in place,
  reproduce every PDF text matrix/character spacing/rendering mode, or reflow
  paragraphs. A candidate may still be rejected if its font cannot be reused
  or the region intersects other content.
- arabic_shaped_writer_required is deliberately not marked as a native-edit
  candidate. The current Arabic replacement path creates transparent raster
  glyph artwork plus a logical text layer; it is not an editable vector text
  run. The Story/HarfBuzz shaping prototype remains blocked until both visual
  comparison and logical Unicode extraction pass the full fixture corpus.
- Other scripts, rotated pages, mixed-direction runs, clipped text, text over
  images/vector artwork, form fields, and links require further classification
  and writer support. The editor should show a reason and refuse unsafe changes,
  rather than silently flattening or covering content.

### Target architecture

1. **Parse without flattening.** Keep the original PDF as the authoritative
   document. Build a page/object graph that retains content-stream references,
   font resources and encodings, text matrices, clipping, graphics state,
   transparency, annotations, links, forms, images and vector paths.
2. **Resolve a text run.** Map the selected visible run back to its exact
   content-stream operator(s), font resource, glyph codes, Unicode mapping,
   baseline and transformation matrix. A visual span from text extraction is
   not by itself a safe source-object identity.
3. **Choose an explicit edit strategy.** Prefer a native content-stream rewrite
   when the original font and glyph mapping can be preserved. Otherwise permit
   a tightly-scoped native PDF text-object replacement only when background
   and neighboring content are provably untouched. Never substitute an opaque
   rectangle as a generic eraser.
4. **Shape and lay out Arabic.** Use a validated shaping/bidi pipeline with
   embedded fonts, glyph positioning and Unicode mapping. Keep it disabled
   until the output is visually equivalent and reopens with correct logical
   text extraction and selection.
5. **Validate the whole PDF.** Reopen with independent parsers, compare page
   renders, check untouched text/object inventories, verify links/forms and
   font resources, and reject changes that exceed defined visual tolerances.
   Preserve the source bytes and emit a new file only after all checks pass.

**Acceptance target:** edits must remain PDF content (not a page screenshot),
retain selectable/searchable text where supported, preserve the original page
background without a covering patch, retain the closest verifiable font/style
metrics, and fail closed whenever those guarantees cannot be demonstrated.
This is a staged engineering target, not a claim that arbitrary PDF paragraphs
or all Arabic text are editable today.


### Safety gate refinement — exact font identity and overlap rejection (7 December 2026)

The candidate classifier now rejects a span unless its font can be reused
without substitution: either an exact supported PDF Base-14 face or an
extractable embedded font matching the span's font resource. Arial is not
treated as Helvetica, and bold/italic Base-14 variants are mapped separately.
If the source font cannot be extracted or matched exactly, replacement fails
closed instead of silently changing glyph metrics.

The inspector also checks each span against other text spans, raster image
bounds, vector drawing bounds, annotations, widgets and link rectangles.
Any overlap removes the native-edit candidate flag and supplies a reason in
the inspection record. This is intentionally conservative: a background shape
or composite design may make a span visually dependent on nearby content.

These checks improve preflight classification; they do not yet rewrite the
original text-showing operators in place or prove pixel-identical rendering.
The writer still validates its selected region independently, and the full
page-render comparison gate remains a prerequisite for broad paragraph editing.

### Render-integrity gate — no changes outside the selected text (7 December 2026)

Before an isolated Latin replacement, the writer now captures a bounded page
render and captures the page again after the edit. It compares every pixel
outside a small safety margin around the selected text bounds. Any difference
outside that region aborts the operation. The render is resolution-bounded to
avoid unbounded memory use, and a page too large for the configured validation
budget is rejected rather than edited without visual verification.

This is a first visual integrity guard, not a full perceptual equivalence test
inside the replacement region. The selected region still requires exact font
reuse, no detected overlap, fitting replacement metrics, and preservation of
the page's extracted text inventory. Arabic replacement remains disabled from
this native path until the shaped vector writer passes the independent Arabic
visual and Unicode gates.


## Unified editing workflow — current integration milestone

The editor inspection report still provides a read-only `edit_document` plan. A byte-level shared workflow session is now implemented in `pdf_workflow_session.py` and exposed through `/api/pdf/workflow/session/*`.

A session pins one immutable source SHA-256 and owns the current PDF bytes, a monotonic revision, optimistic-concurrency checks, a bounded operation journal, and byte-level undo/redo. The current UI routes these editor families through that same session for one opened PDF:

1. Isolated native text/vector edits use the existing guarded PyMuPDF helpers.
2. Embedded-image edits use the existing image adapter, then run OCR recovery on pages that have no native text layer; up to 500 OCR line regions per page also receive visual handwriting/decorative-style heuristics, with candidate counts and samples shown for human review.
3. Reviewed OCR text can be added as an invisible searchable layer.
4. Permanent redaction is applied to the current session PDF, followed by selective OCR recovery on image-only pages.
5. The PDFium/EditCore editor can open the current session from the main UI, and—after explicit opt-in—commits each exported native PDF back into the same revision journal. Returning to the main UI resumes that session.
6. The main overlay editor can commit a full-document export as a single shared revision after explicit confirmation. That checkpoint supports page deletion/reordering/rotation within configured page bounds, flattens added text/images/marks into the PDF, clears the local overlay stack, and uses shared PDF undo/redo to restore the previous byte revision.
7. PDF form filling can optionally commit its flattened form result into the same session; if a session is already active for that file, it commits to that revision automatically.
8. Shared undo/redo restores the exact prior PDF bytes, and successful session results are adopted back into the active PDF.js document so subsequent edits use the updated file.

A failed native object operation is reported as not applied; it is not silently converted into a raster overlay. PDFium exports must preserve page count and page geometry; browser overlay exports may change page count but every resulting page is bounds-validated. Undo/redo rebuilds the visible page list when a revision changes page count. Server operations that replace PDF bytes are blocked while unsaved browser overlays remain, so local text/images/marks cannot be silently discarded. Each operation checks the expected revision before committing, so two concurrent edits cannot overwrite each other unnoticed. Session memory and history are bounded; sessions expire after 30 minutes. The current store is process-local, so production deployment must keep a single API worker or provide sticky routing/shared session storage before horizontal scaling.

OCR output is still a searchable/selectable text layer, not a claim that scanned glyphs became native editable PDF text. Full-page OCR is deliberately skipped when native text exists. For mixed pages, the PDF OCR endpoint supports an explicit `include_image_region_ocr=true` opt-in: it extracts bounded embedded-image regions, OCRs those regions, maps their boxes into the rotated rendered-page coordinate space, and suppresses likely duplicates against native text. Image bytes, dimensions, pixels and per-document work are bounded; unsafe or oversized regions are skipped, and the report marks the result as requiring review. This is selective image-region OCR, not automatic editing of the source PDF.

The same endpoint supports `include_document_snapshot=true` as a separate opt-in. `ocr_document_adapter.py` maps OCR line boxes from rendered-image pixels into the canonical unrotated CropBox coordinate space, including quarter-turn page rotations. Snapshot identity is tied to the uploaded PDF SHA-256 and deterministic page/line identities; confidence, engine provenance, reading order, direction and normalized word boxes are retained as evidence. Imported OCR text remains read-only (`editable=false`): the adapter does not write PDF bytes or assert recognition correctness. The default OCR response remains unchanged when neither option is requested.

Overlay objects remain editable in the browser until the user chooses the shared save checkpoint; after that checkpoint they are baked into the PDF, while shared undo can restore the prior PDF revision. The separate pdf-overlay-editor.html preview remains read-only and does not write PDF bytes. The canonical PDFEditorSession overlay model is not yet the byte-level session's command source. Multi-file editing in one session is not supported; the shared session is bound to one active source PDF.
### Handwriting and decorative lettering

The visual style analyzer reports a `handwriting_candidate` hint and `decorative_or_irregular` classification. These are image heuristics, not font identification or confirmed handwriting detection. The Muharaf worker is an optional line-segmentation candidate; it is not a guarantee of accurate transcription. PaddleOCR, EasyOCR, Surya and PaddleOCR-VL are optional candidates whose availability depends on deployment configuration.

The paired five-page Muharaf handwriting benchmark recorded mean CER of 47.63% for PaddleOCR and 57.07% for EasyOCR in one repeat. This is useful evidence for candidate selection, but both error rates are too high for unattended acceptance. Handwritten and decorative text therefore remain review-required workflows. Do not claim 100% recognition or silently accept low-confidence output.

### Next implementation gates

- Replace the overlay save checkpoint with a canonical command writer so overlay add/move/resize/rotate/delete commands can be committed incrementally without flattening all editable objects at once.
- Connect the canonical PDFEditorSession model to the byte-level session so the browser overlay command journal and shared PDF journal are one source of truth.
- Validate cross-editor undo/redo for native edits, PDFium exports, images, OCR layers, redaction and overlays using real files.
- Expand real-file mixed-page OCR validation across rotated pages, multiple image regions, and difficult overlap cases while preserving bounded resource use and review-required provenance.
- Connect handwriting/decorative analysis candidates to user-reviewed editable text objects while preserving confidence, provenance and source geometry.
- Add real-file round-trip tests for native text, image edits, OCR layers, redaction, overlays, PDFium/EditCore, handwriting, decorative lettering, mixed pages, tables, forms and complex backgrounds.
## 10. Follow-up audit — browser OCR runtime (2026-12-29)

This addendum checks the current PR #87 branch after the original 2026-12-06 source inventory. It does not claim that the planned independent runtime has shipped.

### Confirmed from `index.html`

- The browser dynamically injects Tesseract.js **5.1.1** from `https://cdn.jsdelivr.net/npm/tesseract.js@5.1.1/dist/tesseract.min.js`.
- The first-run helper `prepareOcrRuntime()` requests `ara` and `eng` with `langPath: "https://tessdata.projectnaptha.com/4.0.0_best"`. The upstream `naptha/tessdata` README marks `tessdata.projectnaptha.com` as deprecated and no longer updated; the current helper still points to that legacy host.
- The helper does not pass `workerPath` or `corePath`. Upstream Tesseract.js 5.1.1 defaults to `https://cdn.jsdelivr.net/npm/tesseract.js@v5.1.1/dist/worker.min.js` for the worker and `https://cdn.jsdelivr.net/npm/tesseract.js-core@v5.1.1` for the core. The matching `tesseract.js-core` 5.1.1 package contains the LSTM variants `tesseract-core-simd-lstm.wasm.js` and `tesseract-core-lstm.wasm.js`; the loader selects one according to SIMD support. The selected JS loader then locates its matching WASM binary. Exact browser requests still need a network trace.
- The worker is created with `cacheMethod: "write"` and `cachePath: "alfalqi-ocr-v1"`. This is not a verified installation manifest: there is no per-file SHA-256 verification, no inventory check for worker/core/WASM/language files, and no proof that every required asset remains cached after a browser restart.
- `navigator.storage.persist()` is best-effort only; the code ignores failure and does not verify persistent storage was granted.
- If worker creation with the explicit language path fails, the code retries without that path. This fallback can select Tesseract.js defaults and must be included in the eventual network-policy tests rather than treated as same-origin behavior.

### Language-data correction and preferred package source

The current `4.0.0_best` directory is not the default data set for OEM 1. The upstream `naptha/tessdata` README documents `4.0.0_best_int` as the default LSTM-only data and states that per-language npm packages are published as `@tesseract.js-data/{lang}`. Candidate package files for this application's current languages are:

- `@tesseract.js-data/ara@1.0.0/4.0.0_best_int/ara.traineddata.gz`
- `@tesseract.js-data/eng@1.0.0/4.0.0_best_int/eng.traineddata.gz`

The package metadata declares MIT licensing. These are candidate replacements, not drop-in equivalents for the current `4.0.0_best` files. Do not switch automatically: first compare Arabic and English OCR quality and performance on the same approved test corpus. The current build script pins the npm archive SRI for both packages and verifies it before extraction; it then calculates SHA-256 and byte size for every extracted file and preserves the upstream license notices. The SRI values were cross-checked against published package-lock records, but should still be confirmed against npm registry metadata during release review.

### Package integrity candidates

An independently published package-lock record for Tesseract.js 5.1.1 reports these npm archive integrity values; verify them against npm registry metadata before using them as build pins:

- `tesseract.js@5.1.1`: `sha512-lzVl/Ar3P3zhpUT31NjqeCo1f+D5+YfpZ5J62eo2S14QNVOmHBTtbchHm/YAbOOOzCegFnKf4B3Qih9LuldcYQ==`
- `tesseract.js-core@5.1.1`: `sha512-KX3bYSU5iGcO1XJa+QGPbi+Zjo2qq6eBhNjSGR5E5q0JtzkoipJKOUQD7ph8kFyteCEfEQ0maWLu8MCXtvX5uQ==`
- `@tesseract.js-data/eng@1.0.0`: `sha512-mbTumm6KQPUHyzTPQaF3ObXYnx0SqqfV2nabqFVQBwD6Kl7PhGSLSzOlfFTWy0P3BjghaSKA2W9GB19Jk+ZcTg==`
- `@tesseract.js-data/ara@1.0.0`: `sha512-bB60Av6dsv9LRUrlaM6SgnAwjUpdbanw9Jf3mbhDCZAhX7Cp8u7YjI8EWfCvMhH3R2QJT/2EA8cijqPANOhwaA==`

These values are audit leads only, not an approved manifest. The exact npm registry metadata and the missing Arabic SRI must be verified before a downloader is implemented.

### Current classification

| Asset / behavior | Verified state | Required next action |
|---|---|---|
| Tesseract.js loader | 5.1.1, external jsDelivr URL | Pin and serve from the Alfalqi origin |
| Arabic/English trained data | External projectnaptha URL, `4.0.0_best` | Resolve exact files, licenses, sizes and SHA-256; host same-origin |
| Worker script | URL not explicitly configured in current helper | Capture actual resolved request and pin it |
| Core JavaScript/WASM variants | URL not explicitly configured in current helper | Capture all variants actually requested by supported browsers; include only verified assets |
| Browser cache | Tesseract cache path configured | Replace the readiness flag with manifest/hash/cache verification |
| Offline OCR acceptance | Not established by source inspection | Add clean-profile test with external network blocked after installation |

**Do not generate `static/runtime-manifest.json` from guessed paths.** The next safe implementation step is a reproducible asset-acquisition/build script that records the actual upstream package files, exact versions, license notices, byte sizes and SHA-256 values; a browser network-trace test must then prove that the configured worker/core/language paths match those files. Until those checks pass, browser OCR remains CDN-dependent during setup and is not considered independently packaged.

The server-side Tesseract installation is a separate deployment concern. It must be verified inside both Docker images and must not be conflated with browser cache installation. No production environment variable, Render setting, or OCR privacy policy was changed by this audit.
### Verified Tesseract.js-core package inventory

Inspection of the upstream `tesseract.js-core` v5.1.1 package metadata and tagged repository confirms that the four LSTM core variants are published package files (license: Apache-2.0):

| File | Upstream v5.1.1 size (bytes) |
|---|---:|
| `tesseract-core-lstm.wasm.js` | 3,938,277 |
| `tesseract-core-lstm.wasm` | 2,859,424 |
| `tesseract-core-simd-lstm.wasm.js` | 3,938,657 |
| `tesseract-core-simd-lstm.wasm` | 2,859,709 |

The same package also publishes non-LSTM/legacy variants; the current Got-pdf browser worker is initialized with OEM `1` (LSTM-only), so these four are the relevant core pairings for that configuration. The JS loader selects the SIMD or non-SIMD LSTM variant; the selected `.wasm.js` loader locates its matching `.wasm` binary.

The Tesseract.js v5.1.1 lockfile resolves `tesseract.js-core` to exactly v5.1.1 and records the npm tarball SRI as `sha512-KX3bYSU5iGcO1XJa+QGPbi+Zjo2qq6eBhNjSGR5E5q0JtzkoipJKOUQD7ph8kFyteCEfEQ0maWLu8MCXtvX5uQ==`. This verifies the upstream package archive identity, not the individual extracted files. A build downloader must verify the tarball SRI before extraction, then generate and commit or publish per-file SHA-256 values in the runtime manifest.

**Still unverified:** exact Tesseract.js `dist/tesseract.min.js` and `dist/worker.min.js` archive contents/size, exact `4.0.0_best` Arabic and English traineddata bytes, their hashes, and whether the current projectnaptha host serves compressed variants. These must be pinned from the exact source used by the existing runtime before switching URLs. The current branch has not yet vendored these assets or made browser OCR CDN-independent.