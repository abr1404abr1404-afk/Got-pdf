from __future__ import annotations

import cv2
import numpy as np
from PIL import Image


def detect_handwritten_lines(image: Image.Image, max_lines: int = 120) -> list[tuple[int, int, int, int]]:
    """Experimental horizontal-projection segmenter; not a layout-grade line detector."""
    gray = np.asarray(image.convert("L"))
    height, width = gray.shape
    if height < 8 or width < 8:
        return []
    binary = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 11
    )
    kernel_width = max(3, min(width // 20, int(round(width * 0.018))))
    joined = cv2.morphologyEx(
        binary, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_width, 1))
    )
    row_ink = np.count_nonzero(joined, axis=1)
    active = row_ink >= max(2, int(round(width * 0.0007)))
    gap_tolerance = max(2, min(8, int(round(height * 0.0025))))
    bands: list[list[int]] = []
    start = None
    last = None
    for y, is_active in enumerate(active.tolist()):
        if is_active:
            if start is None:
                start = y
            last = y
        elif start is not None and last is not None and y - last > gap_tolerance:
            bands.append([start, last + 1])
            start = last = None
    if start is not None and last is not None:
        bands.append([start, last + 1])

    # Arabic dots and detached letter components can form short bands above/below
    # the main body. Merge nearby bands only when their horizontal ink overlaps.
    merge_gap = max(8, min(36, int(round(height * 0.025))))
    merged_bands: list[list[int]] = []
    for y0, y1 in bands:
        columns = np.flatnonzero(np.count_nonzero(joined[y0:y1, :], axis=0) > 0)
        if columns.size == 0:
            continue
        x0, x1 = int(columns[0]), int(columns[-1]) + 1
        if merged_bands:
            previous = merged_bands[-1]
            previous_columns = np.flatnonzero(
                np.count_nonzero(joined[previous[0]:previous[1], :], axis=0) > 0
            )
            if previous_columns.size:
                px0, px1 = int(previous_columns[0]), int(previous_columns[-1]) + 1
                overlap = max(0, min(x1, px1) - max(x0, px0))
                overlap_ratio = overlap / max(1, min(x1 - x0, px1 - px0))
                if y0 - previous[1] <= merge_gap and overlap_ratio >= 0.12:
                    previous[1] = y1
                    continue
        merged_bands.append([y0, y1])
    bands = merged_bands

    boxes = []
    min_band_height = max(7, int(round(height * 0.004)))
    margin_y = max(2, int(round(height * 0.004)))
    margin_x = max(3, int(round(width * 0.006)))
    for y0, y1 in bands:
        if y1 - y0 < min_band_height:
            continue
        region = joined[y0:y1, :]
        columns = np.flatnonzero(np.count_nonzero(region, axis=0) > 0)
        if columns.size == 0:
            continue
        x0 = max(0, int(columns[0]) - margin_x)
        x1 = min(width, int(columns[-1]) + 1 + margin_x)
        top = max(0, y0 - margin_y)
        bottom = min(height, y1 + margin_y)
        if x1 - x0 >= 8 and bottom - top >= 8:
            boxes.append((x0, top, x1, bottom))
    return boxes[:max(1, min(250, int(max_lines)))]
