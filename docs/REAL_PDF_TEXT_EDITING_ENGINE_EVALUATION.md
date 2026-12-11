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


## Multi-engine service inventory

The read-only `GET /api/pdf/engines` endpoint exposes the engine catalogue, capabilities, routed operations, candidate adapters, and whether runtime availability has been explicitly confirmed. `POST /api/pdf/operations/plan` remains the task-level routing preview. The inventory does not initialize optional workers, install vendor SDKs, acquire licenses, or execute edits. An engine marked `source_present`, `declared_dependency`, `optional_opt_in`, or `candidate_not_installed` must not be presented as runtime-ready without an explicit successful runtime probe.

The intended composition is per task step: PDF.js for browser rendering and preview; PyMuPDF for inspection, extraction, geometry, and independent output checks; pdf-lib for overlays, forms, and page operations; OCR workers for recognition when a page needs OCR; HarfBuzz for shaping diagnostics; and a qualified native text adapter for editing existing PDF text objects. Candidate engines remain optional and are not promoted solely because they appear in the inventory. Commercial services require user-provided licensing and configuration.


### PDF font encoding diagnostic

`POST /api/pdf/fonts/inspect` accepts one PDF upload and reports each referenced font resource, its encoding label, font subtype, descendant-font reference, and whether a ToUnicode CMap is present (including basic `bfchar`/`bfrange` counts). It is read-only and is intended to guide the next PDFium font-mapping investigation. A ToUnicode map is not a glyph-ID-to-CID map and does not prove that shaped Arabic glyphs can be written back into the embedded subset font. The endpoint deliberately returns `arabic_editing_ready: false` and never modifies the uploaded PDF.

## Candidate assessment

| Candidate | Evidence-backed capability | Arabic / RTL status | Decision |
|---|---|---|---|
| Apryse WebViewer | Vendor documents PDF text/image editing and exposes a content-edit API surface. | Not established by the reviewed public evidence; requires tests on the project's Arabic corpus. | **Primary commercial proof-of-concept candidate**, subject to licensing and a technical trial. |
| Nutrient Web SDK Content Editor | Vendor documents editing existing text blocks and a programmatic content-editing API. | Its current Web SDK text-editor guide explicitly says content editing supports LTR only. | Keep as a comparison candidate, **not eligible for Arabic production editing** unless vendor demonstrates RTL support. |
| PDFium native text API | Public `FPDFText_SetText` replaces text on an existing text page object; experimental APIs expose character codes and positions. | Not established by the setter API; font mapping, shaping, bidi, glyph positioning, and Arabic round-trip need implementation and corpus tests. | **Best free native-edit foundation to prototype**, but not integrated or production-ready. |
| MuPDF.js | Official WASM bindings provide rendering, structured text extraction, annotations, redaction, page operations, and PDF serialization. | No public API for native in-place text-block rewriting was identified in this review. | Useful supporting PDF engine; **do not label it a native text editor**. |
| Existing PDFium/EditCore | Existing integration attempts low-level text editing and splice-based export. | Current Arabic export gate is failing. | Preserve as an existing experimental adapter; fix and test independently. |
| PyMuPDF | Existing inspection and bounded text/object operations, redaction, image/vector operations. | Current Arabic replacement path is not native editable text. | Keep for inspection, safe operations, and independent validation; not the paragraph editor. |

### Evidence links

- Apryse WebViewer product capabilities: https://apryse.com/products/webviewer
- Apryse ContentEditManager API: https://sdk.apryse.com/api/web/Core.ContentEditManager.html
- Nutrient Web SDK text editing guide and LTR limitation: https://www.nutrient.io/guides/web/editor/edit-text/
- Nutrient content editing API: https://www.nutrient.io/guides/web/editor/content-editor-api/
- Official PDFium page-object editing API (`FPDFText_SetText`, experimental charcode/position setters): https://pdfium.googlesource.com/pdfium/+/refs/heads/main/public/fpdf_edit.h
- Official MuPDF.js API and licensing: https://github.com/ArtifexSoftware/mupdf.js/

Vendor feature pages establish that a feature is advertised, not that it will preserve Arabic shaping, embedded fonts, complex PDF operators, or the specific documents in this repository. Those properties must be proven with our fixtures.

## Implemented in this evaluation step

The read-only planner now exposes `ENGINE_CANDIDATES` separately from installed/runtime engines:

- `pdfium_native_text`: open-source experimental adapter now exists in `pdfium_native_text_adapter.py`. It calls PDFium’s existing-text-object setter through pypdfium2, but is deliberately limited to ASCII/LTR, has no paragraph reflow, and is not registered in production. Arabic shaping, font mapping, metric preservation, and Arabic save integrity remain unproven.
- `apryse_webviewer`: commercial evaluation only; Arabic RTL requires real-PDF validation.
- `nutrient_web_sdk`: commercial evaluation only; current documented text-editor support is LTR.
- `mupdf_js`: supporting PDF engine; native in-place text rewriting is not documented in the reviewed public API.

For `edit_paragraph`, the planner reports PDFium and the two commercial content-editor candidates in `candidate_adapters`, but does not select or execute any of them. They do not change the planner's blocked status, selected engines, or runtime dependencies. PDFium is the preferred free proof-of-concept foundation; its text setter does not itself provide Arabic shaping or paragraph reflow. MuPDF.js is intentionally not included as a native text-edit candidate.

### Runtime adapter gate

