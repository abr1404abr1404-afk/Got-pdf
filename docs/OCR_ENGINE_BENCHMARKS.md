# Arabic OCR engine benchmark results

**Last measured:** 2026-11-30  
**Scope:** one authentic Arabic legal-PDF page with an embedded text layer, plus one authentic scanned page without verified ground truth.  
**Important:** a workflow status of `success` means the engine completed the benchmark; it does not mean its OCR quality passed a production acceptance threshold.

## Comparable page: Dubai legal PDF, page 1

CER is character error rate against the PDF's embedded text layer; lower is better. Results are from independent CPU benchmark jobs on the same public PDF page. They are comparable as directional evidence, but the runs are not perfectly controlled repeats.

| Engine / configuration | CER | Runtime | Interpretation |
|---|---:|---:|---|
| Surya OCR 0.22.0 | 16.19% | 75.44 s | Best CER in this single sample; slow |
| EasyOCR 1.7.2 | 19.27% | 22.32 s | Did not beat the Tesseract baseline |
| Tesseract PSM 11 (EasyOCR run) | 19.13% | 1.77 s | Fast baseline |
| Tesseract PSM 6 (EasyOCR run) | 19.41% | 1.58 s | Similar result |
| PaddleOCR PP-OCRv5 Arabic | 21.78% | 35.28 s | Did not beat Tesseract in this sample |
| Tesseract baseline (Paddle run) | 20.77% | 2.04 s | Independent run; not a perfectly controlled repeat |

Surya's CER was 2.94 percentage points lower than the EasyOCR run's PSM 11 baseline, but its per-page runtime was about 43 times longer. This supports further targeted evaluation, not automatic production routing.

## Real scanned page: NOD scan

This fixture has no verified ground-truth transcription, so CER/WER cannot be calculated. Output volume and confidence are not accuracy metrics and must not be used to rank engines.

| Engine / configuration | Runtime | Output observation |
|---|---:|---|
| Surya OCR | 75.44 s | 2,216 characters, 4 lines |
| PaddleOCR PP-OCRv5 Arabic | 37.00 s | 1,634 characters, 21 lines |
| EasyOCR | 31.56 s | 237 words, 21 lines |
| Tesseract PSM 11 | 1.75 s | 1,590 Arabic characters |
| Tesseract PSM 6 | 1.87 s | 1,686 Arabic characters |

These counts differ because engines segment and normalize text differently. They are not a valid accuracy comparison. Obtain a manually verified transcription before making a claim about which engine is best on scans or handwriting.

## Existing paired preprocessing benchmark

The current 15-sample preprocessing corpus showed these mean CER/WER values:

| Variant | Mean CER | Mean WER |
|---|---:|---:|
| Production preprocessing | 39.55% | 61.72% |
| Source image | 40.45% | 60.55% |
| CLAHE | 42.72% | 69.01% |
| Otsu | 44.93% | 70.30% |
| Sharpen | 49.32% | 88.39% |
| Adaptive threshold | 58.90% | 125.16% |

Production preprocessing had the lowest mean CER among these variants, but the mean error remains high. The handwriting sample was especially difficult (source CER 70.48%, WER 100.78%). These are small-corpus averages, not general performance guarantees.

## Engineering decision

1. Keep Tesseract as the lightweight default for clean printed pages.
2. Keep PaddleOCR and EasyOCR experimental until a larger ground-truth corpus demonstrates a consistent quality gain that justifies their latency and resource use.
3. Treat Surya as an optional offline/high-accuracy experiment for now; its current measured latency is unsuitable for automatic use on a small/free web service.
4. Do not claim handwriting recognition: the NOD scan has no verified ground truth, and handwriting claims require a manually verified handwritten corpus.
5. Keep per-page routing conservative. Page-layout heuristics can select a processing strategy, but they do not identify handwriting or guarantee OCR correctness.
6. Before promoting any engine, benchmark at least 30 representative pages across printed Arabic, low-quality scans, multi-column layouts, decorative text, and handwriting, with human-verified ground truth. Report CER, WER, reading-order accuracy, latency, memory, and timeout rate.
7. Evaluate the new Otsu quality-retry pass separately against paired ground truth before treating its heuristic score as an accuracy signal. A higher heuristic score alone must not be interpreted as better OCR.

