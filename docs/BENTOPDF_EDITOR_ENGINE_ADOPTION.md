# Superseded: BentoPDF editor-engine adoption plan

The project direction has changed. Alfalqi will **not** adopt BentoPDF as a codebase or depend on its full application architecture. The feature branch does contain an isolated, pinned EditCore snapshot for evaluation; this is not approved for default runtime use.

Use the independent architecture and capability plan instead:

- [Alfalqi independent PDF engine and product strategy](./ALFAQI_INDEPENDENT_PDF_ENGINE_STRATEGY.md)

BentoPDF remains a capability reference. The existing vendored snapshot and its separate PDFium viewer reference are documented in `THIRD_PARTY_NOTICES.md`; review their AGPL-3.0 terms and upstream provenance before enabling or distributing them. New Alfalqi-owned model and preview code must remain independent of this snapshot.
