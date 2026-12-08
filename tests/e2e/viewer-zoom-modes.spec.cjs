const { chromium } = require("playwright");
const path = require("node:path");

const base = process.env.APP_URL || "http://127.0.0.1:4173";
(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 960 } });
    const page = await context.newPage();
    page.setDefaultTimeout(60000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(base, { waitUntil: "domcontentloaded" });
    await page.locator("#hybrid-tab-view").click();
    await page.locator("#file").setInputFiles(path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law.pdf"));
    await page.locator("#main .card").first().waitFor({ state: "visible", timeout: 90000 });
    await page.waitForFunction(() => {
      const dock = document.querySelector(".pdf-viewer-dock");
      return Boolean(window.AlfalqiViewer && dock?.classList.contains("has-document"));
    }, { timeout: 90000 });

    const mode = page.locator(".pdf-viewer-dock .dock-fit");
    await mode.waitFor({ state: "visible" });
    await mode.selectOption("page");
    await page.waitForFunction(() => {
      const value = window.AlfalqiViewer?.getZoomPercent();
      return Number.isFinite(value) && value >= 40 && value <= 140;
    });
    await mode.selectOption("actual");
    if (await page.evaluate(() => window.AlfalqiViewer?.getZoomPercent()) !== 100) {
      throw new Error("Actual-size view must be exactly 100%");
    }
    await mode.selectOption("custom");
    const custom = page.locator(".pdf-viewer-dock .dock-custom");
    await custom.fill("175");
    await custom.press("Enter");
    await page.waitForFunction(() => window.AlfalqiViewer?.getZoomPercent() === 175);
    await mode.selectOption("width");
    if (errors.length) throw new Error("Browser errors: " + errors.join(" | "));
    console.log(JSON.stringify({
      status: "passed", fitPage: true, actualSize: true,
      customZoom: 175, fitWidth: true, errors
    }, null, 2));
    await context.close();
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
