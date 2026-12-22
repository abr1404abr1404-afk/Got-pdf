# Free local OCR execution mode

The application now defaults to **local-only OCR execution**. The free backend uses its installed Tesseract Arabic/English language data and the existing OpenCV preprocessing, page routing, bounded retries, and searchable-PDF text-layer pipeline.

## Privacy and network behavior

- `OCR_LOCAL_ONLY` defaults to `true` when unset or invalid.
- In local-only mode, document page images are not sent to OCR.space, PaddleOCR remote workers, Nuqta, Surya, EasyOCR, or Muharaf by the OCR pipeline.
- Existing provider credentials and URLs are not deleted or modified; they are simply not used for document OCR while local-only mode is active.
- Health/status endpoints may still report that a remote provider is configured. Configuration status does not mean a document was sent to it.
- Setting `OCR_LOCAL_ONLY=false` explicitly permits configured remote OCR providers to be used under their existing feature flags and routing rules. Do this only after reviewing provider cost, privacy, and consent requirements.

## Free-plan limits

This mode adds no Python OCR model dependencies and does not require a separate worker service. It therefore avoids adding a large Paddle/PyTorch model to the free Render image. OCR quality still depends on scan clarity, font, language data, and layout; local Tesseract is not claimed to match every paid cloud OCR service, especially for handwriting. Review low-confidence results before relying on them.
