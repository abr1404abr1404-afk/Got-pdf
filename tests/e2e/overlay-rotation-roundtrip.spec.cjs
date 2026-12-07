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
      const angles = [0, 90, 180, 270];
      const source = document.createElement("canvas");
      source.width = 80; source.height = 30;
      const ctx = source.getContext("2d");
      ctx.fillStyle = "#ef2020"; ctx.fillRect(0, 0, 18, 12);
      ctx.fillStyle = "#2050ef"; ctx.fillRect(62, 18, 18, 12);
      const png = await new Promise(resolve => source.toBlob(resolve, "image/png"));
      const pngBytes = new Uint8Array(await png.arrayBuffer());
      const pdf = await PDFDocument.create();
      const image = await pdf.embedPng(pngBytes);

      for (const angle of angles) {
        const outputPage = pdf.addPage([200, 120]);
        const placement = geometry.pdfDrawOrigin(60, 45, 80, 30, angle);
        outputPage.drawImage(image, {
          x: placement.x, y: placement.y, width: 80, height: 30,
          rotate: degrees(placement.rotation)
        });
      }
      const bytes = await pdf.save();
      // PDF.js transfers its input buffer to the worker; pass a copy so bytes remain serializable.
      const reopened = await pdfjsLib.getDocument({ data: new Uint8Array(bytes) }).promise;
      if (reopened.numPages !== angles.length) throw new Error("Unexpected page count: " + reopened.numPages);

      const metrics = [];
      for (let index = 0; index < angles.length; index++) {
        const angle = angles[index];
        const reopenedPage = await reopened.getPage(index + 1);
        const viewport = reopenedPage.getViewport({ scale: 2 });
        const canvas = document.createElement("canvas");
        canvas.width = viewport.width; canvas.height = viewport.height;
        await reopenedPage.render({ canvasContext: canvas.getContext("2d"), viewport }).promise;
        const pixels = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
        let minX = canvas.width, minY = canvas.height, maxX = -1, maxY = -1;
        let redX = 0, redY = 0, redN = 0, blueX = 0, blueY = 0, blueN = 0;
        for (let y = 0; y < canvas.height; y++) for (let x = 0; x < canvas.width; x++) {
          const i = (y * canvas.width + x) * 4;
          const r = pixels[i], g = pixels[i + 1], b = pixels[i + 2], a = pixels[i + 3];
          if (a > 200 && (r > 150 || b > 150) && (r > g * 1.45 || b > g * 1.45)) {
            minX = Math.min(minX, x); minY = Math.min(minY, y);
            maxX = Math.max(maxX, x); maxY = Math.max(maxY, y);
          }
          if (r > 150 && r > g * 1.6 && r > b * 1.6) { redX += x; redY += y; redN++; }
          if (b > 130 && b > r * 1.5 && b > g * 1.3) { blueX += x; blueY += y; blueN++; }
        }
        if (!redN || !blueN) throw new Error("Missing orientation marker on " + angle + " degree page.");
        const bounds = { minX, minY, maxX, maxY, width: maxX-minX+1, height: maxY-minY+1 };
        const red = { x: redX/redN, y: redY/redN, pixels: redN };
        const blue = { x: blueX/blueN, y: blueY/blueN, pixels: blueN };
        const swapped = angle === 90 || angle === 270;
        const expectedWidth = swapped ? 60 : 160, expectedHeight = swapped ? 160 : 60;
        if (Math.abs(bounds.width-expectedWidth)>4 || Math.abs(bounds.height-expectedHeight)>4)
          throw new Error("Incorrect bounds at " + angle + " degrees: " + JSON.stringify(bounds));
        if (Math.abs((minX+maxX)/2-200)>3 || Math.abs((minY+maxY)/2-120)>3)
          throw new Error("Image centre drifted at " + angle + " degrees: " + JSON.stringify(bounds));
        const expected = [
          red.x < 200 && red.y < 120 && blue.x > 200 && blue.y > 120,
          red.x > 200 && red.y < 120 && blue.x < 200 && blue.y > 120,
          red.x > 200 && red.y > 120 && blue.x < 200 && blue.y < 120,
          red.x < 200 && red.y > 120 && blue.x > 200 && blue.y < 120
        ][index];
        if (!expected) throw new Error("Wrong marker orientation at " + angle + " degrees: " + JSON.stringify({red,blue}));
        metrics.push({ angle, pageCount: reopened.numPages, viewport:{width:viewport.width,height:viewport.height}, bounds, red, blue,
          placement: geometry.pdfDrawOrigin(60,45,80,30,angle) });
      }
      return { pageCount: reopened.numPages, pages: metrics, pdfBase64: btoa(String.fromCharCode(...bytes)) };
    });

    const artifacts = path.join(process.cwd(), "tests/e2e/artifacts");
    fs.mkdirSync(artifacts, { recursive: true });
    fs.writeFileSync(path.join(artifacts, "overlay-rotation-roundtrip.pdf"), Buffer.from(result.pdfBase64, "base64"));
    delete result.pdfBase64;
    fs.writeFileSync(path.join(artifacts, "overlay-rotation-roundtrip.json"), JSON.stringify(result, null, 2));
    if (errors.length) throw new Error("Browser errors: " + errors.join(" | "));
    console.log("OVERLAY_ROTATION_PDFJS_ROUNDTRIP=PASS");
    console.log(JSON.stringify(result, null, 2));
  } finally { await browser.close(); }
})().catch(error => { console.error(error.stack || error); process.exitCode = 1; });
