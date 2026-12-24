# Engine capability registry

engine_capabilities.py is the first executable part of the competitive-engine roadmap. The existing read-only document operation planner now consults this registry before accepting adapter names and requires each planned PDF.js, PyMuPDF, or pdf-lib step to match a declared operation.

It declares source-verified boundaries for:
- PDF.js: browser-local rendering, text extraction and read-only structural inspection.
- pdf-lib: browser-local overlays, page assembly and serialization; overlays are not native source-text edits.
- PyMuPDF: server-local structural inspection and guarded isolated object operations.
- Tesseract: local OCR in browser or Python runtimes when the corresponding worker, language data and assets are ready.
- PaddleOCR: experimental optional OCR; excluded from default candidate lists and requires explicit opt-in.

## Safety and interpretation

This is a declarative registry, not an execution engine or live health check. It does not import PDF libraries, dispatch operations, detect installed dependencies, prove a model is loaded, or make a source object editable.

A caller must still check runtime and model readiness, device resource budgets, source fingerprint and revision, object provenance, coordinate conversion, page rotation and crop-box rules, and operation-specific validation with independent PDF round-trip checks.

Unknown engines and undeclared engine/operation pairs fail closed. A browser-local plan can reject server-local adapters. Experimental engines are excluded unless explicitly opted in.

PDFium, qpdf and MuPDF are not registered as integrated adapters merely because they are candidates for future prototypes. Each requires a verified adapter and regression coverage first.

Focused tests: python -m unittest tests.test_engine_capabilities
