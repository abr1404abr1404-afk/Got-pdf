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

## Work in review (not part of main yet)

- [PR #70](https://github.com/abr1404abr1404-afk/Got-pdf/pull/70): declarative engine capability registry integrated with the read-only operation planner. CI passed on the reviewed head, but the PR remains a draft and is not merged.
- [PR #74](https://github.com/abr1404abr1404-afk/Got-pdf/pull/74): CropBox/rotation coordinate regression tests for PyMuPDF and PDF.js. Frontend and device-emulation jobs passed; the extended real-Arabic OCR/EditCore workflow passed. The Python workflow's final real-PDF-to-Word fixture step was still running at this update.

## Remaining gaps and next sequence

1. Finish the full coordinate-contract CI run and review any fixture or adapter discrepancy before treating the contract as release-ready.
2. Review the capability registry and its planner integration; only then decide whether to merge it.
3. Build a bounded execution coordinator for existing, already-tested overlay operations. Keep imported PDF objects read-only, enforce document/source revisions, and never mutate the original bytes.
4. Connect execution to a new-buffer PDF writer and independent structural, text, and visual validation. A failed validation must leave the current session and undo/redo journal unchanged.
5. Continue the Arabic-native editing work separately: the existing overlay and compatibility-artwork paths are not proof of native glyph-level editing, paragraph reflow, or full Arabic shaping.

The source inventory and benchmark baselines still require periodic refresh. All deployment, Render configuration, secrets, and production OCR settings remain outside this roadmap's scope unless separately approved.

---

# Got PDF — Competitive Engineering Roadmap

**Status:** active engineering plan; not a claim of feature parity or superiority.  
**Product objective:** build an Arabic-first PDF workspace that can outperform leading commercial editors on measured workflows while remaining free-first and preserving existing capabilities.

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

1. Fix deterministic CI device emulation for the optional browser PaddleOCR test without weakening production device safeguards.
2. Refresh the source inventory against the current main revision and reconcile documentation drift.
3. Define canonical coordinate spaces and a versioned document-model contract.
4. Add a capability registry for current adapters, with tests that reject undeclared operations.
5. Build the baseline fixture manifest and round-trip validation harness.
6. Only then select the first high-value engine prototype (native text editing or PDFium/qpdf adapter) based on measured gaps.

## Definition of success

Got PDF is not “better” because it has more buttons or more engines. It is better only where independent, repeatable tests show superior or equal-quality results, with fewer failures, clear privacy behavior, strong Arabic support and no loss of existing workflows. The goal is continuous measured improvement, not an unsupported promise of total Acrobat replacement.
