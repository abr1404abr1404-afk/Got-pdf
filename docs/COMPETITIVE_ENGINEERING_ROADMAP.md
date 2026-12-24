# Progress update — 2026-12-24

This update records implementation progress against the roadmap. It does not change the roadmap's release gates or claim Acrobat parity.

## Verified foundation now present on `main`

- Versioned canonical document model in `document_model.py`, with immutable page/object records, validated geometry, provenance references, and canonical unrotated CropBox coordinates.
- Read-only source adapters for PyMuPDF and PDF.js, plus a bounded browser-snapshot codec and source-fingerprint checks.
- Conservative cross-engine text provenance reconciliation in `document_reconciliation.py`; ambiguous matches remain separate and imported content remains read-only.
- Revision-checked, bounded in-memory transaction history with undo/redo for Alfalqi-created objects in `document_operations.py` and `pdf_editor_session.py`. This is not yet a general cross-engine executor or PDF writer.
- Read-only overlay render planning and a guarded preview API; preview plans do not serialize a PDF.
- Independent structural preservation validation in `pdf_integrity.py`, including pre-commit rejection of unexpected structural changes.
- Strict canonical-model type validation, merged in PR #72.

## Recently merged foundations and current verification

- [PR #70](https://github.com/abr1404abr1404-afk/Got-pdf/pull/70) is merged: the declarative engine capability registry is integrated with the read-only operation planner. It validates declared operations; it does not execute engines or prove runtime readiness.
- [PR #74](https://github.com/abr1404abr1404-afk/Got-pdf/pull/74) is merged: CropBox/rotation coordinate regression coverage for PyMuPDF and PDF.js.
- Current main revision: `06c27f333568ec31821157bc4cb6828e0fa88ae1`.
- On that revision, GitHub Pages deployment and the backend Render health smoke test completed successfully. The Python workflow was still running its real Arabic PDF-to-Word fixture step, and the live OCR smoke workflow was pending at the time of this update. These observations do not establish readiness of every deployment or OCR path.

## Remaining gaps and next sequence

1. Keep the merged coordinate contract and capability registry covered by CI; resolve failing or skipped fixtures before widening support.
2. Implement a bounded execution coordinator for already-tested Alfalqi-created overlays. Stage changes without mutating the live session, enforce document/source revisions, and reject imported objects.
3. Connect only a real writer that produces a new PDF buffer; do not accept a no-op or mock writer as materialization.
4. Reopen output independently and validate structural preservation plus operation-specific text and visual results. Commit the staged transaction to the live undo/redo journal only after every gate passes; failed validation must leave session revision and history unchanged.
5. Keep Arabic-native imported-text editing separate. Overlay rendering and compatibility artwork do not prove glyph-level editing, paragraph reflow, or correct mixed RTL/LTR shaping.

---

# Got PDF — Competitive Engineering Roadmap

**Status:** active engineering plan; not a claim of feature parity or superiority.  
**Product objective:** build an Arabic-first PDF workspace that can outperform leading commercial editors on measured workflows while remaining free-first and preserving existing capabilities.

## Real-editing acceptance standard

The product-level comparison and release gates are in [COMPETITIVE_EDITING_BENCHMARK.md](./COMPETITIVE_EDITING_BENCHMARK.md). It includes the anonymized poster and raster-only attendance-report reference cases; source documents and student data must never enter public fixtures or CI.

The unified click-to-edit experience for native PDF text, OCR-derived image text, and mixed pages is specified in [UNIVERSAL_TEXT_EDITING_SPEC.md](./UNIVERSAL_TEXT_EDITING_SPEC.md). The specification requires source classification, confidence-aware fallbacks, Arabic/RTL support, preview, independent reopen validation, and honest operation labels.

The acceptance gates for original-text editing, compatible replacement, overlays, OCR-derived text, Arabic shaping, QR validation, and save/reopen integrity are specified in [REAL_EDITING_ACCEPTANCE_STANDARD.md](./REAL_EDITING_ACCEPTANCE_STANDARD.md). This is a proposed test contract, not a claim that the current editor passes it.

## Non-negotiable engineering rules

1. **No feature regression:** a new engine does not replace an existing path until the same regression corpus passes and output quality is equal or better.
2. **No destructive edits:** retain the immutable source, write to a new output, and accept a result only after independent validation.
3. **Capability-based routing:** choose an engine per operation and document region; never run every engine indiscriminately.
4. **Local-first, not local-at-any-cost:** use the device when quality and resource limits permit. Keep optional server operations where local execution is not yet safe or practical. Never silently upload a document.
5. **Free-first:** no paid API or paid infrastructure is a required dependency. Optional services must remain opt-in and documented.
6. **Evidence over claims:** do not advertise “better than Acrobat” until reproducible benchmark results support the specific claim.
7. **Reversible migration:** keep the current implementation available behind a tested adapter or feature gate until the replacement is proven.

## Current verified starting point

The repository already has substantial functionality: a browser editor based on PDF.js and pdf-lib, a FastAPI/PyMuPDF backend, image and vector operations, redaction, compression, conversion, OCR routing, document comparison, local version history, and a read-only document-operation planner.

The main architectural limitations identified in the source inventory are:

- The primary browser editor is a very large monolithic `index.html`.
- Browser and server editing do not yet share one complete, versioned semantic document model.
- PDF.js, pdf-lib, PyMuPDF and OCR outputs have different identities and coordinate conventions.
- The existing operation planner is read-only and covers a bounded set of operations; it is not yet a general multi-engine execution coordinator.
- Editing arbitrary imported PDF text is not equivalent to adding overlays. Reliable paragraph reflow, font substitution, glyph-level Arabic editing and mixed RTL/LTR layout remain major engineering work.
- Some browser dependencies are loaded from CDNs, including a floating OpenCV.js `4.x` URL; reproducible asset pinning and provenance are incomplete.
- OCR model availability and optional worker presence must be distinguished from actual deployed readiness.

See [ENGINE_CAPABILITY_INVENTORY.md](./ENGINE_CAPABILITY_INVENTORY.md) and [ALFAQI_INDEPENDENT_PDF_ENGINE_STRATEGY.md](./ALFAQI_INDEPENDENT_PDF_ENGINE_STRATEGY.md). Those documents are source-level inventories, not live service guarantees.

## Target architecture

### 1. Document session and canonical document model

Create a versioned document session containing:

- Immutable original PDF bytes and SHA-256 fingerprint.
- Stable document, page and object identities scoped to a source revision.
- Page dimensions, rotation, crop/media boxes and coordinate-space identifiers.
- Text runs and glyph-level geometry where supported, including font identity, writing direction, language/script and extraction provenance.
- Raster images, vector paths, annotations, form fields, links, metadata and embedded resources.
- Confidence, editability and provenance flags that distinguish imported source content from AlfaqI-created overlays.

The model must not invent editability. Unknown, ambiguous or unsupported imported content stays read-only.

### 2. Capability registry and engine adapters

Define explicit adapters for the engines already present before introducing new dependencies:

- PDF.js: browser rendering, text layer, selection and page geometry.
- pdf-lib: document construction, forms, overlays and supported serialization.
- PyMuPDF: structural inspection and supported server-side transforms.
- Tesseract and optional OCR engines: text, boxes, script/language and confidence.
- OpenCV/Canvas: image enhancement and scan geometry.

Each adapter declares operations, supported object types, coordinate spaces, script support, known limitations, resource estimates, version and license. The planner selects only adapters whose declared capabilities satisfy the request.

Evaluate qpdf, PDFium, MuPDF, HarfBuzz and font shaping components through isolated prototypes and benchmark comparisons. Do not add a dependency to production merely because it is popular or fast in a microbenchmark.

### 3. Operation planner, transaction journal and validation

Extend the existing read-only planner in stages:

1. Produce deterministic plans with explicit preconditions, risks, engine versions and validation requirements.
2. Add an execution coordinator that runs only approved adapter steps against a revision-checked document session.
3. Record semantic commands and reversible state in one undo/redo journal.
4. Materialize changes into a new PDF buffer.
5. Reopen the result with independent readers and validate it before exposing the download.

A failed validation must leave the current document and undo history unchanged.

### 4. Arabic-first native editing

Treat true editing of imported text as a separate high-risk product capability, not as an overlay feature. Required capabilities include:

- Unicode preservation and correct Arabic joining, ligatures, diacritics and bidirectional mixed-script runs.
- Font discovery, embedding/substitution policy and glyph coverage checks.
- Line breaking, paragraph reflow, column handling and baseline/spacing preservation.
- Correct searchable/selectable text after save and reopen.
- Safe fallback to “not supported” when exact editing cannot be guaranteed.

Visible raster replacement with an invisible text layer is a compatibility technique, not native editable text. It must not be described as full native Arabic editing.

## Delivery phases and acceptance gates

### Phase 0 — Baseline and regression protection

- Record current main-branch commit, CI status, dependency versions and source inventory.
- Build a legally usable, versioned fixture corpus: Arabic and English text PDFs, mixed RTL/LTR, diacritics, embedded fonts, scanned pages, tables, forms, annotations, links, vector drawings, images, rotated/cropped pages, encrypted files and large multi-page documents.
- Store expected text, page geometry, render snapshots, form/annotation inventories and SHA-256 hashes.
- Run current browser and server paths to create baseline results.
- Label unavailable external services as skipped/unavailable, never as passed.

**Gate:** every existing critical editing workflow has a reproducible baseline and regression test before its implementation is replaced.

### Phase 1 — Reliability and dependency reproducibility

- Pin browser libraries and worker/model assets to immutable versions and checksums.
- Add a generated software bill of materials and review licenses for transitive dependencies, fonts, WASM, model weights and bundled binaries.
- Add explicit memory/time/page-size limits and cancellation behavior to expensive operations.
- Add tests for corrupted, malformed, encrypted, huge and adversarial PDFs.
- Keep the free Render configuration and all production secrets/settings unchanged unless separately approved.

**Gate:** reproducible builds, documented provenance, no unbounded resource path, and security tests pass.

### Phase 2 — Shared document model and engine orchestration

- Specify and version the canonical document model and coordinate conventions.
- Implement capability declarations and adapters for existing engines first.
- Expand planning to include dependency graphs, stale-revision checks, adapter availability and independent validation.
- Add a command journal for operations that already have safe inverse operations.
- Keep imported PDF content read-only until a specific operation has a proven edit contract.

**Gate:** browser/server inspections of the same source reconcile deterministically; unsupported or ambiguous cases fail closed.

### Phase 3 — Editing quality and Arabic text

- Prototype glyph-aware editing and Arabic shaping with HarfBuzz and an audited bidi implementation.
- Compare the existing experimental native text editor and alternative engines on the same fixtures.
- Implement one bounded class of native text edit at a time (for example, isolated text runs before paragraphs).
- Add save/reopen/search/render round-trip tests, including mixed Arabic/Latin and diacritics.
- Preserve original fonts and layout when possible; report substitutions explicitly.

**Gate:** output remains searchable and selectable, text and geometry meet fixture tolerances, and no unrelated page objects are lost. If the gate fails, retain the existing editor and do not expose the prototype as stable.

### Phase 4 — Images, vectors, forms, annotations and page operations

- Improve isolated image/vector editing with stable object fingerprints.
- Unify page reorder/rotate/insert/delete, forms, links, annotations and signatures under the transaction journal.
- Preserve interactive fields, links, accessibility-relevant structure and metadata where supported.
- Add visual and structural comparison after each operation.

**Gate:** operation-specific tests prove both the requested change and preservation of untouched content.

### Phase 5 — OCR and document intelligence

- Benchmark Arabic/English OCR by document class, not only by one aggregate score.
- Track CER, WER, reading order, word/line geometry, table structure, confidence calibration and elapsed time.
- Select local models based on measured device capability and model readiness; do not infer capability from GPU API presence alone.
- Make model downloads explicit, versioned, integrity-checked and cache-aware.
- Keep PaddleOCR and other heavier engines optional until real-device benchmarks justify them.

**Gate:** quality improvements are statistically repeatable on held-out fixtures, and weak devices have a safe fallback without losing document edits.

### Phase 6 — Performance, large documents and product polish

- Profile render, search, OCR, editing, save and export separately on low-, mid- and high-tier devices.
- Add virtualization and bounded page rendering for large files.
- Use workers and GPU acceleration only where profiling shows a real benefit and deterministic fallback exists.
- Establish performance budgets from measured baselines before setting release targets.
- Test mobile touch, keyboard, accessibility, right-to-left navigation and recovery after tab suspension.

**Gate:** no material regression against the baseline, responsive cancellation, and stable behavior across supported devices.

## Competitive benchmark protocol

Compare specific workflows rather than making broad product claims. Use the same legally usable input files, machine class, browser/runtime, output settings and repeated runs for Got PDF and comparison products.

| Workflow | Quality evidence |
|---|---|
| Open, render, search and navigate | Page render agreement, text search correctness, latency and memory |
| Edit imported text | Text correctness, font fidelity, line reflow, Arabic shaping, selection/search after reopen |
| Edit image/vector | Geometry, resolution, transparency, color and preservation of unrelated objects |
| OCR and searchable PDF | CER/WER, reading order, boxes, searchable text and time |
| Forms and annotations | Field values, actions, appearance streams and round-trip preservation |
| Redaction | Removed content cannot be extracted, searched, copied or recovered from the output |
| Compression | File-size reduction alongside render/text/metadata integrity |
| Export/conversion | Layout fidelity, tables, fonts, links, forms and round-trip quality |
| Large documents | Peak memory, time to first page, cancellation and successful save |

Report median and tail latency, memory, file size, quality metrics, failures and skipped cases. Do not cherry-pick a single file or compare different settings. Record product/version/date for every external comparison.

## Immediate work queue

1. Refresh the source inventory and baseline fixture manifest against the current main revision.
2. Implement the bounded execution coordinator and staged transaction contract for existing overlay operations.
3. Add a real new-buffer writer adapter for the first operation type whose rendering, font and preservation behavior can be tested reliably.
4. Add independent reopen, structural, text and visual round-trip tests; prove rollback leaves session and undo/redo state unchanged.
5. Benchmark the first supported edit path on Arabic, English and mixed-script fixtures before expanding operation coverage.
6. Continue native imported-text editing as a separate prototype with explicit shaping and layout acceptance gates.

## Definition of success

Got PDF is not “better” because it has more buttons or more engines. It is better only where independent, repeatable tests show superior or equal-quality results, with fewer failures, clear privacy behavior, strong Arabic support and no loss of existing workflows. The goal is continuous measured improvement, not an unsupported promise of total Acrobat replacement.


## Implementation update — staged raster writer and OCR text layer

The current feature branch now contains two narrow, opt-in PDF output paths:

- `raster_pdf_writer.py` replaces one unique embedded raster image on a page after exact source-image matching, staged-candidate validation, reopen verification and structural preservation checks. It is explicitly classified as raster image replacement, not native text editing.
- `ocr_text_layer.py` adds caller-supplied OCR words as invisible searchable text using a caller-supplied local font. It verifies extraction after reopening and checks structural preservation. It does not perform OCR recognition, score recognition accuracy, or recreate original PDF text objects.

Both paths return new PDF bytes and leave source bytes untouched. Their tests are committed, but CI for the latest commits has not yet been confirmed. These are limited foundations, not a universal editor or a release-ready feature.

Next gates:
1. Run the complete Python and frontend CI on this exact branch head.
2. Add fixture-driven Arabic OCR integration tests using the generated synthetic announcement and attendance samples, including reading order and visual non-interference.
3. Add a bounded transaction coordinator that stages output and commits history only after independent validation.
4. Prototype native imported-text replacement separately; never label an OCR layer or raster replacement as native text editing.
