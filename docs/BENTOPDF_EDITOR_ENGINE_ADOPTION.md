# BentoPDF editor-engine adoption plan

This document records a safe, incremental integration plan for the Alfalqi PDF editor, based on inspection of the current Alfalqi source and the upstream BentoPDF source.

## Current baseline

- PR #40 contains a narrowly scoped Arabic normalization fix for PDF-to-DOCX quality metrics: NFKC + case folding, tatweel removal, Arabic diacritic removal, and a regression test. Keep this fix unchanged.
- The Alfalqi frontend is currently a large, single-file RTL application (`index.html`) with PDF.js/pdf-lib-based workflows and existing text/image/annotation operations.
- The backend already includes PyMuPDF and PDF conversion/OCR dependencies. Do not add duplicate processing stacks without a measured need.

## What BentoPDF has already solved

The upstream BentoPDF repository (AGPL-3.0-only; inspected version 2.8.12) contains a dedicated PDF text editor, not just an annotation overlay:

- `src/js/editcore/app.js`: editor UI/state, paragraph selection, inline editing, formatting controls, undo/redo, object selection and transformations.
- `src/js/editcore/core.js`: PDF editing engine facade, paragraph/run extraction and edit application.
- `src/js/editcore/engine-loader.js`: loads the `bentopdf-pdfium` WebAssembly engine.
- `src/js/editcore/type3surgery.js`, `shadingsurgery.js`, `tagsurgery.js`: compatibility handling for difficult PDF structures and tagged documents.
- `src/js/logic/edit-pdf-text-page.ts` and `src/css/edit-pdf-text.css`: tool lifecycle and editor UI.
- BentoPDF release notes for v2.8.8 describe actual paragraph text editing with live reflow and preservation of fonts/styles where possible.

This is the useful point to build from. Recreating a paragraph editor from scratch would duplicate substantial work.

## Licensing gate — required before copying or bundling BentoPDF code

BentoPDF's own application is AGPL-3.0-only. Its licensing documentation states that modifications deployed as a network-accessible service must provide users access to the complete corresponding source under AGPL-3.0. The upstream application also uses separately licensed components, including PyMuPDF, Ghostscript and CoherentPDF/CPDF; those components retain their own AGPL obligations.

The Alfalqi repository currently has public source, but it does not have a root LICENSE file in the inspected branch. Public visibility alone is not a license grant. Before copying BentoPDF application files or bundling its editor engine, the project owner must explicitly choose to:
1. license the resulting combined/derivative application under AGPL-3.0 and publish the corresponding source to users; or
2. obtain the applicable commercial permission from BentoPDF and separately satisfy all third-party component licenses.

Do not copy BentoPDF source files, binaries, or its custom `bentopdf-pdfium` package into production until this gate is resolved. This is a technical licensing checklist, not legal advice.

## Recommended target architecture

### Keep existing components

| Component | Decision | Responsibility |
|---|---|---|
| PDF.js | Keep | Rendering, text layer, page navigation, search and selection |
| pdf-lib | Keep | Page operations, forms, adding new text/images, export |
| Existing PyMuPDF backend | Keep | Current OCR/conversion and server-side PDF operations |
| Existing Arabic OCR pipeline | Keep | OCR and Arabic text reconstruction |

### Add only after compatibility tests

| Candidate | Use | Important limitation |
|---|---|---|
| BentoPDF editcore + its PDFium WASM engine | Native PDF paragraph/text/image/shape editing | Strongest feature match, but requires AGPL/commercial decision and porting its complete dependency/asset chain |
| Konva.js (MIT) | Selection/drag/resize/rotate for Alfalqi-created overlay objects | Does not edit the original PDF text operators; it is an overlay interaction layer only |
| Fontkit (MIT) | Inspect/embed supported TTF/OTF fonts when generating or editing text | Font shaping, Arabic joining and bidi layout still need a proper shaping/layout implementation and tests |
| qpdf / qpdf-wasm | Inspect, validate, repair and transform PDFs | Not a paragraph text editor; verify the selected build's license and browser compatibility |
| PDFium | Rendering/low-level PDF engine capabilities | PDFium alone is not a ready-made paragraph editor; Bento's editcore adds substantial custom logic |

Do not add Fabric.js and Konva.js together. Choose one overlay interaction framework; Konva is the preferred first prototype because its Transformer supports selection, resize and rotation.

## Integration plan

