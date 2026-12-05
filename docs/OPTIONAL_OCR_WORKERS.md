# Optional OCR specialist workers

PaddleOCR, Surya, EasyOCR, and Muharaf are independent, opt-in HTTPS services. They are not installed
inside the Render web process. They are called only for difficult page profiles:
enhanced scans, sparse/decorative text, and complex layouts.

## Worker API contract

- GET /api/health returns JSON with ok=true.
- POST /api/ocr/image accepts multipart file (PNG), language, and engine.
- Optional bearer-token authentication is supported.
- Return JSON: {"lines":[{"text":"...","confidence":0..100,"bbox":[x0,y0,x1,y1]}]}.
- Bounding boxes must use coordinates from the submitted image.
- Do not log uploaded document contents; use TLS, authentication, size limits,
  and bounded concurrency.

## Render environment variables

- PADDLEOCR_REMOTE_URL: HTTPS origin for the PP-OCRv5 Arabic worker.
- PADDLEOCR_REMOTE_API_KEY: bearer token for PaddleOCR (secret).
- SURYA_OCR_URL: HTTPS origin for the Surya worker.
- SURYA_OCR_API_KEY: bearer token for Surya (secret).
- EASYOCR_OCR_URL: HTTPS origin for the EasyOCR worker.
- EASYOCR_OCR_API_KEY: bearer token for EasyOCR (secret).
- OPTIONAL_OCR_WORKER_TIMEOUT: seconds; default 45, maximum 90.
- OPTIONAL_OCR_ALL_PAGES: set true only for controlled evaluation to run configured specialist workers on every page, including handwriting samples; default false.

Leave URLs empty to disable the optional engine. Never put API keys in the
frontend or commit them. Deploy one worker per engine, then configure its URL
and secret on the Got-pdf API service.

## Routing and limitations

Clean dense printed pages remain on the fast Tesseract path. Current visual
heuristics cannot reliably identify handwriting, so a handwritten page is not
guaranteed to trigger either specialist engine. Returned results are compared
with available candidates; disagreement triggers review. Candidate scores are
heuristic review signals, not calibrated accuracy probabilities.

This repository adds the API integration contract but does not provision or
deploy external model hosting. The primary OCR path remains usable if a worker
is absent, slow, or unavailable.


## PP-OCRv5 Arabic worker

A separate CPU worker is available at `services/ocr-worker/Dockerfile.paddleocr`.
It uses PaddleOCR PP-OCRv5 Arabic and implements the existing authenticated
`/api/ocr/image` contract. It is intended for difficult Arabic handwriting and
scan cases, not as an unconditional replacement for the fast Tesseract path.

Build and deploy the worker separately, then configure the Got-pdf API service
with `PADDLEOCR_REMOTE_URL` and secret `PADDLEOCR_REMOTE_API_KEY`. The existing
`OCR_MODE=hybrid` route can then use PaddleOCR where its page-routing plan
selects it. Keep `OPTIONAL_OCR_ALL_PAGES=false` outside controlled evaluation.
The worker's health response reports whether the model is loaded and whether
worker authentication is configured.

A five-page paired Muharaf handwritten Arabic benchmark measured mean CER:
PP-OCRv5 Arabic 47.63%, EasyOCR 57.10%, and Tesseract PSM 6 85.22%. The latest
EasyOCR run reported per-page CERs of 52.20%, 53.58%, 67.93%, 57.10%, and 54.67%
(mean 57.096%). PaddleOCR was strongest of these three on this small paired
sample, but 47.63% CER is still not production-grade handwriting accuracy.
All engines remain review-assisted; do not treat confidence scores as accuracy
or automatically accept their output.

## Muharaf Arabic handwriting recognizer

Muharaf is a **line-level recognizer**, not a full-page OCR/layout detector. The
Got-pdf integration therefore treats it as a specialist candidate only. Its
separately hosted worker receives the full page image, performs line detection
and cropping, runs the recognizer on each crop, and returns each recognised
line with a page-coordinate bounding box using the same JSON response contract
above. A worker that returns text without valid line boxes is rejected by the
normalizer and cannot be fused safely with the other engines.

Configure these API-service variables only after deploying and testing a
compatible HTTPS worker:

- MUHARAF_OCR_URL: HTTPS origin for the page-segmentation + Muharaf recognition worker.
- MUHARAF_OCR_API_KEY: optional bearer token (store as a secret).

The candidate is considered on pages routed through the handwriting-preserving
or specialist path. The current page heuristics are not a reliable handwriting
classifier, so this is a conservative trigger, not a guarantee that every
handwritten page will be sent to Muharaf. It remains one candidate in the
multi-engine region fusion; it does not replace Tesseract, PaddleOCR, Surya, or
EasyOCR. Conflicting line readings remain flagged for review.