## Reproducibility

Latest completed comparable benchmark workflow runs:
- Surya: run `46499044710`
- PaddleOCR: run `46499044487`
- EasyOCR: run `46499044711`
- Python/API, responsive UI emulation, frontend static checks, and real PDF-to-DOCX workflow: run `46499044699` (all jobs passed).

The real scanned sample is not ground-truth labeled. No handwriting-accuracy claim is supported by this benchmark.

## Paired quality-retry benchmark (15 verified samples)

The latest CI run (46518413655) compared the production Tesseract pipeline with the same pipeline while disabling only the single Otsu quality-retry pass. Both paths ran against the same 15 paired samples (5 decorative Arabic, 5 handwritten manuscript, 5 printed legal), with reference transcriptions from the fixture manifest.

| Metric | Baseline | With quality retry |
|---|---:|---:|
| Mean CER | 48.31% | 37.40% |
| Mean WER | 103.11% | 64.46% |
| Mean runtime per sample | 4.196 s | 4.845 s |

The retry was attempted on 5/15 samples and accepted on 3/15. CER improved on 3 samples, stayed unchanged on 12, and worsened on none. The measured mean CER delta was -10.92 percentage points and mean WER delta was -38.65 points. Mean latency increased by about 0.65 seconds per sample.

Category detail:
- Decorative Arabic: CER 20.89%, unchanged; no retry was needed.
- Handwritten manuscript: CER 102.86% to 70.11%; WER 237.99% to 122.03%; 3 of 5 samples improved, 2 unchanged. This remains poor handwriting recognition, not a solved capability.
- Printed legal: CER 21.18%, unchanged; no retry was needed.

These results support retaining the single bounded retry for weak pages, but not treating its heuristic score as accuracy. The handwritten subset is small and still has high residual error; all outputs remain subject to human review.

## Engine selection policy: use heavier engines only when warranted

| Engine | Current role | When to use |
|---|---|---|
| Tesseract | Default lightweight OCR; PSM selected by page routing | Clean printed pages and normal fast editing |
| PaddleOCR PP-OCRv5 Arabic | Optional hybrid candidate when explicitly enabled/configured | Difficult layouts where a second independent OCR candidate is available; retain only if validated against ground truth |
| PaddleOCR-VL 1.6 | Separate advanced document-structure action via the optional private worker (PADDLEOCR_VL_URL) | User-requested layout/table/complex-document analysis; it is not silently invoked on every page |
| Surya OCR 0.22.0 | Offline/benchmark-only high-latency candidate | Deliberate batch/high-accuracy experiments, not interactive automatic fallback on the current evidence |
| EasyOCR 1.7.2 | Benchmark-only | Do not select by default; it did not beat the Tesseract baseline in the measured sample |

The existing UI exposes PaddleOCR-VL as an explicit advanced analysis action, with a clear notice that the file is sent to the configured worker only when the user starts the action. The ordinary editable OCR route remains lightweight. Surya is not yet wired into the production request path: its single-sample CER advantage (16.19% vs 19.13% for Tesseract PSM 11) came with roughly 75 seconds of runtime, so an always-on or automatic web fallback would be unsuitable for the current small/free backend. Promote it only after a separately hosted worker and a broader paired corpus demonstrate reliable gains and acceptable latency.

## Automatic per-page candidate arbitration

The production hybrid route now evaluates the available Tesseract and optional PaddleOCR candidates plus their deduplicated ensemble. It selects the candidate with the strongest explainable completeness signal, preferring the ensemble when it is within four heuristic points of the strongest individual result so complementary lines are not discarded. Text disagreement between Tesseract and PaddleOCR below 0.55 normalized sequence similarity raises a human-review flag. The API response exposes the selected candidate, per-candidate heuristic signals, agreement, and review recommendation.

These scores are explicitly **not accuracy estimates** and are not substitutes for CER/WER against verified references. Surya and EasyOCR remain benchmark-only and are reported as unavailable in the production OCR route; PaddleOCR-VL remains a separately configured advanced layout-analysis service. This avoids silently claiming an engine is installed or routing documents to an engine that is not actually connected.


