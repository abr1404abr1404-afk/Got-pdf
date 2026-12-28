FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr tesseract-ocr-ara tesseract-ocr-eng fonts-noto-core libraqm0 libharfbuzz0b libfribidi0 libgomp1 libglib2.0-0 libgl1 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip install paddlepaddle==3.2.0 -i https://www.paddlepaddle.org.cn/packages/stable/cpu/ && \
    pip install -r requirements.txt
# main.py imports local service modules at startup; include every one in the runtime image.
COPY main.py pdf_text_order_diagnostic.py pdf_tools.py searchable_pdf.py redaction.py document_export.py pdf_security.py pdf_to_docx.py pdf_image_tools.py request_limits.py deployment_config.py pdf_batch.py office_conversion.py pdf_compare.py document_layout.py text_style.py image_cleanup.py paddle_vl_client.py ocr_routing.py ocr_execution_policy.py ocr_quality.py ocr_engine_selection.py optional_ocr_workers.py ocr_region_fusion.py pdf_engine_planner.py document_model.py pymupdf_adapter.py document_reconciliation.py document_snapshot_codec.py document_operations.py pdf_paragraph_model.py pdf_text_inspection.py pdf_editor_session.py pdf_overlay_render_plan.py pdf_workflow_session.py pdf_workflow_transaction.py pdf_integrity.py ocr_document_adapter.py pdf_table_detection.py pdf_table_writer.py pdf_table_fonts.py pdf_scanned_text_writer.py pdf_scanned_text_regions.py ./
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
