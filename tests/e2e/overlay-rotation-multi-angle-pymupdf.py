import json
from pathlib import Path

import fitz
from PIL import Image

ROOT = Path(__file__).resolve().parent
PDF = ROOT / "artifacts" / "overlay-rotation-multi-angle.pdf"
REPORT = ROOT / "artifacts" / "overlay-rotation-multi-angle.json"
EXPECTED = {
    0: (160, 105, 240, 135, "tl", "br"),
    90: (185, 80, 215, 160, "tr", "bl"),
    180: (160, 105, 240, 135, "br", "tl"),
    270: (185, 80, 215, 160, "bl", "tr"),
}

def center(points):
    return (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))

def quadrant(point, cx, cy):
    return ("t" if point[1] < cy else "b") + ("l" if point[0] < cx else "r")

def main():
    if not PDF.is_file() or not REPORT.is_file():
        raise SystemExit("Multi-angle PDF.js artifacts are missing.")
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    doc = fitz.open(PDF)
    if len(doc) != 4 or report.get("pageCount") != 4:
        raise AssertionError("Expected four reopened PDF pages.")
    output = []
    for index, angle in enumerate((0, 90, 180, 270)):
        page = doc[index]
        if abs(page.rect.width - 400) > 0.1 or abs(page.rect.height - 240) > 0.1:
            raise AssertionError(f"Unexpected page size at {angle}: {page.rect}")
        images = page.get_images(full=True)
        if len(images) != 1:
            raise AssertionError(f"Expected one image at {angle}, got {len(images)}")
        rects = page.get_image_rects(images[0][0])
        if len(rects) != 1:
            raise AssertionError(f"Expected one image placement at {angle}: {rects}")
        rect = rects[0]
        actual = (rect.x0, rect.y0, rect.x1, rect.y1)
        expected = EXPECTED[angle][:4]
        if any(abs(a - b) > 1.5 for a, b in zip(actual, expected)):
            raise AssertionError(f"Image bounds differ at {angle}: {actual} vs {expected}")

        pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
        image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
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
            raise AssertionError(f"Lost marker at {angle}")
        red_center, blue_center = center(red), center(blue)
        cx, cy = 300, 180
        if quadrant(red_center, cx, cy) != EXPECTED[angle][4] or quadrant(blue_center, cx, cy) != EXPECTED[angle][5]:
            raise AssertionError(f"Marker orientation mismatch at {angle}: {red_center}, {blue_center}")
        if abs((red_center[0] + blue_center[0]) / 2 - cx) > 4 or abs((red_center[1] + blue_center[1]) / 2 - cy) > 4:
            raise AssertionError(f"Marker-pair center drift at {angle}")
        output.append({"angle": angle, "bounds": list(actual), "red_center_px": list(red_center), "blue_center_px": list(blue_center)})
    result = {"page_count": len(doc), "checks": output, "status": "PASS"}
    (ROOT / "artifacts" / "overlay-rotation-multi-angle-pymupdf.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print("OVERLAY_ROTATION_MULTI_ANGLE_PYMUPDF=PASS")
    print(json.dumps(result, indent=2))

if __name__ == "__main__":
    main()
