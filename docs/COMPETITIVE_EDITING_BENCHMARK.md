# Got PDF — Competitive Editing Benchmark

**Status:** proposed product and engineering acceptance benchmark. No comparative win, universal compatibility, or completed feature is claimed by this document.

## Product ambition

The goal is to make Got PDF a leading editor for difficult real-world documents, not merely to match a checklist. "Edit any text" means one consistent user experience that detects the source type and chooses an honest, validated edit path. It does not mean silently promising that every font, scan, or background can be reconstructed perfectly.

We will compare Got PDF against selected established PDF editors (including Adobe Acrobat and other relevant desktop/web editors) using the same lawful, anonymized fixture set, same edit tasks, same output checks, and recorded software versions. Do not publish a superiority claim until the benchmark has been run reproducibly.

## Uploaded reference cases

The following user-provided samples are represented by descriptions and expected checks only. Do not commit the uploaded files, student names, personal records, or unredacted QR/meeting details to the public repository.

### Case P — Arabic educational meeting poster (previous image)

- Type: raster image / poster-style design.
- Content structures: Arabic headline and subtitle, date line, two meeting rows, time ranges, institutional branding, decorative shapes, and two QR-code regions.
- Required tasks: replace headline and subtitle; change date; change one meeting time; preserve typography, spacing, gradient/pill shapes, logos, and image composition; regenerate QR only from explicitly supplied target URLs.
- Acceptance: exact requested text; Arabic shaping and RTL alignment; no visible remnants of old text; no damage outside selected regions; QR decode equals the supplied URL byte-for-byte. Never synthesize QR patterns with an image model.

### Case A — one-page Arabic attendance report PDF (uploaded reference)

- Inspected structure: one A4-sized page (595.28 × 841.89 pt), zero extractable text characters, one embedded raster image (2481 × 3508 px), no vector drawings, no page rotation.
- Classification: image-only/scanned-style PDF, not a native-text PDF. This is a high-value OCR + table + localized image-reconstruction case.
- Visible structures: school/ministry header and logo, date and class line, attendance summary strip, a right-to-left table with student-name and attendance-status columns, alternating row backgrounds, colored status pills, and signature labels.
- Required tasks: identify a selected row/cell without confusing adjacent rows; edit one synthetic/anonymized name and one status; preserve all other rows and counts; maintain column alignment, row heights, alternating fills, colored status pills, Arabic text direction, and header/footer.
- Privacy: the original contains student information. Use only a redacted derivative with synthetic names and altered identifying details in automated tests and public benchmark artifacts. Keep the original local to the user's device; do not upload it to CI, external OCR services, or public issue/PR attachments.

## Required fixture suite

A robust release suite must include, at minimum:

1. Native-text PDF with embedded Arabic font and simple text runs.
2. Native-text PDF with missing/subset font, multiple text runs, ligatures, and mixed RTL/LTR.
3. Raster-only PDF containing the anonymized attendance-table pattern.
4. Raster-only poster containing the anonymized poster pattern and synthetic QR destinations.
5. Mixed page containing native text, a raster image, annotations, and vector shapes.
6. Complex photographic/textured background, table lines intersecting text, low-resolution scan, skew, and mild compression artifacts.
7. Multi-page documents with CropBox, rotation, links, form fields, comments, and embedded images.

Each fixture must have a machine-readable ground-truth manifest: source type, target text, bounding boxes, language/direction, font/style when known, allowed visual-change masks, protected regions, expected searchable text, and preservation invariants. Store no personal data in fixtures.

## Benchmark task protocol

For every engine and every fixture, perform the same tasks:
- Select a target by click, text search, or region selection.
- Replace a short phrase with same-length and different-length Arabic text.
- Replace a date and a numeric time value.
- Edit one table cell without changing neighboring cells.
- Save to a new file, close it, reopen it independently, and verify the result.
- Undo and redo; verify both visual and semantic state.
- Repeat with a mixed Arabic/English string and with a font unavailable on the test device.

Record the engine/version, OS/device profile, runtime, network state, settings, operation type (native edit / raster reconstruction / overlay), warnings, and output hash. Compare identical input and tasks; never compare different source quality or settings.

## Metrics and proposed release gates

These are targets to validate, not current performance claims.