1. **Preserve PR #40**: merge only after its own regression tests and CI pass. Do not mix unrelated editor code into its narrow Arabic-normalization change.
2. **Licensing and dependency inventory**: add root licensing metadata and third-party notices before vendoring or importing BentoPDF code. Confirm the license of every WASM binary and model separately.
3. **Isolated editor spike**: create a separate route/module for a test-only native-text editor. First evaluate BentoPDF's editcore as a whole, including the PDFium WASM package, font fallback assets, worker files, and compatibility surgery modules. Avoid partial copying of `app.js` without its engine and support files.
4. **Arabic acceptance suite**: test Arabic-only, mixed Arabic/Latin, diacritics, tatweel, embedded/subset fonts, rotated text, columns, ligatures, Type3 fonts, scanned pages, and tagged PDFs.
5. **Overlay editor**: separately prototype Konva for Alfalqi-added text, images, signatures and shapes. Keep overlay objects distinct from original PDF text objects in the document model.
6. **Unified document model**: represent original PDF objects, editable paragraphs, and Alfalqi overlay annotations as distinct object types. Maintain page coordinate transforms, object IDs, font metadata and edit history.
7. **Safe export**: export to a new byte buffer, reopen it with PDF.js and an independent PDF parser, verify searchable/selectable text, and compare rendered pages before replacing the working document.
8. **Rollout**: keep the new native-text editor opt-in until regression and browser tests pass. Retain the current editor as fallback.

## Acceptance criteria

- Original PDF text can be selected and edited as text, not flattened to a bitmap.
- Paragraph reflow does not overwrite adjacent text, images or page artwork.
- Arabic shaping, joining, bidi order, diacritics and embedded fonts remain correct.
- Unsupported/complex text objects are clearly marked non-editable instead of silently corrupted.
- Undo/redo, save, reopen, search, copy and print continue to work.
- No PDF bytes are uploaded unless the user explicitly selects a server-backed feature.
- Existing PDF.js/pdf-lib/PyMuPDF workflows remain covered by regression tests.

## Upstream references inspected

- BentoPDF source: https://github.com/alam00000/bentopdf
- BentoPDF editor core: https://github.com/alam00000/bentopdf/tree/main/src/js/editcore
- BentoPDF text editor release notes: https://github.com/alam00000/bentopdf/releases
- BentoPDF licensing: https://www.bentopdf.com/docs/licensing
- PDF.js: https://mozilla.github.io/pdf.js/
- pdf-lib: https://pdf-lib.js.org/
- Konva: https://konvajs.org/
- qpdf: https://qpdf.readthedocs.io/


## Licensing decision for this development phase

The project owner has chosen AGPL-3.0-only as the target license for this open development phase, with the intent to integrate BentoPDF's AGPL-3.0 editor. The root license file and preliminary third-party register are added in this branch. This is not a claim that the dependency audit or runtime compliance is complete. Before shipping the editor, pin the exact upstream commit and every binary/worker/font asset, preserve notices, and provide users a prominent source-code path for the exact deployed corresponding source.

A future license change cannot relicense upstream BentoPDF or third-party components by itself. Any later alternative/commercial distribution must be evaluated component by component, including whether separate commercial permissions are available.


## Upstream version pin and engine packaging findings

The inspected upstream release is **BentoPDF v2.8.12**, release commit
`f1d685bcf607c904f0c6fb385e8048974a2bc8b0`:
https://github.com/alam00000/bentopdf/commit/f1d685bcf607c904f0c6fb385e8048974a2bc8b0

Its `package.json` declares `bentopdf-pdfium` and `bentopdf-viewer` as local vendored tarballs, not ordinary CDN scripts:
- `vendor/bentopdf-pdfium/bentopdf-pdfium-3f6b6114b166.tgz`
- `vendor/bentopdf-viewer/bentopdf-viewer-3f6b6114b166.tgz`

The editor loader imports `bentopdf-pdfium` as an ES module and resolves `editcore.wasm` relative to the module URL. Therefore, integration must preserve package resolution, WASM URL handling, Vite/static asset copying, and all engine worker/data assets. Copying only the JavaScript editor files or loading a guessed public WASM URL is not a valid integration.

The upstream release package manifest also contains a large dependency graph. Do not copy the entire BentoPDF package manifest into Alfalqi: isolate the editor's runtime dependency closure and its license notices, and keep unrelated tools out of the Alfalqi bundle.
