const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1000, height: 800 } });
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto("http://127.0.0.1:4173/", { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => window.PDFLib && window.pdfjsLib && window.AlFaqiOverlayGeometry, { timeout: 20000 });

    const result = await page.evaluate(async () => {
      const { PDFDocument, degrees } = PDFLib;
      const geometry = AlFaqiOverlayGeometry;
      const source = document.createElement("canvas");
      source.width = 80; source.height = 30;
      const ctx = source.getContext("2d");
      ctx.fillStyle = "#ef2020"; ctx.fillRect(0, 0, 18, 12);
      ctx.fillStyle = "#2050ef"; ctx.fillRect(62, 18, 18, 12);
      const blob = await new Promise(resolve => source.toBlob(resolve, "image/png"));
      const png = new Uint8Array(await blob.arrayBuffer());
      const pdf = await PDFDocument.create();
      const embedded = await pdf.embedPng(png);
      const reports = [];

      for (const angle of [0, 90, 180, 270]) {
        const outputPage = pdf.addPage([400, 240]);
        const placement = geometry.pdfDrawOrigin(160, 105, 80, 30, angle);
        outputPage.drawImage(embedded, {
          x: placement.x, y: placement.y, width: 80, height: 30,
          rotate: degrees(placement.rotation)
        });
      }

      const bytes = await pdf.save();
      const reopened = await pdfjsLib.getDocument({ data: new Uint8Array(bytes) }).promise;
      if (reopened.numPages !== 4) throw new Error("Expected four pages after PDF.js reopen.");
      const expected = {
        0: { red: "tl", blue: "br", width: 120, height: 45 },
        90: { red: "tr", blue: "bl", width: 45, height: 120 },
        180: { red: "br", blue: "tl", width: 120, height: 45 },
        270: { red: "bl", blue: "tr", width: 45, height: 120 }
      };
      const center = { x: 300, y: 180 };
      const markerCenter = points => ({
        x: points.reduce((sum, p) => sum + p.x, 0) / points.length,
        y: points.reduce((sum, p) => sum + p.y, 0) / points.length
      });
      const quadrant = (point) => (point.y < center.y ? "t" : "b") + (point.x < center.x ? "l" : "r");

      for (let index = 0; index < 4; index++) {
        const angle = [0, 90, 180, 270][index];
        const reopenedPage = await reopened.getPage(index + 1);
        const viewport = reopenedPage.getViewport({ scale: 1.5 });
        const canvas = document.createElement("canvas");
        canvas.width = viewport.width; canvas.height = viewport.height;
        await reopenedPage.render({ canvasContext: canvas.getContext("2d"), viewport }).promise;
        const data = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
        const red = [], blue = [];
        for (let y = 0; y < canvas.height; y++) for (let x = 0; x < canvas.width; x++) {
          const i = (y * canvas.width + x) * 4;
          const r = data[i], g = data[i + 1], b = data[i + 2];
          if (r > 150 && r > g * 1.6 && r > b * 1.6) red.push({ x, y });
          if (b > 130 && b > r * 1.5 && b > g * 1.3) blue.push({ x, y });
        }
        if (!red.length || !blue.length) throw new Error("Missing orientation marker at " + angle);
        const redCenter = markerCenter(red), blueCenter = markerCenter(blue);
        const bounds = {
          width: Math.max(...red.map(p => p.x), ...blue.map(p => p.x)) - Math.min(...red.map(p => p.x), ...blue.map(p => p.x)) + 1,
          height: Math.max(...red.map(p => p.y), ...blue.map(p => p.y)) - Math.min(...red.map(p => p.y), ...blue.map(p => p.y)) + 1
        };
        const target = expected[angle];
        if (Math.abs(bounds.width - target.width) > 5 || Math.abs(bounds.height - target.height) > 5) {
          throw new Error("Wrong rotated bounds at " + angle + ": " + JSON.stringify(bounds));
        }
        if (Math.abs((redCenter.x + blueCenter.x) / 2 - center.x) > 4 ||
            Math.abs((redCenter.y + blueCenter.y) / 2 - center.y) > 4) {
          throw new Error("Marker-pair center drift at " + angle);
        }
        if (quadrant(redCenter) !== target.red || quadrant(blueCenter) !== target.blue) {
          throw new Error("Marker orientation mismatch at " + angle + ": " + JSON.stringify({ redCenter, blueCenter }));
        }
        reports.push({ angle, page: index + 1, viewport: { width: viewport.width, height: viewport.height }, bounds, redCenter, blueCenter });
      }
      return { pageCount: reopened.numPages, reports, pdfBase64: btoa(String.fromCharCode(...bytes)) };
    });

    fs.mkdirSync(path.join(process.cwd(), "tests/e2e/artifacts"), { recursive: true });
    const artifact = path.join(process.cwd(), "tests/e2e/artifacts");
    fs.writeFileSync(path.join(artifact, "overlay-rotation-multi-angle.pdf"), Buffer.from(result.pdfBase64, "base64"));
    delete result.pdfBase64;
    fs.writeFileSync(path.join(artifact, "overlay-rotation-multi-angle.json"), JSON.stringify(result, null, 2));
    if (errors.length) throw new Error("Browser errors: " + errors.join(" | "));
    console.log("OVERLAY_ROTATION_MULTI_ANGLE_PDFJS=PASS");
    console.log(JSON.stringify(result, null, 2));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error.stack || error); process.exitCode = 1; });
