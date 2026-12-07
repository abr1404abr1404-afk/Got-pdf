# Real Arabic PDF conversion validation

**Validation date:** 7 December 2026  
**Validated branch commit:** `59f1f1efe6037140d9a69317e5e3bb420fba8148`  
**Workflow:** [Real Arabic OCR browser end-to-end](https://github.com/abr1404abr1404-afk/Got-pdf/actions/runs/47759570116)  
**Related Python checks:** [push](https://github.com/abr1404abr1404-afk/Got-pdf/actions/runs/47759564105) · [pull request](https://github.com/abr1404abr1404-afk/Got-pdf/actions/runs/47759570179)

## Scope

The end-to-end workflow completed successfully. It exercised the browser OCR flow, Arabic infographic-region OCR/edit persistence, mobile interactions, PDF overlay rotation round-trips, and both Word export paths.

The real-PDF conversion fixture was identified in the job report as a public Dubai government legal PDF from [Dubai Legal Affairs](https://dlp.dubai.gov.ae/). The source document had 16 pages; this validation converted **the first page only**. These figures must not be read as a 16-page conversion result.

## First-page conversion measurements

| Route | Result | Text coverage | Text order similarity | Important note |
|---|---:|---:|---:|---|
| Native layout candidate | Candidate generated | 100.00% | 94.05% | 72 paragraphs; rendered as 2 pages |
| Native merged candidate | Candidate generated | 100.00% | 94.05% | 28 paragraphs; rendered as 1 page; diagnostic marked production-ineligible |
| Formatted `pdf2docx` route | Quality warning | 98.41% | 73.71% | Marked needs-review because order similarity is below 90% |
| Text export to DOCX | Passed | Not scored in this report | Not scored | 1,848 editable characters; RTL Arabic present |
| Scanned-PDF OCR to DOCX | Quality warning | Not reported as coverage | Not preserved | Reading-sequence CER 0.1999; order-preservation flag false |

The native candidates demonstrate promising first-page extraction and ordering metrics, but candidate generation is not production approval. In particular, the merged candidate's diagnostic explicitly reports `production_eligible: false`.

The formatted conversion returned HTTP 200 and produced an editable DOCX, but its text-order similarity of 73.71% correctly triggered a quality warning. The scanned OCR conversion also returned HTTP 200 and produced editable Arabic text, but its reading-order diagnostic remained weak (CER 0.1999; order not preserved). A successful API response is therefore not equivalent to a high-fidelity conversion.

## Synthetic diagnostic matrix

The same workflow also exercised text-only, table, two-column, image, and mixed OCR fixtures. All five cases were reported as converted. Visual comparison was diagnostic and first-page-only; the reported pixel-agreement values ranged from 91.34% (two-column) to 98.98% (table). The workflow explicitly notes that these are not strict SSIM scores.

## Interpretation and next work

1. Preserve the quality-warning behavior; do not downgrade these outcomes to unconditional success.
2. Improve reading-order reconstruction for formatted Arabic and scanned OCR, especially multi-column/table-like content.
3. Expand real-PDF coverage beyond the first page and add more than one independent Arabic source document before claiming general reliability.
4. Keep candidate-generation, API success, text fidelity, reading order, and visual fidelity as separate acceptance dimensions.
5. This conversion validation does **not** establish generic in-place editing of original PDF paragraphs. That capability remains unimplemented.

## Artifacts

The workflow uploaded detailed JSON reports, generated DOCX samples, and browser screenshots as the `real-arabic-ocr-browser-results` artifact attached to the workflow run above. The artifact is retained by GitHub Actions according to repository artifact-retention settings.