## Paired handwritten Arabic pages: PP-OCRv5 vs EasyOCR vs Tesseract (2026-12-04)

A live CI benchmark downloaded the same five source pages and paired reference
transcriptions from the public Muharaf Arabic handwriting dataset. Each engine
used its own standard image resize and line-order reconstruction; the source
images and references were the same, but preprocessing was not pixel-identical.
CER is lower-is-better.

| Engine | Mean CER | Per-page CER | Mean latency per page |
|---|---:|---|---:|
| PaddleOCR PP-OCRv5 Arabic | 47.63% | 53.87%, 34.16%, 49.37%, 54.89%, 45.86% | 29.4 s |
| EasyOCR Arabic | 57.07% | 52.20%, 53.43%, 67.93%, 57.10%, 54.67% | 32.1 s |
| Tesseract PSM 6 baseline | 85.22% | 88.92%, 78.54%, 86.08%, 92.11%, 80.45% | 1.4 s |

PaddleOCR reduced mean CER by about 44% relative to the Tesseract PSM 6 baseline
on this small corpus. It is the strongest tested candidate so far for these
handwritten samples, but a mean CER of 47.63% is still not acceptable for
unreviewed extraction. EasyOCR also improved on Tesseract but was weaker than
PaddleOCR. Keep both specialist engines optional; do not automatically accept
their outputs. The first browser handwriting sample measured 80.42% CER with
the current multi-pass Tesseract UI path and edit persistence succeeded.

The five-page sample is too small to claim general handwriting performance.
Expand to more writers, handwriting styles, image quality levels, and verified
transcriptions before considering automatic routing or a production quality
claim. Benchmark reports are produced by workflows
`47342961521` (PaddleOCR) and `47342763311` (EasyOCR).


## Re-run on 2026-12-04: five paired handwriting pages and real scans

The latest live runs are `47347211283` (PaddleOCR) and `47347211039`
(EasyOCR). Both downloaded five images with paired handwritten Arabic
transcriptions from the same Muharaf dataset. The source pages and references
match, but each script uses its own bounded resize and line reconstruction, so
cross-engine differences are directional rather than a perfectly identical
preprocessing experiment.

| Engine | Mean CER on 5 handwriting pages | Mean OCR latency | Printed Dubai PDF page CER |
|---|---:|---:|---:|
| PaddleOCR PP-OCRv5 Arabic | 47.63% | 25.59 s | 21.78% |
| EasyOCR 1.7.2 | 57.07% | 16.51 s | 19.27% |
| Tesseract PSM 6 baseline in Paddle run | 85.22% | 1.56 s | 20.77% |
| Tesseract PSM 6 baseline in EasyOCR run | 87.05% | 1.81 s | 19.41% |

On the five handwritten pages, PaddleOCR is the strongest candidate in this
small sample, with EasyOCR second and Tesseract substantially worse. However,
PaddleOCR takes roughly 16 times as long as its Tesseract baseline and still
has nearly one character error in two. That is not suitable for unattended
handwriting transcription. On the printed legal page, PaddleOCR does not beat
Tesseract; EasyOCR is effectively tied and slightly worse in its own run.
Keep Tesseract as the fast printed-page default and keep PaddleOCR as an
optional, human-reviewed candidate for difficult pages only.

The same live runs also exercised an authentic NOD scanned TIFF without
verified transcription. Those outputs demonstrate that all three engines
execute on a real scan, but they cannot establish accuracy. Do not rank their
scan outputs by character count, line count, or confidence.

The browser E2E run `47347211056` passed real PDF and image OCR, infographic
text edit/save, the exact `المجلس` RTL regression, mobile zoom and floating
toolbar, and PDF-to-Word export paths. Its measured CER was 16.83% for the
public Dubai PDF and 19.27% for its raster image counterpart, both marked
`needs_review`. The handwritten browser sample remained poor at 80.42% CER;
edit persistence passed, but handwriting recognition is not solved.

