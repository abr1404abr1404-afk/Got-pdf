# Main vs PR #41 compatibility audit

**Audit date:** 7 December 2026  
**Repository:** `abr1404abr1404-afk/Got-pdf`  
**Base branch:** `main`  
**Feature branch:** `feature/bentopdf-editor-engine-plan`  
**Pull request:** [#41](https://github.com/abr1404abr1404-afk/Got-pdf/pull/41)

## Exact repository state checked

- `main`: `b9c964a9e70ddb197de01d487466308d0da41b58`
- Feature branch at the beginning of this audit: `8b8012a41ad427a1dd6d801ce50c4f1d296915ac`
- Follow-up diagnostic commits on the feature branch: `beb7d139a11f51eb8cb6b990244619256e535ffb` and `332995af56d61b84a3bf5483200789575f50d4b3`
- GitHub compare reported the feature branch ahead of `main` and **0 commits behind**; the merge base was the current `main` commit. GitHub reported the PR mergeable before the follow-up diagnostic commits. Recheck mergeability and CI at the latest head before any review/merge decision.

This is a source and Git-history compatibility audit, not a production deployment test.

## Service and capability comparison

| Area | `main` | PR #41 | Compatibility result |
|---|---|---|---|
| Existing FastAPI service | 21 routes | All 21 retained, plus 4 new routes | No route removals observed |
| PDF document inspection | Existing object/image inspection APIs | Adds `POST /api/pdf/document/inspect` | Additive endpoint; read-only snapshot |
| Cross-engine reconciliation | No canonical PDF.js/PyMuPDF reconciliation endpoint | Adds `POST /api/pdf/document/reconcile` | Additive endpoint; validates source binding and snapshot |
| Operation planning | No multi-engine planner endpoint | Adds `POST /api/pdf/operations/plan` | Additive, read-only plan; not a PDF writer |
| Overlay preview | No canonical overlay-preview endpoint | Adds `POST /api/pdf/document/overlay-preview` | Applies a bounded transaction in memory and returns renderer-neutral draw commands; does not write PDF bytes |
| Browser editor | Existing editing, annotation, forms, OCR and export workflows | Adds explicit “فحص المحركات” action | Existing workflows retained in inspected diff; new action requires explicit consent before upload |
| User-added object operations | Existing overlay editing/export | Adds canonical transaction/model layer for add/move/resize/rotate/delete | Model transactions do not themselves write PDF bytes |
| Imported PDF objects | Existing isolated object editing paths | New canonical model keeps imported objects read-only | Avoids claiming general native paragraph editing |
| PDF-to-DOCX | Existing converter | Includes the latest `main` RTL/LTR table-ordering fix | The checked implementation is identical for that fix |
| Runtime dependencies | Existing requirements | No new Python runtime package added for the engine foundation | Lower dependency-conflict risk |
| Container build | Existing service modules copied | Adds the new model/adapter/planner modules to Docker and free Docker images | Required for the new API imports to work after deployment |
| CI | Existing Python/browser checks | Adds test-only Poppler utility and Arabic writer probes; adds multi-angle overlay round-trip tests | Test environment grows; Poppler is not a product runtime dependency |

## Existing capabilities preserved

The checked route inventory retains all 21 existing routes covering health, Office/PDF conversion, searchable PDF, unlock, PDF-to-DOCX, object inspection/editing, image listing/editing, redaction, single/batch compression, DOCX/XLSX export, assistant chat/extraction, text-cleanup preview, document parsing, image/PDF OCR, and PDF comparison.

The PR does not replace the existing OCR routing, conversion, editing, or export paths. The new document model and planner are additive foundations.

## Important boundaries

1. `/api/pdf/document/inspect` and `/api/pdf/document/reconcile` inspect and compare; they do not rewrite the source PDF.
2. `/api/pdf/operations/plan` describes a possible engine sequence; it does not execute those steps.
3. `document_operations.py` mutates the in-memory canonical model for Alfalqi-created objects. It explicitly refuses source-backed/imported objects and is not a PDF byte writer.
5. Added text is still exported by the existing browser Canvas-to-PNG path; it is not selectable vector text. General original-paragraph editing and text reflow are not implemented.
6. The new endpoints are not available on a backend that is still running the `main` version until that backend is deployed with the PR code. Do not infer deployment from source or CI success.
7. Both Dockerfiles must include the new editor/preview modules; do not merge or deploy until latest-head CI, container build/import checks, API compatibility checks, and deployment configuration have been reviewed.

## Arabic PDF writer investigation

On CI head `8b8012a41ad427a1dd6d801ce50c4f1d296915ac`, the isolated LibreOffice-generated PDF rendered, but Poppler `pdftotext` differed from the expected logical Unicode text in all nine fixtures. This does not prove broken ToUnicode CMaps; reading order, bidi, and line normalization also affect the comparison.

Follow-up tests now emit per-fixture expected, PyMuPDF-extracted, and Poppler-extracted strings with independent match flags. The next gate is PDF.js extraction plus inspection of font dictionaries and ToUnicode CMaps. No vector-text production switch is approved.

## CI status recorded during this audit

- Run `47710098383` on head `8b8012a4`: all three jobs completed successfully.
- Follow-up run `47714672394` on head `332995af`: was still in progress when this audit was written; do not describe it as passed until it completes.

## Decision

The reviewed PR changes are additive and preserve the inspected `main` service routes. The Git history had no commits missing from the feature branch at the time of comparison. The principal remaining risks are not a known merge conflict; they are runtime deployment alignment, full latest-head CI, the still-experimental operation model, and unresolved Arabic text extraction fidelity.

No merge, change to `main`, or production deployment is performed by this audit.

## Follow-up product improvement — inspection report

The UI now turns saved cross-engine reconciliation into a user-facing report. It displays document-wide object counts, PDF.js/PyMuPDF text-match coverage, per-page dimensions and rotation, content classification, and per-page text/image/vector counts. The report can be exported locally as JSON; it contains structural summary data, not PDF bytes. A rerun clears stale results for the selected files, and if a multi-file run partially fails the completed reports remain reviewable. Pure summary logic has dedicated Node tests and frontend/CI guards.

## Latest inspected implementation head

Current feature branch head at this update: `357c4ce1e9a8a89aeb5c35849b34d4250fe7572a`.

The inspection report is now covered at three levels:

- Pure JavaScript summary tests in `tests/ui/engine-inspection-report.test.mjs`.
- Frontend static checks verify that the report module, action, and local CSS are present.
- Browser integration test `tests/e2e/engine-inspection-report.spec.cjs` exercises PDF opening, explicit upload consent, mocked reconciliation, report rendering, JSON download, and verifies that the JSON contains structural data rather than PDF bytes. It is wired into `.github/workflows/real-arabic-ocr-browser.yml`.

The latest workflow runs for this head were queued when checked; this is implementation evidence, not a claim that the new checks have passed.


## Cross-engine report integrity hardening — 7 December 2026

The user-facing inspection summary now bounds the displayed match count by the browser text-object count. It preserves the raw server-reported matched count separately and sets an `inconsistentCounts` flag when matched/unmatched totals do not reconcile with the browser count. The report UI displays an Arabic integrity warning when this occurs, rather than presenting an impossible match percentage above 100%.

Regression coverage was added for over-reported matches and inconsistent totals in `tests/ui/engine-inspection-report.test.mjs`. This is defensive reporting: it does not change PDF content, matching decisions, or imported-object editability. CI on the new head is required before considering the change validated.


## Follow-up overlay preview and BentoPDF provenance — 7 December 2026

The feature branch adds `pdf_overlay_render_plan.py` and a guarded `POST /api/pdf/document/overlay-preview` endpoint. The endpoint accepts a PDF plus a bounded operation transaction, validates it through the in-memory editor session, and returns deterministic page-local draw commands for Alfalqi-owned objects only. Imported PDF objects remain read-only; no PDF bytes are written. Tests cover Arabic overlay text, direction metadata, unknown pages, and rejection of operations against imported text.

Both `Dockerfile` and `Dockerfile.free` now copy `pdf_paragraph_model.py`, `pdf_text_inspection.py`, `pdf_editor_session.py`, and `pdf_overlay_render_plan.py`, which are required by the new API imports.

A provenance review confirmed that the branch already contained an isolated EditCore snapshot: six files match the pinned BentoPDF upstream revision byte-for-byte, while `core.js` and `engine-loader.js` have local modifications. The PDFium viewer is pinned to a separate upstream repository commit. The details and AGPL-3.0 notices are recorded in `THIRD_PARTY_NOTICES.md`. The new overlay preview layer does not import this vendored code.

At the time of this follow-up, the current `main` head was `b9c964a9e70ddb197de01d487466308d0da41b58`; the feature branch was ahead by 330 commits and behind by 0. The branch head at this final audit update is `ce2f1604770f83982481c64dd3cc2a551949bbac`. Python checks and the Arabic browser workflow for this head were queued when last checked; do not infer a pass. Recheck this comparison and all latest-head CI runs before merge. This audit does not imply deployment.


### Overlay preview request hardening

The preview endpoint now enforces the transaction model's 2 MiB payload ceiling before JSON parsing, rather than accepting the broader 5 MiB browser-snapshot limit. Multipart input must contain exactly one file, one transaction, and one page ID; duplicate fields are rejected. Integration tests cover malformed JSON, oversized transactions, non-PDF uploads, empty page IDs, and duplicate multipart fields. CI's explicit Python compile step now includes all four editor modules in addition to unittest discovery.
