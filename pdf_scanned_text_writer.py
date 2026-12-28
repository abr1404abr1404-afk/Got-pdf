"""Guarded writeback for OCR-selected text on image-only PDF pages.

The operation rasterizes only the selected page, stages a local inpaint + Arabic
text replacement, and returns a new PDF. It never mutates source bytes.
"""
from __future__ import annotations

import io
from typing import Any

import cv2
import numpy as np
import pymupdf
from PIL import Image

from image_cleanup import stage_text_replacement, validate_staged_text_replacement

MAX_PAGE_PIXELS = 20_000_000
RENDER_SCALE = 2.0


def replace_scanned_page_text(
    pdf_bytes: bytes,
    *,
    page_number: int,
    bbox: list[float],
    replacement_text: str,
    font_path: str,
    confirm_layout: bool,
    alignment: str = "right",
    font_size: int | None = None,
    color: tuple[int, int, int] = (32, 32, 32),
    allow_risky_preview: bool = False,
) -> tuple[bytes, dict[str, Any]]:
    """Replace one OCR-bounded text region on a strictly image-only PDF page."""
    if confirm_layout is not True:
        raise ValueError("يجب تأكيد احتمال تغيّر مظهر الصفحة قبل الحفظ.")
    if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("الملف ليس PDF صالحًا.")
    if not isinstance(page_number, int) or isinstance(page_number, bool) or page_number < 1:
        raise ValueError("رقم الصفحة غير صالح.")
    if not isinstance(bbox, list) or len(bbox) != 4:
        raise ValueError("bbox must contain [x0, y0, x1, y1] pixel coordinates.")

    source = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    output = pymupdf.open()
    try:
        if source.needs_pass:
            raise ValueError("افتح الملف المحمي بكلمة المرور أولًا.")
        if page_number > source.page_count:
            raise ValueError("رقم الصفحة يتجاوز عدد صفحات الملف.")
        page = source[page_number - 1]
        if int(page.rotation) % 360:
            raise ValueError("الصفحات المدارة غير مدعومة؛ أعد تدوير الصفحة أولًا.")
        if page.get_text("text").strip() or page.get_drawings():
            raise ValueError("هذا المسار مخصص لصفحات الصور فقط؛ استخدم محرر النص الأصلي للصفحات النصية أو المتجهة.")

        image_infos = page.get_image_info(xrefs=True)
        if not image_infos:
            raise ValueError("لم يتم العثور على صورة ممسوحة ضوئيًا في الصفحة.")
        page_area = max(1.0, page.rect.width * page.rect.height)
        covered = pymupdf.Rect(0, 0, 0, 0)
        for item in image_infos:
            covered |= pymupdf.Rect(item["bbox"])
        if covered.get_area() / page_area < 0.80:
            raise ValueError("الصورة لا تغطي معظم الصفحة؛ رفضنا تسطيح محتوى مختلط.")

        matrix = pymupdf.Matrix(RENDER_SCALE, RENDER_SCALE)
        pix = page.get_pixmap(matrix=matrix, alpha=False, colorspace=pymupdf.csRGB)
        if pix.width * pix.height > MAX_PAGE_PIXELS:
            raise ValueError("دقة الصفحة تتجاوز حد المعالجة الآمن.")
        rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        stage = stage_text_replacement(
            bgr, bbox, replacement_text, font_path,
            font_size=font_size, color=color, alignment=alignment,
            allow_risky_preview=allow_risky_preview,
        )
        validate_staged_text_replacement(stage, bgr)

        candidate_rgb = cv2.cvtColor(stage["candidate_image"], cv2.COLOR_BGR2RGB)
        buffer = io.BytesIO()
        Image.fromarray(candidate_rgb).save(buffer, format="PNG", optimize=False)
        png_bytes = buffer.getvalue()

        # Preserve all untouched pages as PDF objects. The edited page is
        # deliberately flattened to a new full-page image to avoid stale text
        # or image layers underneath the replacement.
        if page_number > 1:
            output.insert_pdf(source, from_page=0, to_page=page_number - 2)
        new_page = output.new_page(width=page.rect.width, height=page.rect.height)
        new_page.insert_image(new_page.rect, stream=png_bytes, keep_proportion=False)
        if page_number < source.page_count:
            output.insert_pdf(source, from_page=page_number, to_page=source.page_count - 1)

        result = output.tobytes(garbage=4, deflate=True)
        with pymupdf.open(stream=result, filetype="pdf") as check:
            if check.page_count != source.page_count:
                raise ValueError("فشل التحقق من عدد صفحات PDF الناتج.")
            checked = check[page_number - 1]
            check_pix = checked.get_pixmap(matrix=matrix, alpha=False, colorspace=pymupdf.csRGB)
            check_rgb = np.frombuffer(check_pix.samples, dtype=np.uint8).reshape(check_pix.height, check_pix.width, 3)
            x0, y0, x1, y1 = stage["bbox"]
            outside = np.ones((pix.height, pix.width), dtype=bool)
            outside[y0:y1, x0:x1] = False
            if check_rgb.shape != rgb.shape or not np.array_equal(check_rgb[outside], candidate_rgb[outside]):
                raise ValueError("فشل التحقق البصري خارج منطقة التعديل.")
            if np.array_equal(check_rgb, rgb):
                raise ValueError("لم ينتج عن التعديل أي تغيير مرئي.")

        return result, {
            "page_number": page_number,
            "bbox_pixels": stage["bbox"],
            "render_scale": RENDER_SCALE,
            "font_size_used": stage["font_size_used"],
            "replacement_text": replacement_text,
            "source_modified": False,
            "page_flattened": True,
            "manual_review_required": True,
            "outside_region_verified": True,
            "removal_review": stage["removal_preview"],
        }
    finally:
        output.close()
        source.close()