The published Muharaf headline CER of 13.31% is reported for its full decoding
and reranking pipeline on 1,334 test lines. The backbone with greedy decoding
is reported around 17.0% CER. Neither number is a Got-pdf benchmark result.
The model expects reasonably segmented lines and is trained for Muharaf-style
handwriting; it is not a general full-page OCR solution. Benchmark line
detection separately from line recognition, and evaluate on independent
documents before considering production use.


## Experimental Muharaf worker implementation

An isolated CPU worker prototype now lives in `services/muharaf-worker/`. Build it
as a separate Docker service with `services/muharaf-worker/Dockerfile`, then expose
it through HTTPS and configure `MUHARAF_OCR_URL` plus secret
`MUHARAF_OCR_API_KEY` on the Got-pdf API service. The worker requires
`OCR_WORKER_API_KEY` on its own service. It downloads the published backbone
lazily on the first OCR request; the full published 13.31% CER reranking pipeline
is not included, so this prototype uses the documented greedy recognizer.

Important limitations: the page-to-line detector is an experimental OpenCV
horizontal-projection segmenter, not a trained handwriting layout detector.
Its current tests use synthetic line bands and verify basic separation only;
they do not establish line-detection recall or accuracy on real handwriting.
The backbone helper does not expose calibrated line confidence, so the worker
returns confidence 0 rather than inventing a score. The Muharaf route must remain
review-assisted and disabled until independent real-page tests quantify line
detection precision/recall, line-level CER/WER on identical crops, and end-to-end
page CER/WER. This worker is separate from the main Render API and is not
deployed or enabled by this repository change.

## Latest CI quality audit (2026-12-05)

The current PR validation completed successfully at the workflow level. This is
not equivalent to production-grade recognition quality. The real-browser OCR
suite reported:

- Real PDF review/edit flow: CER 16.83%, quality band `needs_review`.
- Real image review/edit flow: CER 19.27%, quality band `needs_review`.
- Authentic handwritten Arabic manuscript: CER 80.42%, quality band `poor`.
- The Arabic initial-alif regression check passed, and the zoom interaction
  check passed. These validate those specific flows, not general OCR accuracy.

The latest preprocessing/retry comparison also does not justify unconditional
retry replacement: on the paired handwritten set, baseline mean CER was
48.75% and retry mean CER was 49.53% (retry worsened mean CER by 0.78 percentage
points; two samples improved and one worsened). Keep retry candidates as
reviewable alternatives rather than silently replacing the baseline result.

PDF-to-DOCX live conversion tests returned successful HTTP responses, but the
quality report still contains `quality_warning` cases. Observed reading-sequence
CER included 1.40% on a good case and 39.61% / 19.99% on weaker cases. Therefore
conversion success must not be presented as layout fidelity: retain the
quality report, warn on weak reading order, and keep the native/PDF2DOCX routing
under evaluation until table, reading-order, and visual-layout tests pass on a
broader independent corpus.

The Muharaf worker container check verifies image build, health response, and
HTTP 401 for an unauthenticated OCR request only. It deliberately confirms that
the model is still lazy-loaded; it does not prove model inference or real-page
line segmentation. Do not configure its URL in production until annotated
real-page line-box precision/recall and recognition CER/WER have been measured.

### Detailed paired benchmark from the latest CI run

The 2026-12-05 real-document jobs completed successfully and published these
per-sample handwritten Arabic CER values against the paired transcriptions:

- PaddleOCR: 53.87%, 34.16%, 49.37%, 54.89%, 45.86% (mean 47.63%).
- EasyOCR: 52.20%, 53.43%, 67.93%, 57.10%, 54.67% (mean 57.07%).

This is a small five-image set, not a representative production benchmark. On
this set PaddleOCR has the lower mean CER, but individual samples vary and its
mean error remains too high for automatic unreviewed text replacement. Keep
both engines in the hybrid candidate pool and expose conflicting alternatives
for user review.

The latest end-to-end run also measured 16.83% CER on the tested real PDF flow,
19.27% on the tested printed-image flow, and 80.42% on the authentic handwritten
manuscript. The 80.42% case remains a clear failure for automatic handwriting
recognition even though the browser flow itself completed.

For the tested legal PDF-to-DOCX case, the native-hybrid candidate reported
9.17% text CER and 1.40% reading-sequence CER, while the formatted pdf2docx
candidate reported 35.89% text CER and 39.61% reading-sequence CER. A scanned
PDF OCR-to-DOCX case reported 19.99% reading-sequence CER. These are per-case
measurements, not universal engine rankings; native reconstruction can lose
layout features or tables, so do not globally switch the default converter from
this single comparison. Use these values as regression targets and expand the
corpus to cover tables, images, multi-column pages, and scans.

The preprocessing comparison evaluated five configurations on 15 samples.
For Tesseract, production preprocessing had 39.57% mean CER, source-only
40.47%, CLAHE 42.70%, Otsu 44.93%, and sharpening 49.30%. Production remains the
best of these tested Tesseract variants on this set; sharpening is harmful and
should not be forced into the pipeline. These are set-specific results and do
not imply that preprocessing will help every document.
