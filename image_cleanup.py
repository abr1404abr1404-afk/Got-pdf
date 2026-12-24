"""Conservative, staged preview-only removal of text ink from raster regions."""
import hashlib
import cv2
import numpy as np

def _bbox(value, width, height):
    if isinstance(value, dict): value = value.get("bbox")
    if not isinstance(value, (list, tuple)) or len(value) != 4: raise ValueError("bbox must contain [x0, y0, x1, y1]")
    try: x0, y0, x1, y1 = [int(round(float(v))) for v in value]
    except (TypeError, ValueError, OverflowError) as exc: raise ValueError("bbox coordinates must be finite numbers") from exc
    if x1 <= x0 or y1 <= y0 or x1 <= 0 or y1 <= 0 or x0 >= width or y0 >= height: raise ValueError("bbox is invalid or outside the image")
    x0, x1, y0, y1 = max(0, x0), min(width, x1), max(0, y0), min(height, y1)
    if x1-x0 < 3 or y1-y0 < 3: raise ValueError("bbox is too small")
    return x0, y0, x1, y1

def _make_ink_mask(region):
    h, w = region.shape[:2]; band = max(2, min(8, round(min(h,w)*0.12)))
    border = np.concatenate([region[:band].reshape(-1,3), region[-band:].reshape(-1,3), region[:,:band].reshape(-1,3), region[:,-band:].reshape(-1,3)])
    lab = cv2.cvtColor(region, cv2.COLOR_BGR2LAB).astype(np.float32)
    blab = cv2.cvtColor(border.reshape(-1,1,3).astype(np.uint8), cv2.COLOR_BGR2LAB).reshape(-1,3).astype(np.float32)
    bg = np.median(blab, axis=0); dev = np.linalg.norm(blab-bg, axis=1)
    noise = float(np.median(np.abs(dev-np.median(dev)))*1.4826)
    threshold = float(np.clip(max(18.0, np.median(dev)+4*noise+8),18,55))
    # Local median removes thin table rules from the background estimate while retaining character strokes.
    gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
    k = max(9, min(31, (min(h, w) // 5) | 1))
    local_bg = cv2.medianBlur(gray, k if k % 2 else k + 1)
    local_ink = (local_bg.astype(np.int16) - gray.astype(np.int16) > 20)
    color_ink = np.linalg.norm(lab-bg,axis=2)>threshold
    raw = (local_ink | color_ink).astype(np.uint8)*255
    # Remove long table rules before component filtering so they do not join neighboring glyphs.
    hkernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(12, w // 4), 1))
    vkernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(12, h // 4)))
    rules = cv2.bitwise_or(cv2.morphologyEx(raw, cv2.MORPH_OPEN, hkernel),
                           cv2.morphologyEx(raw, cv2.MORPH_OPEN, vkernel))
    raw = cv2.bitwise_and(raw, cv2.bitwise_not(rules))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(raw,8); mask=np.zeros_like(raw)
    for i in range(1,count):
        x,y,cw,ch,area=stats[i]
        if max(2,int(h*w*0.000015)) <= area <= int(h*w*0.22) and cw < w*0.98 and ch < h*0.98: mask[labels==i]=255
    mask=cv2.dilate(mask,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(3,3)),iterations=1)
    return mask,threshold,noise

def preview_text_removal(image, bbox, method="telea"):
    if not isinstance(image,np.ndarray) or image.ndim!=3 or image.shape[2]!=3: raise ValueError("image must be a BGR color image")
    if image.dtype!=np.uint8 or image.size==0: raise ValueError("image must be non-empty uint8")
    h,w=image.shape[:2]; x0,y0,x1,y1=_bbox(bbox,w,h); method=str(method).lower().strip()
    flags={"telea":cv2.INPAINT_TELEA,"ns":cv2.INPAINT_NS}
    if method not in flags: raise ValueError("method must be telea or ns")
    region=image[y0:y1,x0:x1]; mask,threshold,noise=_make_ink_mask(region)
    ink=int(cv2.countNonZero(mask)); ratio=ink/max(1,mask.size)
    if ink==0: raise ValueError("لم يتم العثور على حبر واضح داخل المنطقة.")
    if ratio>0.38: raise ValueError("المنطقة مزدحمة بالتفاصيل؛ قلّص مربع النص.")
    # Ink touching the crop boundary can indicate a clipped glyph or nearby content.
    # Surface this as a review signal instead of silently claiming a clean removal.
    edge_band=max(2,min(5,round(min(mask.shape)*0.04)))
    edge=np.zeros_like(mask,dtype=bool)
    edge[:edge_band,:]=True; edge[-edge_band:,:]=True
    edge[:,:edge_band]=True; edge[:,-edge_band:]=True
    edge_pixels=int(cv2.countNonZero(mask[edge]))
    edge_ratio=edge_pixels/max(1,ink)
    risk_flags=[]
    if edge_ratio>0.015:
        risk_flags.append("ink_touches_selection_boundary")
    if noise>12.0:
        risk_flags.append("textured_or_noisy_background")
    output=image.copy(); output[y0:y1,x0:x1]=cv2.inpaint(region,mask,3,flags[method])
    return output,{"method":method,"bbox":[x0,y0,x1,y1],"mask_pixels":ink,"region_pixels":int(mask.size),"mask_ratio":round(ratio,5),"ink_threshold":round(threshold,2),"estimated_border_noise":round(noise,2),"selection_edge_ink_pixels":edge_pixels,"selection_edge_ink_ratio":round(edge_ratio,5),"risk_flags":risk_flags,"review_required":bool(risk_flags),"scope":"selected_region_only","preview_only":True,"limitations":"قد تتأثر الخلفيات المزخرفة أو المتداخلة أو النصوص المقتطعة عند حدود التحديد؛ راجع المعاينة."}

def _image_sha256(image):
    """Hash image shape, dtype, and bytes so staged edits bind to exact input pixels."""
    if not isinstance(image, np.ndarray) or image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != 3 or image.size == 0:
        raise ValueError("image must be a non-empty uint8 BGR color image")
    digest = hashlib.sha256()
    digest.update(str(image.shape).encode("ascii"))
    digest.update(str(image.dtype).encode("ascii"))
    digest.update(np.ascontiguousarray(image).tobytes())
    return digest.hexdigest()


def stage_text_removal(image, bbox, method="telea"):
    """Create an isolated candidate edit bound to the exact source image.

    This deliberately does not mutate or persist the source. A caller must
    validate the returned stage before any later PDF writer is allowed to use it.
    """
    source_digest = _image_sha256(image)
    candidate, preview_info = preview_text_removal(image, bbox, method)
    candidate_digest = _image_sha256(candidate)
    x0, y0, x1, y1 = preview_info["bbox"]
    outside = np.ones(image.shape[:2], dtype=bool)
    outside[y0:y1, x0:x1] = False
    outside_unchanged = bool(np.array_equal(candidate[outside], image[outside]))
    if not outside_unchanged:
        raise ValueError("staged edit changed pixels outside the selected region")
    return {
        "schema_version": 1,
        "source_sha256": source_digest,
        "candidate_sha256": candidate_digest,
        "candidate_image": candidate.copy(),
        "bbox": [x0, y0, x1, y1],
        "preview": preview_info,
        "outside_region_unchanged": outside_unchanged,
        "persisted": False,
        "operation": "raster_text_removal_preview",
    }


def validate_staged_text_removal(stage, source_image):
    """Reject malformed or stale stages before a downstream writer can consume them."""
    if not isinstance(stage, dict) or stage.get("schema_version") != 1:
        raise ValueError("unsupported staged edit")
    current_source_digest = _image_sha256(source_image)
    if current_source_digest != stage.get("source_sha256"):
        raise ValueError("source image changed after this edit was staged")
    candidate = stage.get("candidate_image")
    candidate_digest = _image_sha256(candidate)
    if candidate_digest != stage.get("candidate_sha256"):
        raise ValueError("staged candidate was modified after validation")
    if stage.get("persisted") is not False or stage.get("operation") != "raster_text_removal_preview":
        raise ValueError("stage is not an uncommitted raster preview")
    if stage.get("outside_region_unchanged") is not True:
        raise ValueError("staged edit failed the outside-region preservation check")
    x0, y0, x1, y1 = stage.get("bbox", [])
    if candidate.shape != source_image.shape or not (0 <= x0 < x1 <= candidate.shape[1] and 0 <= y0 < y1 <= candidate.shape[0]):
        raise ValueError("staged edit geometry is invalid")
    outside = np.ones(source_image.shape[:2], dtype=bool)
    outside[y0:y1, x0:x1] = False
    if not np.array_equal(candidate[outside], source_image[outside]):
        raise ValueError("staged candidate changed pixels outside the selected region")
    return {
        "valid": True,
        "source_sha256": current_source_digest,
        "candidate_sha256": candidate_digest,
        "bbox": [x0, y0, x1, y1],
        "persisted": False,
    }


def stage_text_replacement(
    image,
    bbox,
    replacement_text,
    font_path,
    *,
    font_size=None,
    color=(32, 32, 32),
    alignment="right",
    method="telea",
    allow_risky_preview=False,
):
    """Build a non-persistent raster text-replacement preview.

    The selected region is first cleaned using the existing conservative
    inpainting preview, then new text is drawn with a caller-supplied local
    font. This is NOT a PDF writer and never mutates the source image.
    Arabic shaping requires Pillow built with libraqm. No fonts are downloaded.
    """
    from pathlib import Path
    from PIL import Image, ImageDraw, ImageFont, features

    if not isinstance(replacement_text, str) or not replacement_text.strip():
        raise ValueError("replacement_text must contain visible text")
    if not isinstance(font_path, (str, Path)) or not Path(font_path).is_file():
        raise ValueError("font_path must reference an existing local font file")
    if not features.check_feature("raqm"):
        raise ValueError("Pillow libraqm support is required for Arabic text shaping")
    if alignment not in {"right", "center", "left"}:
        raise ValueError("alignment must be right, center, or left")
    if (not isinstance(color, (tuple, list)) or len(color) != 3 or
            any(not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 255 for v in color)):
        raise ValueError("color must be an RGB tuple of three integers from 0 to 255")
    if font_size is not None and (not isinstance(font_size, (int, float)) or
                                  isinstance(font_size, bool) or not 6 <= font_size <= 256):
        raise ValueError("font_size must be between 6 and 256")

    removal = stage_text_removal(image, bbox, method)
    if removal["preview"]["review_required"] and not allow_risky_preview:
        raise ValueError("removal preview requires human review before text replacement")
    x0, y0, x1, y1 = removal["bbox"]
    inset = max(2, round(min(x1 - x0, y1 - y0) * 0.06))
    max_width, max_height = x1 - x0 - 2 * inset, y1 - y0 - 2 * inset
    if max_width <= 0 or max_height <= 0:
        raise ValueError("selected region is too small for replacement text")

    rgb = cv2.cvtColor(removal["candidate_image"], cv2.COLOR_BGR2RGB)
    canvas = Image.fromarray(rgb)
    draw = ImageDraw.Draw(canvas)
    start_size = int(font_size or min(96, max(8, round(max_height * 0.78))))
    chosen = None
    for size in range(start_size, 5, -1):
        font = ImageFont.truetype(str(font_path), size=size, layout_engine=ImageFont.Layout.RAQM)
        bounds = draw.textbbox((0, 0), replacement_text, font=font, direction="rtl", language="ar")
        if bounds[2] - bounds[0] <= max_width and bounds[3] - bounds[1] <= max_height:
            chosen = font
            break
    if chosen is None:
        raise ValueError("replacement text does not fit the selected region at a readable size")

    anchor = {"right": "rm", "center": "mm", "left": "lm"}[alignment]
    x = x1 - inset if alignment == "right" else (x0 + x1) // 2 if alignment == "center" else x0 + inset
    y = (y0 + y1) // 2
    draw.text((x, y), replacement_text, font=chosen, fill=tuple(color),
              anchor=anchor, direction="rtl", language="ar")
    candidate = cv2.cvtColor(np.asarray(canvas), cv2.COLOR_RGB2BGR)
    candidate_digest = _image_sha256(candidate)
    outside = np.ones(image.shape[:2], dtype=bool)
    outside[y0:y1, x0:x1] = False
    if not np.array_equal(candidate[outside], image[outside]):
        raise ValueError("replacement preview changed pixels outside the selected region")
    return {
        "schema_version": 1,
        "source_sha256": removal["source_sha256"],
        "candidate_sha256": candidate_digest,
        "candidate_image": candidate,
        "bbox": [x0, y0, x1, y1],
        "replacement_text": replacement_text,
        "font_path": str(font_path),
        "font_size_used": chosen.size,
        "color_rgb": list(color),
        "alignment": alignment,
        "removal_preview": removal["preview"],
        "outside_region_unchanged": True,
        "persisted": False,
        "operation": "raster_text_replacement_preview",
        "limitations": "معاينة لصورة نقطية فقط؛ لا تحفظ PDF ولا تضمن مطابقة الخط أو الخلفية الأصلية.",
    }


def validate_staged_text_replacement(stage, source_image):
    """Validate source binding, candidate integrity, and crop isolation."""
    if not isinstance(stage, dict) or stage.get("schema_version") != 1:
        raise ValueError("unsupported staged replacement")
    source_digest = _image_sha256(source_image)
    if source_digest != stage.get("source_sha256"):
        raise ValueError("source image changed after replacement was staged")
    candidate = stage.get("candidate_image")
    candidate_digest = _image_sha256(candidate)
    if candidate_digest != stage.get("candidate_sha256"):
        raise ValueError("replacement candidate was modified after staging")
    if stage.get("persisted") is not False or stage.get("operation") != "raster_text_replacement_preview":
        raise ValueError("stage is not an uncommitted replacement preview")
    x0, y0, x1, y1 = stage.get("bbox", [])
    if candidate.shape != source_image.shape or not (0 <= x0 < x1 <= candidate.shape[1] and 0 <= y0 < y1 <= candidate.shape[0]):
        raise ValueError("replacement geometry is invalid")
    outside = np.ones(source_image.shape[:2], dtype=bool)
    outside[y0:y1, x0:x1] = False
    if not np.array_equal(candidate[outside], source_image[outside]):
        raise ValueError("replacement changed pixels outside the selected region")
    return {"valid": True, "source_sha256": source_digest,
            "candidate_sha256": candidate_digest, "bbox": [x0, y0, x1, y1],
            "persisted": False}
