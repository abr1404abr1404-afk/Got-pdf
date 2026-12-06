import json
from pathlib import Path

import fitz
from PIL import Image

ROOT = Path(__file__).resolve().parent
PDF = ROOT / "artifacts" / "overlay-rotation-roundtrip.pdf"
REPORT = ROOT / "artifacts" / "overlay-rotation-roundtrip.json"
ANGLES = (0, 90, 180, 270)


def marker_centres(image):
    pixels = image.load()
    red, blue = [], []
    for y in range(image.height):
        for x in range(image.width):
            r, g, b = pixels[x, y]
            if r > 150 and r > g * 1.6 and r > b * 1.6:
                red.append((x, y))
            if b > 130 and b > r * 1.5 and b > g * 1.3:
                blue.append((x, y))
    if not red or not blue:
        raise AssertionError("Rasterization lost a colored orientation marker.")
    return (
        (sum(x for x, _ in red) / len(red), sum(y for _, y in red) / len(red)),
        (sum(x for x, _ in blue) / len(blue), sum(y for _, y in blue) / len(blue)),
    )


def main():
    if not PDF.is_file() or not REPORT.is_file():
        raise SystemExit("PDF.js round-trip artifact is missing; run the browser test first.")
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    doc = fitz.open(PDF)
    if len(doc) != len(ANGLES) or report.get("pageCount") != len(ANGLES):
        raise AssertionError(f"Expected four round-trip pages, got {len(doc)}")
    results = []
    for index, angle in enumerate(ANGLES):
        page = doc[index]
        if abs(page.rect.width - 200) > 0.1 or abs(page.rect.height - 120) > 0.1:
            raise AssertionError(f"Unexpected page size on {angle} degree page: {page.rect}")
        images = page.get_images(full=True)
        if len(images) != 1:
            raise AssertionError(f"Expected one image on {angle} degree page, got {len(images)}")
        rects = page.get_image_rects(images[0][0])
        if len(rects) != 1:
            raise AssertionError(f"Expected one image placement on {angle} degree page, got {rects}")
        rect = rects[0]
        if angle in (90, 270):
            expected = (85, 20, 115, 100)
        else:
            expected = (60, 45, 140, 75)
        actual = (rect.x0, rect.y0, rect.x1, rect.y1)
        if any(abs(a - b) > 1.5 for a, b in zip(actual, expected)):
            raise AssertionError(f"Image bounds differ at {angle} degrees: {actual}, expected {expected}")

        pix = page.get_pixmap(matrix=fitz.Matrix(3, 3), alpha=False)
        image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        red, blue = marker_centres(image)
        cx, cy = 300, 180
        correct = (
            red[0] < cx and red[1] < cy and blue[0] > cx and blue[1] > cy,
            red[0] > cx and red[1] < cy and blue[0] < cx and blue[1] > cy,
            red[0] > cx and red[1] > cy and blue[0] < cx and blue[1] < cy,
            red[0] < cx and red[1] > cy and blue[0] > cx and blue[1] < cy,
        )[index]
        if not correct:
            raise AssertionError(f"Wrong rasterized orientation at {angle} degrees: red={red}, blue={blue}")
        results.append({
            "angle": angle, "page_size": [page.rect.width, page.rect.height],
            "image_bounds": list(actual), "red_marker_center_px": list(red),
            "blue_marker_center_px": list(blue), "status": "PASS",
        })
    result = {"page_count": len(doc), "pages": results, "status": "PASS"}
    (ROOT / "artifacts" / "overlay-rotation-pymupdf.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("OVERLAY_ROTATION_PYMUPDF_ROUNDTRIP=PASS")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
