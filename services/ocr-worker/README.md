# Independent Arabic OCR workers

This directory builds three separate, authenticated OCR services. Deploy each image
as its own container/service; do not add either model to the primary Got-pdf Render API.

## Build

From the repository root:

```bash
docker build -f services/ocr-worker/Dockerfile.paddleocr -t gotpdf-paddleocr .
docker build -f services/ocr-worker/Dockerfile.easyocr -t gotpdf-easyocr .
docker build -f services/ocr-worker/Dockerfile.surya -t gotpdf-surya .
```

## Required runtime environment

- `OCR_WORKER_API_KEY`: long random secret; required for OCR requests.
- `OCR_WORKER_MAX_BYTES`: optional upload limit, default 12 MB.
- `OCR_WORKER_MAX_PIXELS`: optional pixel limit, default 18 MP.
- `OCR_WORKER_CONCURRENCY`: optional bounded concurrency, default 1.
- `OCR_GPU`: EasyOCR only; set true only when the worker host has a supported GPU.
- PaddleOCR uses PP-OCRv5 Arabic on CPU (`paddlepaddle==3.2.2`, `paddleocr==3.7.0`). The container starts without downloading model weights; the first authenticated OCR request downloads/initializes the model and can take substantially longer than later requests. Health reports `model_loaded=false` until that first request succeeds.
- Surya requires `SURYA_INFERENCE_URL` for a separately running OpenAI-compatible inference backend, `SURYA_INFERENCE_BACKEND` (`vllm` or `llamacpp`), and optionally `SURYA_INFERENCE_API_KEY`. The adapter container does not bundle or launch the model backend.

Expose the service through HTTPS. The API provides `GET /api/health` and
`POST /api/ocr/image` with multipart `file`, `language`, and `engine`. The OCR
response uses the Got-pdf worker contract: `lines[].text`, `confidence` (0-100),
and `bbox` (`[x0,y0,x1,y1]` in source image coordinates).

## Configure Got-pdf

On the Got-pdf API service, set the matching worker URL and secret:

- PaddleOCR: `PADDLEOCR_REMOTE_URL`, `PADDLEOCR_REMOTE_API_KEY`.
- Surya: `SURYA_OCR_URL`, `SURYA_OCR_API_KEY`.
- EasyOCR: `EASYOCR_OCR_URL`, `EASYOCR_OCR_API_KEY`.
- Optional evaluation: `OPTIONAL_OCR_ALL_PAGES=true`.
- Timeout: `OPTIONAL_OCR_WORKER_TIMEOUT` (8-90 seconds).

Keep `OPTIONAL_OCR_ALL_PAGES=false` in normal operation. The automatic page
routing currently targets difficult page layouts; visual heuristics do not yet
guarantee detection of handwriting. The all-page setting is for controlled
benchmarks only. Do not place secrets in the frontend or repository.

## Operational notes

The first request may initialize the model/backend and be slower. Surya 2.x is a client/orchestrator and needs a separately running vLLM or llama.cpp inference endpoint; this API image does not start that backend itself. Configure adequate resources for that backend. EasyOCR also benefits from GPU. Keep concurrency
low until measured. Do not log uploaded document contents. Apply provider-side
request limits and private networking where supported.

## Surya model licensing

The current Surya package documentation states that the code is Apache 2.0, while the model weights use a modified Open Rail-M license with commercial-use conditions. Review the current model-weight license and obtain any required commercial rights before using Surya in a commercial Got-pdf offering. This setup note is not legal advice.


## Arabic handwriting benchmark note

A five-page paired Muharaf handwriting benchmark (same public images and reference
transcriptions for every engine) measured mean CER of 47.63% for PP-OCRv5 Arabic,
57.07% for EasyOCR, and 85.22% for the Tesseract PSM 6 baseline. PaddleOCR was
best in this small benchmark, but its mean error remains too high for automatic
acceptance. It is therefore offered as an opt-in remote candidate, with human
review still required. The worker is not deployed or enabled by this repository
change; the primary Render service remains unchanged until a separately hosted
worker is configured and validated.


## Render deployment wiring (manual approval required)

Create a separate Render web service from this repository using Docker and set
its Dockerfile path to `services/ocr-worker/Dockerfile.paddleocr`. Configure
`OCR_WORKER_API_KEY` as a secret on that worker (plus optional upload limits).
After the worker is deployed, configure the existing Got-pdf API service with:

- `PADDLEOCR_REMOTE_URL`: the worker's HTTPS origin (no path suffix).
- `PADDLEOCR_REMOTE_API_KEY`: the exact same secret value as the worker's
  `OCR_WORKER_API_KEY`.
- Keep `OCR_MODE=hybrid`; the existing backend can then call the remote
  candidate when its page-routing plan requests PaddleOCR.

Do not set `OPTIONAL_OCR_ALL_PAGES=true` for normal use. The worker is not
automatically deployed by this repository change, and no Render environment
variables are changed by CI.


The CI workflow `.github/workflows/paddle-worker-container.yml` builds the actual
Docker image and smoke-tests the health contract plus rejection of unauthenticated
OCR requests. It intentionally does not trigger model-weight downloads during
container startup checks.


## Experimental Muharaf handwriting worker

A separate prototype is available at `services/muharaf-worker/Dockerfile`.
It uses the Muharaf line recognizer with an experimental OpenCV horizontal-
projection line segmenter. It is not part of the PaddleOCR image and must be
deployed as a separate HTTPS service. Configure `OCR_WORKER_API_KEY` on the
worker and `MUHARAF_OCR_URL` plus `MUHARAF_OCR_API_KEY` on Got-pdf only after
independent validation.

The worker downloads the model on first use and runs the published backbone's
greedy recognizer, not the full 13.31% CER reranking pipeline. The line detector
currently has synthetic unit tests only; do not infer real handwriting line
detection quality from them. It reports confidence 0 because the helper does
not expose calibrated confidence. Keep the route experimental and review-
assisted. This repository change does not deploy the worker or change Render.
