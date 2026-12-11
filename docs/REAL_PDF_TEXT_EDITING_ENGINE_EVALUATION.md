# Real PDF Text Editing Engine Evaluation

**Status:** evaluation baseline; no new runtime dependency is enabled.
**Branch:** `feature/bentopdf-editor-engine-plan`

## Objective

Add genuine editing of existing PDF text as an additional capability in Got-pdf. Preserve the current PDF.js, pdf-lib, PyMuPDF, and EditCore paths. New engines must be optional adapters behind the existing application UI and must never be selected merely because a package is present.

“Real text editing” in this document means changing the PDF's existing text content, then saving a PDF whose changed text remains selectable/searchable and whose unrelated page content survives. A raster overlay, white rectangle, annotation, or invisible OCR text layer does not meet this definition.

## Repository baseline

The current branch already contains:

- PDF.js for browser rendering, text extraction, search, and text geometry.
- pdf-lib for PDF creation, overlays, page operations, forms, and serialization.
- PyMuPDF for server-side inspection and bounded object operations.
- An EditCore/PDFium browser experiment.
- A canonical read-only document model and inspection/reconciliation adapters.
- A read-only operation planner in `pdf_engine_planner.py`.

Important limits found in source and tests:

1. Imported PDF text objects are currently marked read-only by the canonical PyMuPDF adapter.
2. Existing isolated Arabic replacement uses visible raster artwork plus an invisible Unicode layer; it is not native editable Arabic text.
3. Native paragraph reflow is explicitly not implemented in the operation planner.
4. The latest recorded browser export workflow (run 48654200039) failed the Arabic EditCore round-trip gate. Diagnostics reported `spliceOk: false`, an empty splice-plan list, and a reachable missing xref in baseline/full-save validation. Do not treat editor UI interaction as proof of a correct saved PDF.
5. Existing engines must remain available. New adapters are additive and must be independently selectable.

## Candidate assessment

| Candidate | Evidence-backed capability | Arabic / RTL status | Decision |
|---|---|---|---|
| Apryse WebViewer | Vendor documents PDF text/image editing and exposes a content-edit API surface. | Not established by the reviewed public evidence; requires tests on the project's Arabic corpus. | **Primary commercial proof-of-concept candidate**, subject to licensing and a technical trial. |
| Nutrient Web SDK Content Editor | Vendor documents editing existing text blocks and a programmatic content-editing API. | Its current Web SDK text-editor guide explicitly says content editing supports LTR only. | Keep as a comparison candidate, **not eligible for Arabic production editing** unless vendor demonstrates RTL support. |
| MuPDF.js | Official WASM bindings provide rendering, structured text extraction, annotations, redaction, page operations, and PDF serialization. | No public API for native in-place text-block rewriting was identified in this review. | Useful supporting PDF engine; **do not label it a native text editor**. |
| Existing PDFium/EditCore | Existing integration attempts low-level text editing and splice-based export. | Current Arabic export gate is failing. | Preserve as an existing experimental adapter; fix and test independently. |
| PyMuPDF | Existing inspection and bounded text/object operations, redaction, image/vector operations. | Current Arabic replacement path is not native editable text. | Keep for inspection, safe operations, and independent validation; not the paragraph editor. |

### Evidence links

- Apryse WebViewer product capabilities: https://apryse.com/products/webviewer
- Apryse ContentEditManager API: https://sdk.apryse.com/api/web/Core.ContentEditManager.html
- Nutrient Web SDK text editing guide and LTR limitation: https://www.nutrient.io/guides/web/editor/edit-text/
- Nutrient content editing API: https://www.nutrient.io/guides/web/editor/content-editor-api/
- Official MuPDF.js API and licensing: https://github.com/ArtifexSoftware/mupdf.js/

Vendor feature pages establish that a feature is advertised, not that it will preserve Arabic shaping, embedded fonts, complex PDF operators, or the specific documents in this repository. Those properties must be proven with our fixtures.

## Implemented in this evaluation step

The read-only planner now exposes `ENGINE_CANDIDATES` separately from installed/runtime engines:

- `apryse_webviewer`: commercial evaluation only; Arabic RTL requires real-PDF validation.
- `nutrient_web_sdk`: commercial evaluation only; current documented text-editor support is LTR.
- `mupdf_js`: supporting PDF engine; native in-place text rewriting is not documented in the reviewed public API.

