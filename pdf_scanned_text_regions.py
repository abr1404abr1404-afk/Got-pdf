"""Multi-region writeback for OCR-selected text on image-only PDF pages.

All regions are edited on one in-memory rasterization and emitted as a single
new PDF page image. Source bytes are never modified.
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
MAX_REPLACEMENTS = 100


def replace_scanned_page_regions(
    pdf_bytes: bytes,
    *,
    page_number: int,
    replacements: list[dict[str, Any]],
    font_path: str,
    confirm_layout: bool,
    allow_risky_preview: bool = False,
) -> tuple[bytes, dict[str, Any]]:
    """Replace multiple non-overlapping OCR regions on one scanned-only page."""
    if confirm_layout is not True:
        raise ValueError("يجب تأكيد احتمال تغيّر مظهر الصفحة قبل الحفظ.")
    if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("الملف ليس PDF صالحًا.")
    if not isinstance(page_number, int) or isinstance(page_number, bool) or page_number < 1:
        raise ValueError("رقم الصفحة غير صالح.")
    if not isinstance(replacements, list) or not 1 <= len(replacements) <= MAX_REPLACEMENTS:
        raise ValueError(f"عدد مناطق الاستبدال يجب أن يكون بين 1 و{MAX_REPLACEMENTS}.")

    normalized = []
    for index, item in enumerate(replacements):
        if not isinstance(item, dict):
            raise ValueError(f"منطقة الاستبدال {index + 1} غير صالحة.")
        bbox = item.get("bbox")
        text = item.get("replacement_text")
        if not isinstance(bbox, list) or len(bbox) != 4:
            raise ValueError(f"إحداثيات المنطقة {index + 1} غير صالحة.")
        if not isinstance(text, str) or not text.strip() or len(text) > 1000:
            raise ValueError(f"النص البديل للمنطقة {index + 1} فارغ أو طويل.")
        alignment = item.get("alignment", "right")
        if alignment not in {"right", "center", "left"}:
            raise ValueError(f"محاذاة المنطقة {index + 1} غير صالحة.")
        color = item.get("color", [32, 32, 32])
        if (not isinstance(color, list) or len(color) != 3 or
                any(not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 255 for v in color)):
            raise ValueError(f"لون المنطقة {index + 1} غير صالح.")
        normalized.append((bbox, text, alignment, tuple(color)))

    raw_boxes = []
    for bbox, _, _, _ in normalized:
        try:
            box = tuple(float(value) for value in bbox)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("إحداثيات إحدى المناطق ليست أرقامًا صالحة.") from exc
        if not all(np.isfinite(value) for value in box) or box[2] <= box[0] or box[3] <= box[1]:
            raise ValueError("إحداثيات إحدى المناطق غير صالحة.")
        for other in raw_boxes:
            if max(box[0], other[0]) < min(box[2], other[2]) and max(box[1], other[1]) < min(box[3], other[3]):
                raise ValueError("مناطق الاستبدال متداخلة؛ حدّد كل سطر دون تداخل.")
        raw_boxes.append(box)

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
            raise ValueError("هذا المسار مخصص لصفحات الصور فقط؛ لا نُسطّح صفحات نصية أو متجهة.")
        image_infos = page.get_image_info(xrefs=True)
        if not image_infos:
            raise ValueError("لم يتم العثور على صورة ممسوحة ضوئيًا في الصفحة.")
        covered = pymupdf.Rect(0, 0, 0, 0)
        for item in image_infos:
            covered |= pymupdf.Rect(item["bbox"])
        if covered.get_area() / max(1.0, page.rect.width * page.rect.height) < 0.80:
            raise ValueError("الصورة لا تغطي معظم الصفحة؛ رفضنا تسطيح محتوى مختلط.")

        matrix = pymupdf.Matrix(RENDER_SCALE, RENDER_SCALE)
        pix = page.get_pixmap(matrix=matrix, alpha=False, colorspace=pymupdf.csRGB)
        if pix.width * pix.height > MAX_PAGE_PIXELS:
            raise ValueError("دقة الصفحة تتجاوز حد المعالجة الآمن.")
        original_rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3).copy()
        current = cv2.cvtColor(original_rgb, cv2.COLOR_RGB2BGR)
        boxes = []
        details = []
        for index, (bbox, text, alignment, color) in enumerate(normalized):
            stage = stage_text_replacement(
                current, bbox, text, font_path, color=color,
                alignment=alignment, method="telea",
                allow_risky_preview=allow_risky_preview,
            )
            validate_staged_text_replacement(stage, current)
            x0, y0, x1, y1 = stage["bbox"]
            for ax0, ay0, ax1, ay1 in boxes:
                if max(x0, ax0) < min(x1, ax1) and max(y0, ay0) < min(y1, ay1):
                    raise ValueError("مناطق الاستبدال متداخلة؛ حدّد كل سطر دون تداخل.")
            boxes.append((x0, y0, x1, y1))
            current = stage["candidate_image"]
            details.append({
                "bbox_pixels": [x0, y0, x1, y1],
                "replacement_text": text,
                "font_size_used": stage["font_size_used"],
                "removal_review": stage["removal_preview"],
            })

        candidate_rgb = cv2.cvtColor(current, cv2.COLOR_BGR2RGB)
        untouched = np.ones((pix.height, pix.width), dtype=bool)
        for x0, y0, x1, y1 in boxes:
            untouched[y0:y1, x0:x1] = False
        if not np.array_equal(candidate_rgb[untouched], original_rgb[untouched]):
            raise ValueError("فشل التحقق من عدم تغيير البكسلات خارج مناطق النص المحددة.")
        if np.array_equal(candidate_rgb, original_rgb):
            raise ValueError("لم ينتج عن الاستبدال أي تغيير مرئي.")

        buffer = io.BytesIO()
        Image.fromarray(candidate_rgb).save(buffer, format="PNG", optimize=False)
        png_bytes = buffer.getvalue()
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
            if check_rgb.shape != candidate_rgb.shape or not np.array_equal(check_rgb[untouched], candidate_rgb[untouched]):
                raise ValueError("فشل التحقق البصري من الصفحة الناتجة.")
        return result, {
            "page_number": page_number,
            "replacement_count": len(details),
            "replacements": details,
            "source_modified": False,
            "page_flattened": True,
            "manual_review_required": True,
            "outside_regions_verified": True,
            "render_scale": RENDER_SCALE,
        }
    finally:
        output.close()
        source.close()
