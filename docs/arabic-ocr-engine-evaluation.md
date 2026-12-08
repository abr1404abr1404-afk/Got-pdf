# Arabic OCR engine evaluation

This project keeps model experiments separate from the production API. Do not add large model runtimes to the Render service merely to make an engine appear available.

## Nuqta (optional benchmark)

Nuqta is an Arabic-first OCR library. Its project documents two model sizes, `nuqta-0.8b` and `nuqta-4b`, full-page text/Markdown output, and optional line boxes. Its line-layout mode is currently limited to single-column pages and does not provide word-level boxes. Full-page output is therefore used in this benchmark so the model can use page context.

The library code is Apache-2.0; check the selected model card separately before redistribution or deployment. The larger model and vLLM path need substantial compute, so Nuqta is not a Render runtime dependency.

Install only in an isolated evaluation environment:

```bash
python -m pip install -r requirements-ocr-experiments.txt
python tools/ocr_preprocessing_benchmark.py \
  --manifest benchmarks/arabic/manifest.json \
  --engines tesseract,paddleocr,nuqta,nuqta-lines \
  --nuqta-model nuqta-0.8b
```

For the larger model, use `--nuqta-model nuqta-4b` only on a machine with suitable resources. The benchmark records character error rate (CER), word error rate (WER), runtime and per-sample predictions against the manifest's ground truth.

Nuqta's full-page text result is represented as one page-sized region for text scoring only. The optional `nuqta-lines` benchmark uses the documented `read_lines` API to measure line-level boxes in original-page coordinates. That mode is limited to single-column pages, has no word-level boxes, and may lose roughly 1.7 points of word accuracy compared with full-page reading; it is never routed to multi-column pages or used as a production default.

## Production retry policy

The alternate-threshold Tesseract retry is disabled by default (`OCR_QUALITY_RETRY_ENABLED=false`). In the paired 15-sample Arabic evaluation it attempted five retries, accepted none, and did not change mean CER/WER while increasing mean runtime. Keep it disabled unless a new representative benchmark demonstrates a measurable accuracy gain that justifies the added latency. It can be re-enabled temporarily with `OCR_QUALITY_RETRY_ENABLED=true` for controlled comparison.

## Acceptance rules

- Compare every engine on the same source images and ground-truth transcriptions.
- Include printed pages, scans, decorative headings, low-quality images and handwriting as separate categories.
- Report CER, WER, reading-order error, runtime, failures and empty outputs by category.
- Require at least five distinct clean samples per category before making a recommendation.
- Review page images and bounding boxes manually before changing production defaults.
- A model's published leaderboard score is not a guarantee on this project's files.
- Keep OCR confidence and completeness scores labelled as heuristics, never as measured accuracy.

## PDF-to-Word candidates

The existing native-layout route and pdf2docx route remain the supported candidates. exactdoc is an optional experimental converter for born-digital PDFs only: its current project documentation says RTL support is partial and scans without a text layer are refused. It must be measured against Arabic files and rendered page-by-page before it can influence routing. Do not use it for scanned PDFs or assume its output is production-ready.


## Nuqta Arabic-specialist worker (optional production route)

The paired evaluation in this repository found Nuqta substantially stronger than
Tesseract on the small decorative-Arabic and handwritten subsets, but slower.
It must therefore run as a separately hosted specialist, not inside the small
Render API process.

Deploy `nuqta_worker.py` as a private HTTPS FastAPI service using
`requirements-nuqta-worker.txt`. Set these worker environment variables:

- `NUQTA_MODEL=nuqta-0.8b` (start with the smaller model; evaluate the larger
  model separately on suitable hardware)
- `NUQTA_WORKER_API_KEY=<a long random secret>`

Then set the Got-pdf Render service variables:

- `NUQTA_OCR_URL=https://<your-private-worker-host>`
- `NUQTA_OCR_API_KEY=<the same secret>`
- `NUQTA_OCR_ALL_PAGES=false` (recommended; set true only for a controlled
  benchmark because it increases latency and compute cost)

With the default setting, the API calls Nuqta for Arabic pages with no primary
text, low Tesseract confidence, or a difficult/sparse layout. It compares the
Nuqta candidate with the independent primary OCR candidate and preserves the
existing review signal when engines disagree. The worker returns line boxes
when the optional Nuqta layout API is available; otherwise it falls back to a
page-level text box, which is useful for text recovery but less precise for
editing overlays.

Do not mark Nuqta available until `/api/health` responds successfully and a
real Arabic test image returns non-empty lines. Run the same paired ground-truth
benchmark before making it the default for all pages. Never describe the
heuristic candidate score as OCR accuracy.
