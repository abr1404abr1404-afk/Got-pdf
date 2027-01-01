# Bundled PDFium engine

This directory contains the production WebAssembly engine used by Got-pdf. It is bundled locally so the editor does not need a third-party CDN to initialize PDFium, and the service worker can cache the engine during installation for offline use.

## Provenance

- Source repository: `abr1404abr1404-afk/bentopdf-pdfium-viewer`
- Source commit: `eec153dd0b77d508f4de164c9839cfa855ae0bac`
- Build mode: production; the test-only `ec_test_set_failpoint` export is excluded
- Required safety APIs: `ec_save_document_for_session` and `ec_document_forget_rollback_failure`

## SHA-256

- `pdfium.js`: `803aa4a52066752daffe77e8933957e79e01f1e98c8c105ca184186c2d52565b`
- `pdfium.wasm`: `f4d1b0bd79f30c839f560a94c8ff45bdc369d92dc1d79e526109246916ef7755`

Retain both `LICENSE` and `LICENSE.pdfium` when redistributing these bundled assets. The first covers the EmbedPDF package; the second contains the PDFium license notice.
