import numpy as np

from tools.ocr_preprocessing_benchmark import build_variants, summarize


class FakeOCR:
    @staticmethod
    def _preprocess(image):
        return image.copy()


def test_preprocessing_variants_keep_page_dimensions():
    image = np.full((160, 320, 3), 255, dtype=np.uint8)
    image[50:110, 40:280] = 20
    variants = build_variants(image, FakeOCR)

    assert set(variants) == {"source", "production", "clahe", "adaptive", "otsu", "sharpen"}
    for variant in variants.values():
        assert variant.shape == image.shape
        assert variant.dtype == np.uint8


def test_summary_reports_paired_metrics():
    rows = [
        {"engine": "tesseract", "preprocessing": "source", "cer": 0.2, "wer": 0.3, "seconds": 1.0, "error": None},
        {"engine": "tesseract", "preprocessing": "source", "cer": 0.1, "wer": 0.2, "seconds": 2.0, "error": None},
    ]
    result = summarize(rows)
    assert len(result) == 1
    assert result[0]["samples"] == 2
    assert result[0]["mean_cer"] == 0.15
