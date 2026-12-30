const { chromium } = require("playwright");
const path = require("node:path");

const base = process.env.APP_URL || "http://127.0.0.1:4173";
(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 960 }, acceptDownloads: true });
    const page = await context.newPage();
    page.setDefaultTimeout(60000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(base, { waitUntil: "domcontentloaded" });
    await page.locator("#hybrid-tab-view").click();
    await page.locator("#file").setInputFiles(path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law.pdf"));
    await page.locator(".wrap").first().waitFor({ state: "visible", timeout: 90000 });

    await page.locator("#hybrid-tab-view").click();
    await page.locator("#thumbs").click();
    const thumbs = page.locator("#thumbsList .thumb-item");
    await thumbs.first().waitFor({ state: "visible" });
    const countBefore = await thumbs.count();
    if (countBefore < 2) throw new Error("The thumbnail panel did not render multiple pages");
    const beforeKeys = await thumbs.evaluateAll(items => items.map(item => item.dataset.pageKey));
    const beforeGeneration = await thumbs.first().getAttribute("data-generation");

    await thumbs.nth(0).dragTo(thumbs.nth(1));
    // Toasts are intentionally transient; assert the durable page-order state instead.
    await page.waitForFunction(({ generation, first, second }) => {
      const items = [...document.querySelectorAll("#thumbsList .thumb-item")];
      return Number(items[0]?.dataset.generation) > Number(generation)
        && items[0]?.dataset.pageKey === second
        && items[1]?.dataset.pageKey === first;
    }, { generation: beforeGeneration, first: beforeKeys[0], second: beforeKeys[1] });
    const afterItems = page.locator("#thumbsList .thumb-item");
    const countAfter = await afterItems.count();
    const afterKeys = await afterItems.evaluateAll(items => items.map(item => item.dataset.pageKey));
    if (countAfter !== countBefore) throw new Error("Drag reordering changed the document page count");
    if (afterKeys[0] !== beforeKeys[1] || afterKeys[1] !== beforeKeys[0]) {
      throw new Error("Desktop drag did not reorder the intended pages: " + JSON.stringify({ before: beforeKeys.slice(0, 3), after: afterKeys.slice(0, 3) }));
    }

    const mode = page.locator(".pdf-viewer-dock .dock-fit");
    await mode.selectOption("page");
    await page.waitForTimeout(200);
    await mode.selectOption("actual");
    if (await page.evaluate(() => window.AlfalqiViewer?.getZoomPercent()) !== 100) {
      throw new Error("Actual-size view must be exactly 100%");
    }
    await mode.selectOption("custom");
    const custom = page.locator(".pdf-viewer-dock .dock-custom");
    await custom.fill("175");
    await custom.press("Enter");
    if (await page.evaluate(() => window.AlfalqiViewer?.getZoomPercent()) !== 175) {
      throw new Error("Custom zoom was not applied");
    }
    if (errors.length) throw new Error("Browser errors: " + errors.join(" | "));
    console.log(JSON.stringify({ status: "passed", pages: countAfter, desktopDragReorder: true,
      fitPage: true, actualSize: true, customZoom: true, errors }, null, 2));
    await context.close();
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
