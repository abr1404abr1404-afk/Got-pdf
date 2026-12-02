const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");
const base = process.env.APP_URL || "http://127.0.0.1:4173";
const fixture = path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law-page1.png");

(async () => {
  if (!fs.existsSync(fixture)) throw new Error("The real Arabic OCR fixture was not prepared: " + fixture);
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ acceptDownloads: true });
    page.setDefaultTimeout(90000);
    await page.addInitScript(() => {
      window.__ALFALQI_PADDLEOCR_FACTORY__ = async options => {
        window.__paddleFactoryOptions = options;
        return {
          initialize: async () => {},
          isInitialized: () => true,
          recognize: async canvas => ({
            confidence: 0.98,
            lines: [[{ text: "اختبار محرك PaddleOCR العربي", confidence: 0.98,
              box: { x: 24, y: 30, width: 396, height: 48 } }]]
          })
        };
      };
    });
    await page.goto(base, { waitUntil: "domcontentloaded", timeout: 60000 });
    await page.locator("#hybrid-tab-smart").click();
    await page.locator("#ocb").click();
    await page.locator("#focr").setInputFiles(fixture);
    await page.locator(".wrap").first().waitFor({ state: "visible", timeout: 90000 });
    const engine = page.locator('.bar select[aria-label="محرك OCR"]').last();
    await engine.waitFor({ state: "visible" });
    await engine.selectOption("paddle");
    const runButton = page.getByRole("button", { name: /إعادة تحليل النص|OCR \/ تحليل النص/ }).first();
    await runButton.click();
    const reviewButton = page.getByRole("button", { name: "مراجعة النص" }).first();
    await reviewButton.waitFor({ state: "visible", timeout: 90000 });
    await reviewButton.click();
    const reviewText = await page.locator("#ocrReviewText").inputValue();
    if (!reviewText.includes("اختبار محرك PaddleOCR العربي")) {
      throw new Error("PaddleOCR browser output did not reach the text review UI: " + reviewText.slice(0, 500));
    }
    const options = await page.evaluate(() => window.__paddleFactoryOptions || null);
    if (!options || options.language !== "ar" || options.modelPreset !== "V5_ARABIC_MOBILE_MODEL" || options.processing.engine !== "canvas-native" || options.recognition.mainThreadYieldMs !== 20) {
      throw new Error("Arabic PP-OCRv5 browser worker was not configured correctly: " + JSON.stringify(options));
    }
    const result = {
      status: "passed",
      engine: "PaddleOCR.js browser adapter (mocked model for deterministic UI integration test)",
      fixture: path.basename(fixture),
      language: options.language,
      model: options.modelPreset,
      processing: options.processing,
      recognition: options.recognition,
      review_text: reviewText
    };
    fs.writeFileSync("paddleocr-browser-e2e-results.json", JSON.stringify(result, null, 2));
    console.log(JSON.stringify(result, null, 2));
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  fs.writeFileSync("paddleocr-browser-e2e-results.json", JSON.stringify({
    status: "failed", error: { name: error.name, message: error.message, stack: error.stack }
  }, null, 2));
  process.exitCode = 1;
});