PDF-to-Word results from the same run:
- Native hybrid full-document export: 16/16 pages, 100% text coverage and
  precision, 1.39% reading-sequence CER, with the expected source page size.
- `pdf2docx` formatted export: quality warning; 98.65% text coverage,
  99.32% precision, 73.9% text-order similarity, 39.61% reading-sequence CER.
- Scanned OCR-to-DOCX: quality warning; 19.99% reading-sequence CER and
  reading order not preserved.
- Plain text-to-DOCX export completed successfully with editable RTL text.

These are measured outcomes on the stated fixtures, not blanket quality
guarantees. Keep warning labels and human review for low-quality OCR and
reconstructed DOCX output.


## Independent repeat on 2026-12-04 (latest artifacts)

A later set of independent CI jobs reran PP-OCRv5 and EasyOCR against the same five paired Muharaf handwriting pages, the Dubai Government legal PDF page, and the public NOD scan. These reports are separate from the earlier 473472* run and supersede its latency figures for this repeat. CER is comparable only where a paired reference exists.

| Engine | Mean CER, five handwriting pages | Per-page CER | Mean per-page OCR time |
|---|---:|---|---:|
| PaddleOCR PP-OCRv5 Arabic | 47.63% | 53.87%, 34.16%, 49.37%, 54.89%, 45.86% | 42.42 s |
| EasyOCR 1.7.2 | 57.07% | 52.20%, 53.58%, 67.93%, 57.10%, 54.67% | 19.41 s |
| Tesseract PSM 6 (Paddle run) | 85.22% | 88.92%, 78.54%, 86.08%, 92.11%, 80.45% | 2.33 s |
| Tesseract PSM 6 (EasyOCR run) | 87.05% | 85.89%, 85.55%, 90.72%, 87.70%, 85.39% | 2.23 s |

On the printed Dubai legal page, CER was 21.78% for PaddleOCR, 19.27% for EasyOCR, and 20.77% for the Tesseract baseline executed in the Paddle run. Thus neither specialist engine showed a decisive printed-page advantage. The NOD scan completed in all engine runs, but has no verified transcription and therefore has no defensible CER ranking.

The repeat strengthens the case for PaddleOCR as an optional handwriting candidate, but its mean handwriting CER remains 47.63% and its mean page latency is about 42 seconds. EasyOCR is faster in this repeat but has higher handwriting error. Keep the fast Tesseract path for printed documents, allow PaddleOCR only as a slower review candidate where configured, and never auto-accept handwriting output. These five pages are still too few to establish general performance.

Latest repeat artifacts: PaddleOCR run `47383463054` (artifact `15867555834`); EasyOCR run `47383462996` (artifact `15866932008`). Browser E2E run `47383435872` passed on the immediately preceding PR commit; the later browser run on head `8556458f` was cancelled and has been queued for a job-only rerun. Do not treat that cancelled run as a failure or a pass.

The PDF-to-Word real-file benchmark in the successful browser run found the 16-page native-hybrid export had 422 paragraphs, 1.39% reading-sequence CER, and preserved reading order. The one-page `pdf2docx` route showed 9.17% CER on the fixture's first page and preserved the source table structure, while a separate scanned OCR-to-DOCX output showed 19.99% reading-sequence CER and failed the reading-order gate. These results are not directly interchangeable because they test different conversion paths and source conditions. Keep native-hybrid opt-in/conservatively gated; do not globally replace `pdf2docx` until table, image, multi-column, and scanned layouts pass a broader round-trip matrix.

## Live rerun — 4 December 2026

Workflow runs on commit `92b63c4a` used the same five paired Muharaf handwritten Arabic samples for PaddleOCR PP-OCRv5 Arabic and EasyOCR. Each engine completed all five samples; completion is not an accuracy pass.

| Engine | Mean CER (5 handwritten samples) | Mean runtime/sample |
|---|---:|---:|
| PaddleOCR PP-OCRv5 Arabic | 47.63% | 31.28 s |
| EasyOCR 1.7.2 | 57.10% | 20.80 s |
| Tesseract PSM 6, Paddle benchmark run | 85.22% | 1.39 s average |
| Tesseract PSM 6, Easy benchmark run | 87.05% | 2.02 s average |

