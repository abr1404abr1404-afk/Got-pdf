"""Round-trip tests for invisible searchable OCR text layers."""
import os
import pymupdf
import pytest
from ocr_text_layer import add_verified_ocr_text_layer

def _pdf():
    doc = pymupdf.open()
    doc.new_page(width=300, height=200)
    result = doc.tobytes()
    doc.close()
    return result

def test_ocr_layer_is_searchable_after_reopen():
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    if not os.path.isfile(font):
        pytest.skip("DejaVuSans test font is unavailable")
    result = add_verified_ocr_text_layer(
        _pdf(), page_index=0, font_path=font,
        words=[{"text": "Attendance", "bbox": [20, 30, 150, 55]}],
    )
    assert result["round_trip_extraction_verified"] is True
    assert result["edit_class"] == "searchable_ocr_layer_not_native_text_edit"
    reopened = pymupdf.open(stream=result["pdf_bytes"], filetype="pdf")
    assert "Attendance" in reopened[0].get_text()
    reopened.close()

def test_rejects_ocr_bbox_outside_page():
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    if not os.path.isfile(font):
        pytest.skip("DejaVuSans test font is unavailable")
    with pytest.raises(ValueError, match="fully inside"):
        add_verified_ocr_text_layer(
            _pdf(), page_index=0, font_path=font,
            words=[{"text": "outside", "bbox": [290, 190, 320, 220]}],
        )

def test_rejects_unknown_ocr_item_fields():
    with pytest.raises(ValueError, match="exactly text and bbox"):
        add_verified_ocr_text_layer(
            _pdf(), page_index=0, font_path="/missing/font.ttf",
            words=[{"text": "x", "bbox": [1, 1, 20, 20], "confidence": 1}],
        )
