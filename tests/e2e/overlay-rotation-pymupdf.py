import json
from pathlib import Path

import fitz
from PIL import Image


ROOT = Path(__file__).resolve().parent
PDF = ROOT / "artifacts" / "overlay-rotation-roundtrip.pdf"
REPORT = ROOT / "artifacts" / "overlay-rotation-roundtrip.json"


def main():
    if not PDF.is_file() or not REPORT.is_file():
        raise SystemExit("PDF.js round-trip artifact is missing; run the browser test first.")
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    doc = fitz.open(PDF)
    if len(doc) != 1:
        raise AssertionError(f"Expected one page, got {len(doc)}")
    page = doc[0]
    if abs(page.rect.width - 200) > 0.1 or abs(page.rect.height - 120) > 0.1:
        raise AssertionError(f"Unexpected reopened page size: {page.rect}")
    images = page.get_images(full=True)
    if len(images) != 1:
        raise AssertionError(f"Expected one embedded image, got {len(images)}")
    rects = page.get_image_rects(images[0][0])
    if len(rects) != 1:
        raise AssertionError(f"Expected one image placement, got {rects}")
    rect = rects[0]
    expected = (85, 20, 115, 100)
    actual = (rect.x0, rect.y0, rect.x1, rect.y1)
    if any(abs(a - b) > 1.5 for a, b in zip(actual, expected)):
        raise AssertionError(f"PyMuPDF image bounds differ: {actual}, expected {expected}")

    pix = page.get_pixmap(matrix=fitz.Matrix(3, 3), alpha=False)
    image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    pixels = image.load()
    red = []
    blue = []
    for y in range(image.height):
        for x in range(image.width):
            r, g, b = pixels[x, y]
            if r > 150 and r > g * 1.6 and r > b * 1.6:
                red.append((x, y))
            if b > 130 and b > r * 1.5 and b > g * 1.3:
                blue.append((x, y))
    if not red or not blue:
        raise AssertionError("PyMuPDF rasterization lost a colored orientation marker.")
    red_center = (sum(p[0] for p in red) / len(red), sum(p[1] for p in red) / len(red))
    blue_center = (sum(p[0] for p in blue) / len(blue), sum(p[1] for p in blue) / len(blue))
    center = (300, 180)
    if not (red_center[0] > center[0] and red_center[1] < center[1] and
            blue_center[0] < center[0] and blue_center[1] > center[1]):
        raise AssertionError(f"Rasterized orientation is wrong: red={red_center}, blue={blue_center}")
    result = {
        "page_count": len(doc),
        "page_size": [page.rect.width, page.rect.height],
        "image_bounds": list(actual),
        "red_marker_center_px": list(red_center),
        "blue_marker_center_px": list(blue_center),
        "pdfjs_bounds_px": report["bounds"],
        "status": "PASS",
    }
    (ROOT / "artifacts" / "overlay-rotation-pymupdf.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("OVERLAY_ROTATION_PYMUPDF_ROUNDTRIP=PASS")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
