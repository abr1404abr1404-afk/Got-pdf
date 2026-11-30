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
