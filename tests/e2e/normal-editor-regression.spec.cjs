const { chromium } = require("playwright");
const path = require("node:path");

const base = process.env.APP_URL || "http://127.0.0.1:4173";
const fixture = path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law.pdf");

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    page.setDefaultTimeout(90000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));

    await page.goto(base, { waitUntil: "domcontentloaded", timeout: 60000 });
    await page.locator("#file").setInputFiles(fixture);
    await page.locator(".wrap").first().waitFor({ state: "visible", timeout: 90000 });

    // Exercise the ordinary browser text tool, independently of OCR selection.
    await page.locator("#hybrid-tab-edit").click();
    await page.locator("#txt").click();
    const wrap = page.locator(".wrap").first();
    const bounds = await wrap.boundingBox();
    if (!bounds) throw new Error("PDF page has no visible layout box.");
    await wrap.click({
      position: { x: Math.round(bounds.width * 0.48), y: Math.round(bounds.height * 0.55) }
    });
    const overlay = page.locator(".ov").last();
    await overlay.waitFor({ state: "visible" });
    await overlay.click({ force: true });
    await overlay.click({ force: true });
    const text = overlay.locator(".t");
    await text.fill("تعديل عادي في المتصفح");
    const beforeSize = await overlay.evaluate(el => parseFloat(getComputedStyle(el).fontSize));

    const toolbar = overlay.locator(".tb");
    await toolbar.waitFor({ state: "visible" });
    await toolbar.getByRole("button", { name: "خط عريض" }).click();
    await toolbar.getByRole("button", { name: "تكبير الخط" }).click();
    // Native color inputs are visually hidden behind the toolbar's styled swatch.
    // Set the control value and dispatch the same browser events a color picker emits.
    await toolbar.locator('input[type="color"][aria-label="لون النص"]').evaluate(input => {
      input.value = "#c62828";
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });

    const styled = await overlay.evaluate(el => ({
      text: el.querySelector(".t")?.innerText || "",
      weight: getComputedStyle(el).fontWeight,
      color: getComputedStyle(el).color,
      size: parseFloat(getComputedStyle(el).fontSize)
    }));
    if (styled.text !== "تعديل عادي في المتصفح" || Number(styled.weight) < 600 ||
        styled.color !== "rgb(198, 40, 40)" || !(styled.size > beforeSize)) {
      throw new Error("Ordinary text formatting did not persist in the editor: " + JSON.stringify({beforeSize,styled}));
    }

    // Verify that the floating controls remain available after zooming the page.
    await page.locator("#hybrid-tab-view").click();
    for (let i = 0; i < 4; i++) await page.locator("#zi").click();
    await page.waitForTimeout(300);
    await overlay.click({ force: true });
    const floating = page.locator(".ov.sel .tb").first();
    await floating.waitFor({ state: "visible" });
    const rect = await floating.boundingBox();
    const viewport = page.viewportSize();
    const position = await floating.evaluate(el => getComputedStyle(el).position);
    if (!rect || position !== "fixed" || rect.x < -1 || rect.y < -1 ||
        rect.x + rect.width > viewport.width + 1 || rect.y + rect.height > viewport.height + 1) {
      throw new Error("Floating editor toolbar escaped the viewport after zoom: " + JSON.stringify({rect,viewport,position}));
    }
    if (errors.length) throw new Error("Browser page errors: " + JSON.stringify(errors));

    console.log(JSON.stringify({
      status: "passed",
      ordinary_browser_text_edit: true,
      arabic_text: styled.text,
      bold: styled.weight,
      color: styled.color,
      font_size_increased: styled.size > beforeSize,
      zoomed_toolbar_visible_and_bounded: true,
      page_errors: errors
    }, null, 2));
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
