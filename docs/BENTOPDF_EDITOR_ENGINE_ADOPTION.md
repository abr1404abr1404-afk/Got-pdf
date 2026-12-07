# Isolated EditCore Evaluation and Native Editing

Alfalqi does **not** adopt BentoPDF as a complete application or deployment architecture. It does use an isolated, pinned EditCore/PDFium snapshot as the experimental backend for the native PDF text editor. This is necessary to evaluate genuine editing of imported PDF content rather than representing overlays as source-text edits.

## Runtime boundary

- The Arabic-first native editor is entered through `edit-pdf-text.html` and loads the local, pinned EditCore modules.
- PDFium JavaScript/WASM assets are fetched from the pinned upstream PDFium viewer commit documented in `THIRD_PARTY_NOTICES.md`.
- The PDF file is processed in the browser and is not uploaded to the Alfalqi API by this editor.
- Only paragraphs and objects classified as editable by the engine can be modified. Scanned pages and unsupported encodings/fonts remain read-only.
- The editor is experimental until the Arabic edit/export/reopen/search CI suite and broader regression matrix pass.
- The standalone overlay preview remains a separate Alfalqi-owned path for newly added elements.

## Provenance and licensing

The vendored EditCore snapshot, local modifications, PDFium viewer commit, and AGPL-3.0 terms are documented in `THIRD_PARTY_NOTICES.md`. Keep the pinned revisions and notices synchronized. Do not copy or enable the full BentoPDF application architecture.

## Acceptance

The native editor must demonstrate actual source-paragraph mutation and export, not just a preview. Arabic is the primary acceptance target. See [Arabic PDF Text Editing — Validation Gate](./ARABIC_TEXT_REPLACEMENT.md) for the mandatory save/reopen/search and layout-preservation criteria.

The independent Alfalqi model, transaction, and overlay-preview modules remain separate from EditCore and do not import it.
