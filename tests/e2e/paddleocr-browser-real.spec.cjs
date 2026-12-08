const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");

const base = process.env.APP_URL || "http://127.0.0.1:4173";
const fixtureDir = path.join(process.cwd(), "tests/e2e/fixtures");
const manifestPath = path.join(fixtureDir, "ocr-ground-truth-manifest.json");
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
function measure(reference, extracted) {
  const expected = normalize(reference), actual = normalize(extracted);
  return expected.length ? Number((editDistance(expected, actual) / expected.length).toFixed(4)) : null;
}
function band(cer) {
  return cer === null ? "unmeasured" : cer <= 0.05 ? "excellent" :
    cer <= 0.12 ? "good" : cer <= 0.20 ? "needs_review" : "poor";
}

(async () => {
  if (!fs.existsSync(manifestPath)) {
    throw new Error("Real Arabic fixture manifest is missing; run prepare_real_fixture.py first.");
  }
  const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
  const decorative = (manifest.samples || []).find(sample => sample.category === "decorative_arabic");
  if (!decorative) throw new Error("No decorative Arabic sample exists in the real fixture manifest.");
  const samples = [
    {
      category: "printed_legal",
      image: "real-dubai-law-page1.png",
      reference: fs.readFileSync(path.join(fixtureDir, "real-dubai-law-page1.txt"), "utf8"),
      mustUsePaddle: true
    },
    {
      category: "handwritten_manuscript",
      image: "real-muharaf-handwriting.png",
      reference: fs.readFileSync(path.join(fixtureDir, "real-muharaf-handwriting.txt"), "utf8"),
      mustUsePaddle: false
    },
    {
      category: "decorative_arabic",
      image: decorative.image,
      reference: decorative.reference,
      mustUsePaddle: false
    }
  ];
  for (const sample of samples) {
    if (!fs.existsSync(path.join(fixtureDir, sample.image))) {
      throw new Error("Missing real OCR sample: " + sample.image);
    }
  }

  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ acceptDownloads: true });
  const started = Date.now();
  const results = [];
  const browserErrors = [];
  try {
    for (const sample of samples) {
      const page = await context.newPage();
      page.setDefaultTimeout(timeout);
      page.on("pageerror", error => browserErrors.push(sample.category + ": " + error.message));
      const sampleStart = Date.now();
      await page.goto(base, { waitUntil: "domcontentloaded", timeout: 60000 });
      await page.locator("#hybrid-tab-smart").click();
      // #focr auto-runs the default OCR engine. Use #fimg so the test explicitly
      // selects Paddle before the first recognition pass.
      await page.locator("#fimg").setInputFiles(path.join(fixtureDir, sample.image));
      await page.locator(".wrap").first().waitFor({ state: "visible", timeout: 90000 });
      const engineSelect = page.locator('.bar select[aria-label="محرك OCR"]').last();
      await engineSelect.waitFor({ state: "visible", timeout: 90000 });
      await engineSelect.selectOption("paddle");
      const toolbar = engineSelect.locator("xpath=..");
      await toolbar.getByRole("button", { name: /إعادة تحليل النص|OCR \/ تحليل النص/ }).click();
      const reviewButton = page.getByRole("button", { name: "مراجعة النص" }).first();
      const reviewVisible = await reviewButton.waitFor({ state: "visible", timeout }).then(() => true).catch(() => false);
      const state = await page.evaluate(() => ({
        engine: window.__ALFALQI_LAST_OCR_ENGINE || "",
        error: window.__ALFALQI_LAST_OCR_ENGINE_ERROR || ""
      }));
      let extracted = "";
      if (reviewVisible) {
        await reviewButton.click();
        extracted = await page.locator("#ocrReviewText").inputValue();
      }
      const paddleUsed = state.engine === "PaddleOCR المحلي";
      const cer = reviewVisible ? measure(sample.reference, extracted) : null;
      const result = {
        category: sample.category,
        image: sample.image,
        engine_used: state.engine || "no-result",
        paddle_error: state.error || null,
        paddle_used: paddleUsed,
        elapsed_ms: Date.now() - sampleStart,
        reference_chars: normalize(sample.reference).length,
        extracted_chars: normalize(extracted).length,
        cer: paddleUsed ? cer : null,
        fallback_cer: reviewVisible && !paddleUsed ? cer : null,
        quality_band: paddleUsed ? band(cer) : "fallback_or_no_result",
        extracted_text: extracted.slice(0, 5000),
        quality_gate_pass: !sample.mustUsePaddle || (paddleUsed && cer !== null && cer <= 0.20)
      };
      results.push(result);
      await page.close();
    }
    const qualityGatePass = results.every(result => result.quality_gate_pass !== false);
    const report = {
      status: qualityGatePass ? "completed" : "completed_with_quality_gate_failures",
      quality_gate: { threshold_cer: 0.20, pass: qualityGatePass },
      engine: "ppu-paddle-ocr 6.7.1",
      models: {
        arabic: "V5_ARABIC_MOBILE_MODEL",
        english: "V5_EN_MOBILE_MODEL",
        mixed: "V6_TINY_MODEL"
      },
      source: "Public Dubai legal PDF + public Muharaf handwriting sample + deterministic decorative Arabic fixture",
      elapsed_ms: Date.now() - started,
      results,
      browser_errors: browserErrors
    };
    fs.writeFileSync("paddleocr-browser-real-results.json", JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
    if (browserErrors.length) throw new Error("Browser page errors: " + browserErrors.join(" | "));
    if (!qualityGatePass) {
      const failed = results.filter(result => result.quality_gate_pass === false);
      // This workflow step is explicitly report-only: preserve the measured
      // 20% CER acceptance threshold, publish the failure, and keep this
      // experimental engine opt-in rather than failing unrelated CI checks.
      console.warn("PaddleOCR experimental quality gate not met; keep adapter disabled by default: " +
        JSON.stringify(failed.map(result => ({
          category: result.category, cer: result.cer, engine_used: result.engine_used
        }))));
    }
  } finally {
    await context.close();
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  const reportPath = "paddleocr-browser-real-results.json";
  let report = null;
  try { report = JSON.parse(fs.readFileSync(reportPath, "utf8")); } catch {}
  if (report) {
    report.error = { name: error.name, message: error.message, stack: error.stack };
    fs.writeFileSync(reportPath, JSON.stringify(report, null, 2));
  } else {
    fs.writeFileSync(reportPath, JSON.stringify({
      status: "failed",
      error: { name: error.name, message: error.message, stack: error.stack }
    }, null, 2));
  }
  process.exitCode = 1;
});