PaddleOCR had the lower mean CER on this five-sample handwriting set, but 47.63% CER is still far too high for unattended transcription. EasyOCR was faster but less accurate on these samples. The Tesseract handwriting baselines were substantially worse. These results justify keeping PaddleOCR as an optional review candidate for handwriting, not presenting it as reliable handwriting recognition.

On the embedded-text Dubai legal PDF page in the same rerun:
- PaddleOCR PP-OCRv5 Arabic: 21.78% CER, 35.18 s.
- Tesseract baseline in the Paddle run: 20.77% CER, 1.39 s.
- EasyOCR: 19.27% CER, 29.78 s.
- Tesseract PSM 11 and PSM 6 in the EasyOCR run: 19.13% and 19.41% CER respectively.

The independent workflow runs are directional comparisons, not a perfectly controlled same-process race. The small CER differences on printed text do not justify routing every printed page through a 20–35 second model. Keep Tesseract as the fast printed-text default; allow optional engines only when configured and make uncertain output reviewable.

The real browser E2E run also exercised real PDF/image OCR, infographic-region OCR with edit persistence, the Arabic initial-alif regression case, mobile zoom/floating toolbar behavior, and both Word-export paths. All browser steps completed successfully. The real handwritten OCR sample was explicitly classified `poor` (80.42% CER) and the printed legal page was `needs_review` (19.27% CER); edit persistence passing means edits were saved, not that recognition was accurate.

Workflow evidence:
- Python/API and responsive UI rerun on the current PR head: `47413307018`
- Real browser OCR, editing, mobile zoom and Word-export rerun: `47413306488`
- PaddleOCR real-document benchmark rerun: `47413307089`
- EasyOCR real-document benchmark rerun: `47413306567`
- PaddleOCR worker contract CI: `47413306698`
- PaddleOCR container smoke test: `47413307080`



## Independent repeat on 2026-12-04 (runs 47442694603 and 47442694723)

Both independent jobs completed successfully on the same five paired Muharaf
handwriting images, the same Dubai Government legal PDF page, and the same
public NOD scanned TIFF. The jobs establish that the engines ran and produced
outputs; the paired handwriting references establish CER only for those five
handwriting samples. The NOD TIFF has no verified transcription in this
benchmark, so its output cannot be scored for accuracy.

| Engine | Mean CER, five handwriting pages | Per-page CER | Mean handwriting latency |
|---|---:|---|---:|
| PaddleOCR PP-OCRv5 Arabic 3.7.0 | 47.63% | 53.87%, 34.16%, 49.37%, 54.89%, 45.86% | 19.14 s |
| EasyOCR 1.7.2 | 57.07% | 52.20%, 53.43%, 67.93%, 57.10%, 54.67% | 32.34 s |
| Tesseract baseline in Paddle run | 85.22% | 88.92%, 78.54%, 86.08%, 92.11%, 80.45% | about 1.68 s |
| Tesseract baseline in EasyOCR run | 87.05% | 85.89%, 85.55%, 90.72%, 87.70%, 85.39% | about 2.23 s |

On the printed Dubai legal PDF page, PaddleOCR measured 21.78% CER at 24.02 s,
while its Tesseract comparison measured 20.77% at 1.56 s. EasyOCR measured
19.27% at 46.99 s; its Tesseract PSM 11 and PSM 6 comparisons measured 19.13%
and 19.41%, respectively. These one-page values do not establish a universal
ranking, but they provide no evidence that the heavier engines should replace
Tesseract for clean printed legal text.

The handwriting repeat confirms PaddleOCR as the best of these three tested
candidates on this small paired set, but 47.63% CER remains far too high for
unreviewed transcription. EasyOCR is both less accurate and slower in this
repeat. Keep Tesseract as the fast printed-text baseline; keep PaddleOCR
optional and require user review for handwriting. Do not describe either
specialist engine as solving handwriting recognition.

The real NOD TIFF was processed successfully by both jobs, but its lack of
ground-truth text means it is an execution test only. Do not infer accuracy
from returned character counts, confidence values, or visual plausibility.