| Dimension | Measurement | Minimum release gate |
|---|---|---|
| Correct selection | Selected object/region matches ground truth | ≥ 99% on supported fixtures; ambiguous selection must ask |
| OCR text fidelity | Character error rate (CER), word error rate (WER), field exact-match | Report per script and field; critical table fields require exact match before silent commit |
| Arabic quality | Shaping, joining, diacritics, RTL/LTR ordering | Zero critical ordering/joining defects in supported test set |
| Native edit integrity | Original text objects changed and remain searchable/selectable | 100% of cases labeled "native edit" |
| Raster reconstruction | Old text remnants, new text match, local background damage | No visible old text; no damage outside allowed mask |
| Layout fidelity | Bounding-box displacement, line wrap, baseline, style delta | Within fixture-specific tolerance; report all outliers |
| Preservation | Pages, non-target text, images, links, QR, forms, annotations, metadata | Zero unexplained loss or mutation |
| Reliability | Save/reopen, undo/redo, rollback | 100% pass for release-supported operations |
| Privacy | Network requests and telemetry inspection | No source document leaves device unless user explicitly chooses a disclosed remote service |
| Performance | End-to-end latency by device profile and page size | Publish P50/P95 by device tier; never hide timeouts or fallback |
| Accessibility | Keyboard selection, zoom, contrast, screen-reader labels | No blocker in supported workflows |

For OCR, report character and word error rates separately for Arabic, English, digits, and mixed-direction fields. A high aggregate score must not hide a poor Arabic or numeric result. Do not silently commit a low-confidence attendance name, status, date, amount, or identifier; require confirmation.

## Competitive comparison

- Compare at least one current version of Adobe Acrobat and two other relevant editors on the same fixture/task set.
- Use public product versions and documented settings; do not infer competitor capabilities from marketing pages alone.
- Report wins, losses, unsupported operations, crashes, warnings, latency, and manual intervention.
- Publish raw anonymized measurements and repeatability instructions.
- A "best" claim must be scoped (for example, "best tested Arabic raster-table editing on this fixture suite") and supported by repeatable evidence. Never claim "better than every program" without comprehensive evidence.

## User-facing behavior

- One selection interaction across source types.
- Clear labels: "Edit original PDF text", "Reconstruct text in image", "Add overlay", or "Needs review".
- Preview before commit, with a before/after comparison and confidence/warning details.
- Preserve original bytes; save a new file.
- If background reconstruction or font matching is uncertain, explain the limitation and do not silently destroy content.
- Keep processing local by default, consistent with the existing local-only OCR policy.

## Current implementation boundary

The repository already contains OCR quality/routing components, a preview-only raster text-removal helper, an experimental PDFium native-text adapter restricted to simple ASCII/LTR, and a capability manager that intentionally does not register that prototype. These are foundations, not a universal editor. The uploaded attendance PDF is not evidence of native PDF text editing because it contains only a raster image.

## Engineering sequence

1. [In progress] A deterministic synthetic fixture generator now creates an Arabic attendance-table image plus image-only PDF, an Arabic poster image, and ground-truth target boxes. It uses synthetic labels only and requires a local Arabic font with Pillow/libraqm; its QR blocks are explicitly non-scannable placeholders.
2. Add deterministic OCR/selection tests for Arabic table cells, status pills, poster headings, and preservation of protected regions. The generator is not an OCR accuracy result; ground-truth fixtures still need engine-level evaluation.
3. Turn raster cleanup from preview-only into a staged, reversible edit transaction; require local visual validation and explicit confirmation when uncertain.
4. Add a real new-buffer PDF writer and independent reopen/semantic/visual validation.
5. Extend native PDF editing beyond the ASCII-only prototype only after Arabic shaping, mixed-direction text, font preservation, and paragraph layout pass their own tests.
6. Run the same benchmark tasks against competitor versions; publish results before making comparative claims.

## Definition of done

A supported edit is complete only when the selected target is correct, the requested text is exact, Arabic rendering is correct, protected content is unchanged, output reopens independently, search/copy behavior matches the declared operation type, and undo/redo/rollback pass. Any unverified path must be labeled as a preview, overlay, OCR-derived reconstruction, or unsupported operation—not as successful native editing.


## Staged raster edit milestone

The raster cleanup helper now exposes `stage_text_removal` and
`validate_staged_text_removal`. A stage is bound to a SHA-256 digest of the
source pixels and the candidate pixels, includes the selected bounding box,
and is explicitly marked `persisted: false`. Validation rejects stale source
images, candidate tampering, malformed geometry, or any changed pixels outside
the selected region. This is still a raster preview stage only: it does not
insert replacement text, write a PDF, or commit a user-visible document edit.


### Arabic raster replacement preview milestone

A non-persistent `stage_text_replacement` prototype now composes the cleanup
preview with replacement text using a caller-supplied local font and Pillow's
libraqm shaping. It supports explicit RGB color and left/center/right alignment,
fits text to the selected box, rejects missing local fonts and unreadable fits,
and requires explicit opt-in for removal previews flagged as risky. Its validator
binds the candidate to the source-pixel digest and verifies that pixels outside
the selected rectangle are unchanged.

This is an image-level preview only. It does not preserve the original image
text as searchable PDF text, match the original font automatically, repair
complex backgrounds reliably, or write/commit a PDF. It must not be described
as complete PDF text editing.
