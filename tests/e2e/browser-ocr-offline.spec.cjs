const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");

const base = process.env.APP_URL || "http://127.0.0.1:4173";
const imagePath = path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law-page1.png");

function withTimeout(promise, ms, message) {
  let timer;
  return Promise.race([
    promise,
    new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(message)), ms); })
  ]).finally(() => clearTimeout(timer));
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ serviceWorkers: "allow" });
  const page = await context.newPage();
  page.setDefaultTimeout(120000);
  const blockedExternal = [];
  try {
    await page.goto(base, { waitUntil: "domcontentloaded", timeout: 60000 });
    await page.waitForFunction(() => typeof window.imgPrepareOcr === "function", null, { timeout: 120000 });
    console.log("Offline OCR: initializing first-run local runtime.");
    await withTimeout(page.evaluate(() => window.imgPrepareOcr()), 180000, "First-run local OCR initialization exceeded 180 seconds.");
    console.log("Offline OCR: first-run local runtime initialized.");
    await withTimeout(page.evaluate(() => navigator.serviceWorker.ready.then(() => true)), 30000, "Service worker did not become ready within 30 seconds.");
    await page.reload({ waitUntil: "domcontentloaded", timeout: 60000 });
    await page.waitForFunction(() => !!navigator.serviceWorker.controller, null, { timeout: 30000 });

    const origin = new URL(base).origin;
    await context.route("**/*", route => {
      const url = new URL(route.request().url());
      if (url.origin !== origin) {
        blockedExternal.push(url.href);
        return route.abort();
      }
      return route.continue();
    });

    await page.reload({ waitUntil: "domcontentloaded", timeout: 60000 });
    await page.waitForFunction(() => typeof window.imgPrepareOcr === "function", null, { timeout: 30000 });
    console.log("Offline OCR: reinitializing worker with external network blocked.");
    await withTimeout(page.evaluate(() => window.imgPrepareOcr()), 60000, "Cached local OCR worker did not initialize offline within 60 seconds.");
    console.log("Offline OCR: cached local worker initialized offline.");

    const imageBase64 = fs.readFileSync(imagePath).toString("base64");
    console.log("Offline OCR: starting recognition with the cached local worker.");
    const recognized = await withTimeout(
      page.evaluate(async encoded => {
        const image = new Image();
        image.src = "data:image/png;base64," + encoded;
        await image.decode();
        const result = await window.__alfalqiTessWorker.worker.recognize(image);
        return String(result?.data?.text || "");
      }, imageBase64),
      90000,
      "Offline OCR recognition exceeded 90 seconds."
    );
    console.log("Offline OCR: recognition finished.");
    const arabicCharacters = (recognized.match(/[\u0600-\u06ff]/g) || []).length;
    if (arabicCharacters < 5) {
      throw new Error("Cached local Tesseract did not recognize enough Arabic characters: " + arabicCharacters);
    }
    const remoteOcrRequests = blockedExternal.filter(url => /tesseract|tessdata|naptha/i.test(url));
    if (remoteOcrRequests.length) {
      throw new Error("OCR attempted an external runtime/model request: " + JSON.stringify(remoteOcrRequests));
    }
    const cacheNames = await page.evaluate(() => caches.keys());
    if (!cacheNames.some(name => name.startsWith("alfalqi-ocr-assets-"))) {
      throw new Error("No versioned local OCR asset cache remained after offline reload.");
    }
    const report = {
      status: "passed",
      offline_reload: true,
      service_worker_controlled: true,
      local_ocr_cache_present: true,
      arabic_characters_recognized: arabicCharacters,
      remote_ocr_requests: remoteOcrRequests,
      blocked_external_request_count: blockedExternal.length
    };
    fs.writeFileSync("browser-ocr-offline-results.json", JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report));
  } catch (error) {
    fs.writeFileSync("browser-ocr-offline-results.json", JSON.stringify({
      status: "failed",
      error: error.message,
      blocked_external: blockedExternal
    }, null, 2));
    throw error;
  } finally {
    await context.close();
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
