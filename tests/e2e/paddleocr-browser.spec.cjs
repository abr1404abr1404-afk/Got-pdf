const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");
const base = process.env.APP_URL || "http://127.0.0.1:4173";
const fixture = path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law-page1.png");

(async () => {
  if (!fs.existsSync(fixture)) throw new Error("The real Arabic OCR fixture was not prepared: " + fixture);
  const browser = await chromium.launch({ headless: true });
  const browserErrors = [];
  const browserConsole = [];
  try {
    const page = await browser.newPage({ acceptDownloads: true });
    page.setDefaultTimeout(90000);
    page.on("pageerror", error => browserErrors.push(error.message));
    page.on("console", message => {
      if (message.type() === "error" || message.type() === "warning") {
        browserConsole.push({ type: message.type(), text: message.text().slice(0, 1200) });
      }
    });
    await page.addInitScript(() => {
      // This integration test verifies the PaddleOCR-capable path, not the
      // conservative-device fallback. Give the browser a deterministic strong
      // device profile so CI host hardware does not decide the test outcome.
      Object.defineProperties(navigator, {
        hardwareConcurrency: { configurable: true, value: 12 },
        deviceMemory: { configurable: true, value: 16 },
        connection: { configurable: true, value: { saveData: false, effectiveType: "4g" } }
      });
      window.__ALFALQI_PADDLEOCR_FACTORY__ = async options => {
        window.__paddleFactoryOptions = options;
        return {
          initialize: async () => {},
          isInitialized: () => true,
          recognize: async canvas => ({
            confidence: 0.98,
            // Simulate the Arabic recognizer's visual-order output. The adapter
            // must restore logical Unicode order without breaking graphemes.
            // Recognition items are returned left-to-right. Arabic glyphs
            // inside each crop are in visual order; the adapter must restore
            // both the word sequence and each word's logical character order.
            lines: [[
              { text: "يبرعلا", confidence: 0.98, box: { x: 24, y: 30, width: 90, height: 48 } },
              { text: "PaddleOCR", confidence: 0.98, box: { x: 130, y: 30, width: 110, height: 48 } },
              { text: "كرحم", confidence: 0.98, box: { x: 260, y: 30, width: 90, height: 48 } },
              { text: "رابتخا", confidence: 0.98, box: { x: 370, y: 30, width: 90, height: 48 } }
            ]]
          })
        };
      };
    });
    await page.goto(base, { waitUntil: "domcontentloaded", timeout: 60000 });
    await page.waitForFunction(() => typeof window.GotPdfPaddleOCR?.recognize === "function", null, { timeout: 15000 });
    // Use the image-to-PDF input: #focr automatically starts the default OCR engine.
    // This test must choose Paddle before any OCR has been run.
    await page.locator("#fimg").setInputFiles(fixture);
    await page.locator(".wrap").first().waitFor({ state: "visible", timeout: 90000 });
    const engine = page.locator('.bar select[aria-label="محرك OCR"]').last();
    await engine.waitFor({ state: "visible" });
    await engine.selectOption("paddle");
    const selectedEngine = await engine.inputValue();
    if (selectedEngine !== "paddle") throw new Error("PaddleOCR was not selected; actual value: " + selectedEngine);
    const toolbar = engine.locator("xpath=..");
    const runButton = toolbar.getByRole("button", { name: /إعادة تحليل النص|OCR \/ تحليل النص/ });
    await runButton.click();
    const reviewButton = page.getByRole("button", { name: "مراجعة النص" }).first();
    await reviewButton.waitFor({ state: "visible", timeout: 90000 });
    const state = await page.evaluate(() => ({
      engine: window.__ALFALQI_LAST_OCR_ENGINE || "",
      error: window.__ALFALQI_LAST_OCR_ENGINE_ERROR || "",
      options: window.__paddleFactoryOptions || null
    }));
    await reviewButton.click();
    const reviewText = await page.locator("#ocrReviewText").inputValue();
    if (state.engine !== "PaddleOCR المحلي") {
      throw new Error("PaddleOCR was selected but did not run. Diagnostics: " + JSON.stringify({
        state, reviewText: reviewText.slice(0, 500), browserErrors, browserConsole
      }));
    }
    if (!reviewText.includes("اختبار محرك PaddleOCR العربي")) {
      throw new Error("PaddleOCR browser output did not reach the text review UI: " + JSON.stringify({
        state, reviewText: reviewText.slice(0, 500), browserErrors, browserConsole
      }));
    }
    const options = state.options;
    if (!options || options.language !== "ar" || options.modelPreset !== "V5_ARABIC_MOBILE_MODEL" ||
        options.processing.engine !== "canvas-native" || options.recognition.mainThreadYieldMs !== 20) {
      throw new Error("Arabic PP-OCRv5 browser worker was not configured correctly: " + JSON.stringify(options));
    }
    if (browserErrors.length) throw new Error("Browser page errors: " + JSON.stringify(browserErrors));
    const result = {
      status: "passed",
      engine: "PaddleOCR browser adapter (mocked model for deterministic UI integration test)",
      fixture: path.basename(fixture),
      language: options.language,
      model: options.modelPreset,
      processing: options.processing,
      recognition: options.recognition,
      review_text: reviewText,
      browser_errors: browserErrors,
      browser_console: browserConsole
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
