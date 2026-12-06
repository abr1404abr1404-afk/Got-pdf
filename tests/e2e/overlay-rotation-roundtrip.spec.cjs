const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");

(async () => {
  const browser = await chromium.launch({ headless: true });
  let server;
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
      source.width = 80;
      source.height = 30;
      const ctx = source.getContext("2d");
      ctx.fillStyle = "#ef2020";
      ctx.fillRect(0, 0, 18, 12);
      ctx.fillStyle = "#2050ef";
      ctx.fillRect(62, 18, 18, 12);
      const png = await new Promise(resolve => source.toBlob(resolve, "image/png"));
      const pngBytes = new Uint8Array(await png.arrayBuffer());

      const pdf = await PDFDocument.create();
      const page = pdf.addPage([200, 120]);
      const image = await pdf.embedPng(pngBytes);
      const placement = geometry.pdfDrawOrigin(60, 45, 80, 30, 90);
      page.drawImage(image, {
        x: placement.x,
        y: placement.y,
        width: 80,
        height: 30,
        rotate: degrees(placement.rotation)
      });
      const bytes = await pdf.save();

      // PDF.js transfers its input buffer to the worker; give it a copy so the original remains serializable.
      const reopened = await pdfjsLib.getDocument({ data: new Uint8Array(bytes) }).promise;
      if (reopened.numPages !== 1) throw new Error("PDF.js reopened an unexpected page count.");
      const reopenedPage = await reopened.getPage(1);
      const viewport = reopenedPage.getViewport({ scale: 2 });
      const canvas = document.createElement("canvas");
      canvas.width = viewport.width;
      canvas.height = viewport.height;
      await reopenedPage.render({ canvasContext: canvas.getContext("2d"), viewport }).promise;
      const imageData = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
      let minX = canvas.width, minY = canvas.height, maxX = -1, maxY = -1;
      let redX = 0, redY = 0, redN = 0, blueX = 0, blueY = 0, blueN = 0;
      for (let y = 0; y < canvas.height; y++) {
        for (let x = 0; x < canvas.width; x++) {
          const i = (y * canvas.width + x) * 4;
          const r = imageData.data[i], g = imageData.data[i + 1], b = imageData.data[i + 2], a = imageData.data[i + 3];
          if (a > 200 && (r > 150 || b > 150) && (r > g * 1.45 || b > g * 1.45)) {
            minX = Math.min(minX, x); minY = Math.min(minY, y);
            maxX = Math.max(maxX, x); maxY = Math.max(maxY, y);
          }
          if (r > 150 && r > g * 1.6 && r > b * 1.6) { redX += x; redY += y; redN++; }
          if (b > 130 && b > r * 1.5 && b > g * 1.3) { blueX += x; blueY += y; blueN++; }
        }
      }
      if (!redN || !blueN) throw new Error("The reopened PDF lost one of the colored orientation markers.");
      const metrics = {
        pageCount: reopened.numPages,
        viewport: { width: viewport.width, height: viewport.height },
        bounds: { minX, minY, maxX, maxY, width: maxX - minX + 1, height: maxY - minY + 1 },
        red: { x: redX / redN, y: redY / redN, pixels: redN },
        blue: { x: blueX / blueN, y: blueY / blueN, pixels: blueN },
        placement,
        pdfBase64: btoa(String.fromCharCode(...bytes))
      };
      if (Math.abs(metrics.bounds.width - 60) > 4 || Math.abs(metrics.bounds.height - 160) > 4) {
        throw new Error("Rotated PDF.js bounds are incorrect: " + JSON.stringify(metrics.bounds));
      }
      if (Math.abs((metrics.bounds.minX + metrics.bounds.maxX) / 2 - 200) > 3 ||
          Math.abs((metrics.bounds.minY + metrics.bounds.maxY) / 2 - 120) > 3) {
        throw new Error("The rotated image centre drifted: " + JSON.stringify(metrics.bounds));
      }
      if (!(metrics.red.x > 200 && metrics.red.y < 120 && metrics.blue.x < 200 && metrics.blue.y > 120)) {
        throw new Error("The 90-degree clockwise rotation changed orientation: " + JSON.stringify({ red: metrics.red, blue: metrics.blue }));
      }
      return metrics;
    });

    const artifacts = path.join(process.cwd(), "tests/e2e/artifacts");
    fs.mkdirSync(artifacts, { recursive: true });
    fs.writeFileSync(path.join(artifacts, "overlay-rotation-roundtrip.pdf"), Buffer.from(result.pdfBase64, "base64"));
    delete result.pdfBase64;
    fs.writeFileSync(path.join(artifacts, "overlay-rotation-roundtrip.json"), JSON.stringify(result, null, 2));
    if (errors.length) throw new Error("Browser errors: " + errors.join(" | "));
    console.log("OVERLAY_ROTATION_PDFJS_ROUNDTRIP=PASS");
    console.log(JSON.stringify(result, null, 2));
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error.stack || error);
  process.exitCode = 1;
});