For `edit_paragraph`, the planner reports the two commercial content-editor candidates in `candidate_adapters`, but does not select or execute either. They do not change the planner's blocked status, selected engines, or runtime dependencies. MuPDF.js is intentionally not included as a native text-edit candidate.

### Runtime adapter gate

Added `pdf_text_edit_engine_manager.py` as an Alfalqi-owned runtime contract, without installing or enabling a vendor SDK. An adapter must implement the complete `is_available`, `inspect`, `begin_edit`, `update_text`, `commit`, and `discard` interface, declare native text editing, and pass a live availability/license probe. An availability-only stub cannot register as an editing adapter. Arabic selection additionally requires RTL support; callers can require paragraph reflow, mixed-direction handling, font-metric preservation, Unicode preservation, and saved-output validation. Overlay-only adapters fail the native-edit gate. If multiple adapters qualify, the manager returns no automatic selection so the caller must make an explicit choice.

Unit coverage is in `tests/test_pdf_text_edit_engine_manager.py`; the CI compile step and full unittest discovery include this contract. The read-only `GET /api/pdf/text-edit/engines` endpoint exposes candidate evidence and live registration status to clients, and explicitly reports that native editing is disabled until an eligible runtime adapter is registered.

## Integration design

All new engines must implement an Alfalqi-owned adapter contract rather than expose vendor objects to the UI:

1. `inspect(source, selection)` returns canonical object IDs, source fingerprints, geometry, text, font metadata, writing direction, and confidence.
2. `begin_edit(snapshot_revision)` opens a transaction against an immutable source revision.
3. `update_text(object_id, text, style, layout)` edits only a validated target and reports unsupported glyphs/fonts or reflow constraints.
4. `commit()` returns a new PDF byte sequence and an engine provenance record. It must never overwrite the source.
5. `discard()` abandons the uncommitted session.
6. The independent validation service reopens the result and checks text extraction, visual rendering, page geometry, object integrity, and reachable references.

The UI continues to use the same Got-pdf tools. The engine manager chooses an adapter only when its declared capabilities, license, runtime health, document features, and language support all match the requested operation.

## Arabic acceptance corpus

A candidate is not accepted until automated and manual tests cover:

- Arabic isolated letters, connected words, diacritics, ligatures, and mixed Arabic/Latin/numeric runs.
- RTL cursor movement, selection, insertion, deletion, and clipboard operations.
- Font subsets, embedded fonts, missing fonts, Type 0/CID fonts, and fallback behavior.
- Shorter and longer replacements, line wrapping, paragraph growth, and neighboring-object collision.
- Rotated text, columns, tables, transparency, clipping paths, and mixed text directions.
- Search and copy after save, exact Unicode normalization checks, and visual comparison.
- Undo/redo, discard, repeated save, incremental/full save, and reopen in independent PDF parsers.

A test must assert both extracted Unicode text and rendered page output. A visually correct raster cover with an invisible text layer is a failure for native editing.

## Licensing and deployment gate

Before adding a commercial SDK or an open-source package:

- Obtain and record the exact product, edition, version, license grant, deployment model, and permitted SaaS/browser use.
- Review transitive packages, WASM binaries, fonts, model assets, and redistribution requirements.
- Decide whether the engine runs in the browser, in a self-hosted service, or both.
- Pin exact versions and checksums; do not load a production engine from a floating CDN.
- Add bundle-size, memory, latency, concurrency, and document-retention tests.
- Keep the adapter disabled unless the deployment has a valid license and a successful runtime capability probe.

MuPDF.js is offered under AGPLv3 or a commercial license; the applicable obligations must be reviewed before distribution or network-service use.

## Next implementation gates

1. Run the updated planner unit tests and verify candidate metadata does not activate an engine.
2. Obtain a documented Apryse trial/technical evaluation and test the Arabic corpus. Do not assume LTR/RTL parity.
3. Ask Nutrient to confirm whether RTL content editing is supported in a current build; the public guide currently says LTR only.
4. Prototype MuPDF.js only for supporting tasks (render/extract/redact/structure validation), not as a paragraph editor.
5. Compare candidate output against the original PDF and independent parser checks before any UI integration.
6. Enable one adapter behind a feature flag only after all acceptance gates pass.

## Explicit non-goals

- Do not remove or replace existing engines.
- Do not make any candidate the default based on marketing claims.
- Do not call annotations, overlays, raster replacement, OCR layers, or redaction “native text editing”.
- Do not enable paragraph editing for Arabic until RTL and export tests pass.
- Do not silently flatten unsupported objects or rewrite the whole PDF when a localized operation is possible.
