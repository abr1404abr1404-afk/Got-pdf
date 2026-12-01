# Independent Arabic OCR workers

This directory builds two separate, authenticated OCR services. Deploy each image
as its own container/service; do not add either model to the primary Got-pdf Render API.

## Build

From the repository root:

```bash
docker build -f services/ocr-worker/Dockerfile.easyocr -t gotpdf-easyocr .
docker build -f services/ocr-worker/Dockerfile.surya -t gotpdf-surya .
```

## Required runtime environment

- `OCR_WORKER_API_KEY`: long random secret; required for OCR requests.
- `OCR_WORKER_MAX_BYTES`: optional upload limit, default 12 MB.
- `OCR_WORKER_MAX_PIXELS`: optional pixel limit, default 18 MP.
- `OCR_WORKER_CONCURRENCY`: optional bounded concurrency, default 1.
- `OCR_GPU`: EasyOCR only; set true only when the worker host has a supported GPU.

Expose the service through HTTPS. The API provides `GET /api/health` and
`POST /api/ocr/image` with multipart `file`, `language`, and `engine`. The OCR
response uses the Got-pdf worker contract: `lines[].text`, `confidence` (0-100),
and `bbox` (`[x0,y0,x1,y1]` in source image coordinates).

## Configure Got-pdf

On the Got-pdf API service, set the matching worker URL and secret:

- Surya: `SURYA_OCR_URL`, `SURYA_OCR_API_KEY`.
- EasyOCR: `EASYOCR_OCR_URL`, `EASYOCR_OCR_API_KEY`.
- Optional evaluation: `OPTIONAL_OCR_ALL_PAGES=true`.
- Timeout: `OPTIONAL_OCR_WORKER_TIMEOUT` (8-90 seconds).

Keep `OPTIONAL_OCR_ALL_PAGES=false` in normal operation. The automatic page
routing currently targets difficult page layouts; visual heuristics do not yet
guarantee detection of handwriting. The all-page setting is for controlled
benchmarks only. Do not place secrets in the frontend or repository.

## Operational notes

The first request loads model weights and may be slower. Configure adequate RAM
and preferably GPU for Surya; EasyOCR also benefits from GPU. Keep concurrency
low until measured. Do not log uploaded document contents. Apply provider-side
request limits and private networking where supported.
