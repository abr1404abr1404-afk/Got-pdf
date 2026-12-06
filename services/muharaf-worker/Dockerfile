FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    OMP_NUM_THREADS=2 \
    OPENBLAS_NUM_THREADS=1 \
    TORCH_NUM_THREADS=2 \
    OCR_WORKER_CONCURRENCY=1

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN python -m pip install --upgrade pip && \
    python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.5.1+cpu && \
    python -m pip install 'fastapi==0.115.12' 'uvicorn>=0.30,<1' 'python-multipart>=0.0.9' \
      'pillow>=10.3' 'numpy>=1.26,<2' 'opencv-python-headless>=4.10,<5' 'huggingface_hub>=0.26,<1'

COPY services/muharaf-worker/app.py ./app.py
COPY services/muharaf-worker/line_segmentation.py ./line_segmentation.py
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
