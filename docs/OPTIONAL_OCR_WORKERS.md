# Optional Surya and EasyOCR workers

PaddleOCR, Surya, and EasyOCR are independent, opt-in HTTPS services. They are not installed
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
PP-OCRv5 Arabic 47.63%, EasyOCR 57.07%, and Tesseract PSM 6 85.22%. PaddleOCR
was the strongest of these three on this small sample, but 47.63% CER is still
not production-grade handwriting accuracy. It must remain review-assisted;
do not treat confidence scores as accuracy or automatically accept its output.
