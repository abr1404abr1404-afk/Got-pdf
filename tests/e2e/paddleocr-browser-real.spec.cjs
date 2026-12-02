const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");

const base = process.env.APP_URL || "http://127.0.0.1:4173";
const fixtureDir = path.join(process.cwd(), "tests/e2e/fixtures");
const imagePath = path.join(fixtureDir, "real-dubai-law-page1.png");
const referencePath = path.join(fixtureDir, "real-dubai-law-page1.txt");
const timeout = 240000;

function normalize(value) {
  return String(value || "").normalize("NFC")
    .replace(/[\u064B-\u065F\u0670\u0640]/g, "")
    .replace(/\s+/g, "");
}
function editDistance(a, b) {
  let previous = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const current = [i];
    for (let j = 1; j <= b.length; j++) {
      current[j] = Math.min(
        current[j - 1] + 1,
        previous[j] + 1,
        previous[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1)
      );
    }
    previous = current;
  }
  return previous[b.length];
}

(async () => {
  if (!fs.existsSync(imagePath) || !fs.existsSync(referencePath)) {
    throw new Error("Real paired Arabic scan fixture is missing; run prepare_real_fixture.py first.");
  }
  const reference = fs.readFileSync(referencePath, "utf8");
  const browser = await chromium.launch({ headless: true });
  const started = Date.now();
  try {
    const page = await browser.newPage({ acceptDownloads: true });
    page.setDefaultTimeout(timeout);
    const browserErrors = [];
    page.on("pageerror", error => browserErrors.push(error.message));
    await page.goto(base, { waitUntil: "domcontentloaded", timeout: 60000 });
    await page.locator("#hybrid-tab-smart").click();
    await page.locator("#ocb").click();
    await page.locator("#focr").setInputFiles(imagePath);
    await page.locator(".wrap").first().waitFor({ state: "visible", timeout: 90000 });
    await page.locator('.bar select[aria-label="محرك OCR"]').last().selectOption("paddle");
    await page.getByRole("button", { name: /إعادة تحليل النص|OCR \/ تحليل النص/ }).first().click();
    const reviewButton = page.getByRole("button", { name: "مراجعة النص" }).first();
    await reviewButton.waitFor({ state: "visible", timeout });
    const engine = await page.evaluate(() => window.__ALFALQI_LAST_OCR_ENGINE || "");
    if (engine !== "PaddleOCR المحلي") {
      throw new Error("Real PaddleOCR.js did not complete; selected path fell back to " + (engine || "unknown"));
    }
    await reviewButton.click();
    const extracted = await page.locator("#ocrReviewText").inputValue();
    const expected = normalize(reference), actual = normalize(extracted);
    const cer = expected.length ? Number((editDistance(expected, actual) / expected.length).toFixed(4)) : null;
    const qualityBand = cer === null ? "unmeasured" : cer <= 0.05 ? "excellent" :
      cer <= 0.12 ? "good" : cer <= 0.20 ? "needs_review" : "poor";
    const report = {
      status: "completed",
      engine: engine,
      model: "PP-OCRv5 Arabic via ppu-paddle-ocr 6.7.1",
      source: "Dubai public government legal PDF, page 1 raster",
      elapsed_ms: Date.now() - started,
      reference_chars: expected.length,
      extracted_chars: actual.length,
      arabic_chars: (extracted.match(/[\u0600-\u06FF]/g) || []).length,
      cer: cer,
      quality_band: qualityBand,
      extracted_text: extracted.slice(0, 12000),
      browser_errors: browserErrors
    };
    fs.writeFileSync("paddleocr-browser-real-results.json", JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
    if (browserErrors.length) throw new Error("Browser page errors: " + browserErrors.join(" | "));
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  fs.writeFileSync("paddleocr-browser-real-results.json", JSON.stringify({
    status: "failed",
    error: { name: error.name, message: error.message, stack: error.stack }
  }, null, 2));
  process.exitCode = 1;
});
