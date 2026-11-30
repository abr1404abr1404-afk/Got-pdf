# Arabic OCR engine benchmark results

**Last measured:** 2026-11-30  
**Scope:** one real Arabic legal-PDF page with an embedded text layer, plus one real scanned page without trusted ground truth.  
**Important:** a workflow status of `success` means the engine completed the benchmark; it does not mean its OCR quality passed a production acceptance threshold.

## Comparable page: Dubai legal PDF, page 1

CER is character error rate against the PDF's embedded text layer; lower is better.

| Engine / configuration | CER | Runtime | Interpretation |
|---|---:|---:|---|
| Surya OCR | 16.19% | 134.11 s | Best CER in this single sample; very slow |
| EasyOCR | 19.27% | 46.69 s | Did not beat the Tesseract baseline |
| Tesseract PSM 11 (EasyOCR baseline) | 19.13% | 2.18 s | Fastest measured baseline |
| Tesseract PSM 6 (EasyOCR baseline) | 19.41% | 1.90 s | Similar quality, slightly faster |
| PaddleOCR | 21.78% | 31.01 s | Did not beat Tesseract in this sample |
| Tesseract baseline (Paddle run) | 20.77% | 1.49 s | Independent run; do not compare as a perfectly controlled repeat |

The Surya result is about 2.94 percentage points lower CER than the EasyOCR run's PSM 11 baseline, but takes roughly 62 times as long. This is evidence for further targeted evaluation, not enough evidence to make Surya the default production engine.

## Real scanned page: NOD scan

This fixture has no verified ground-truth transcription, so CER/WER cannot be calculated. Output volume and confidence are not accuracy metrics and must not be used to rank engines.

| Engine / configuration | Runtime | Output observation |
|---|---:|---|
| Surya OCR | 134.11 s | 2,216 characters, 4 lines |
| PaddleOCR | 32.12 s | 1,634 characters, 21 lines |
| EasyOCR | 64.86 s | 237 words, 21 lines |
| Tesseract PSM 11 | 2.25 s | 2,525 characters |
| Tesseract PSM 6 | 2.23 s | Alternative layout output |

These counts differ because engines segment and normalize text differently. They are not a valid accuracy comparison. Obtain a manually verified transcription before making a claim about which engine is best on scans or handwriting.

## Engineering decision

1. Keep Tesseract as the lightweight default for clean printed pages.
2. Keep PaddleOCR and EasyOCR experimental until a ground-truth scan corpus demonstrates a consistent quality gain that justifies their latency and resource use.
3. Treat Surya as an optional offline/high-accuracy experiment for now; its current measured latency is unsuitable for automatic use on a small/free web service.
4. Do not claim handwriting recognition: neither fixture is a verified handwritten-Arabic benchmark.
5. Keep per-page routing conservative. Page-layout heuristics can select a processing strategy, but they do not identify handwriting or guarantee OCR correctness.
6. Before promoting any engine, benchmark at least 30 representative pages across printed Arabic, low-quality scans, multi-column layouts, decorative text, and handwriting, with human-verified ground truth. Report CER, WER, reading-order accuracy, latency, memory, and timeout rate.

## Reproducibility

Latest benchmark workflow runs:
- Surya: run `46407175048`
- PaddleOCR: run `46407174992`
- EasyOCR: run `46407175018`

The CI run on the same PR head passed 230 Python tests, frontend static checks, and UI device-emulation checks. The real-document benchmark jobs completed successfully, but their current dataset is too small for a production-quality claim.