Added `pdf_text_edit_engine_manager.py` as an Alfalqi-owned runtime contract, without installing or enabling a vendor SDK. An adapter must implement the complete `is_available`, `inspect`, `begin_edit`, `update_text`, `commit`, and `discard` interface, declare native text editing, and pass a live availability/license probe. An availability-only stub cannot register as an editing adapter. Arabic selection additionally requires RTL support; callers can require paragraph reflow, mixed-direction handling, font-metric preservation, Unicode preservation, and saved-output validation. Overlay-only adapters fail the native-edit gate. If multiple adapters qualify, the manager returns no automatic selection so the caller must make an explicit choice.

Unit coverage is in `tests/test_pdf_text_edit_engine_manager.py`; the CI compile step and full unittest discovery include this contract. The read-only `GET /api/pdf/text-edit/engines` endpoint exposes candidate evidence and live registration status to clients, and explicitly reports that native editing is disabled until an eligible runtime adapter is registered. The PDFium proof of concept is intentionally not wired into the production manager or Docker runtime.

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

## PDFium proof-of-concept status

- `pdfium_native_text_adapter.py` implements the complete manager adapter contract and uses `pypdfium2.raw.FPDFText_SetText` to replace an existing page text object.
- `requirements-pdfium.txt` keeps the pypdfium2 dependency optional; the production Docker images do not install it.
- The prototype rejects non-ASCII source/replacement text and non-empty style/layout overrides. Its capability declaration explicitly sets Arabic RTL, mixed direction, paragraph reflow, font-metric preservation, and Unicode preservation to false.
- `inspect()` returns object IDs scoped to a SHA-256 source revision and enumerates direct page text objects only (nested Form XObjects are intentionally excluded). `begin_edit()` rejects stale revisions. `commit()` saves to new bytes and reopens the result to verify the changed object; it never overwrites the input.
- PDFium calls are guarded by a process-wide lock because the pypdfium2 documentation warns that PDFium is not thread-safe across concurrent calls.
- The pinned PDFium API also exposes experimental `FPDFText_SetCharcodes` and `FPDFText_SetPositions` bindings. The former accepts PDF text charcodes; the latter accepts one relative position for every character after the first (N - 1 values). These are low-level layout primitives, not an Arabic shaping or bidi engine. A future Arabic path must still resolve shaped glyphs to the selected PDF font's encoded charcodes, calculate advances/positions, and preserve a correct Unicode mapping for extraction and search.
- CI now checks that both experimental bindings are actually exported by the pinned pypdfium2 build, in addition to the existing-text-object round-trip. This proves API availability only; it does not prove the semantics or correctness of Arabic rendering, extraction, or saved output.
- Added `pdf_arabic_shaping_lab.py`, an isolated optional HarfBuzz diagnostic that shapes Unicode Arabic using a supplied OpenType font and reports glyph IDs, clusters, advances, and offsets. CI runs it against an installed Arabic font and a mixed Arabic/Latin/numeric sample.
- The shaping lab deliberately does not map HarfBuzz glyph IDs to PDF font character codes/CIDs, write PDF operators, or claim selectable/searchable PDF output. Its result explicitly reports `pdf_font_mapping: not_performed`, `pdf_write: false`, and `production_ready: false`. This separates proof of Unicode-to-glyph shaping from the still-unsolved PDF font encoding and serialization problem.
- `requirements-pdfium-arabic-lab.txt` pins the optional HarfBuzz dependency; neither it nor the PDFium prototype dependency is installed in production images.
- A dedicated CI job installs the optional packages and exercises both a real LTR text-object replacement and the independent Arabic shaping diagnostic. These remain research tests, not Arabic PDF editing acceptance.

## Next implementation gates

1. Keep the isolated ASCII/LTR PDFium replacement round-trip green in CI; it is a narrow proof of native text-object replacement only.
2. Keep independent visual comparison, page-geometry checks, object-count checks, and reopen/extraction verification in the prototype tests.
3. The optional HarfBuzz diagnostic now proves Unicode Arabic shaping against a real OpenType font and reports glyph clusters/positions; it does not prove PDF font encoding or PDF serialization.
4. Investigate PDF font encoding/subset behavior: map shaped glyph IDs to the exact embedded font's PDF character codes/CIDs and preserve a correct ToUnicode mapping. Prove rendering, extraction, search, and copy after save with independent PDF parsers.
5. Add bidi run segmentation and mixed Arabic/Latin/numeric tests, then compare glyph placement against a trusted renderer before changing any Arabic capability flags.
6. Add paragraph reflow only after measuring glyph advances and preserving text matrices, character spacing, line geometry, and neighboring objects.
7. Keep the adapter outside the production manager and Docker runtime until the full Arabic corpus and independent parser checks pass.

The diagnostic endpoint now uses the application-wide `MAX_PDF_PAGES` limit (default 12), and malformed files carrying a PDF header are translated into a client-facing HTTP 400 response rather than an unhandled server error. The underlying inspector accepts an explicit positive page limit and remains read-only.

## Explicit non-goals

- Do not remove or replace existing engines.
- Do not make any candidate the default based on marketing claims.
- Do not call annotations, overlays, raster replacement, OCR layers, or redaction “native text editing”.
- Do not enable paragraph editing for Arabic until RTL and export tests pass.
- Do not silently flatten unsupported objects or rewrite the whole PDF when a localized operation is possible.
