const { chromium } = require("playwright");
const path = require("node:path");

const base = process.env.APP_URL || "http://127.0.0.1:4173";
(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({
      viewport: { width: 390, height: 844 },
      deviceScaleFactor: 2,
      isMobile: true,
      hasTouch: true
    });
    const page = await context.newPage();
    page.setDefaultTimeout(60000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(base, { waitUntil: "domcontentloaded" });
    await page.locator("#file").setInputFiles(path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law.pdf"));
    await page.locator("#main .wrap").first().waitFor({ state: "visible", timeout: 90000 });

    // The compact mobile toolbar may hide the desktop text button.
    // Trigger its real handler, then use the same page click path as a user.
    const wrap = page.locator("#main .wrap").first();
    const box = await wrap.boundingBox();
    if (!box) throw new Error("PDF page has no visible layout box");
    await page.evaluate(({ x, y }) => {
      const button = document.querySelector("#txt");
      if (typeof button?.onclick !== "function") throw new Error("Add-text action is unavailable");
      button.onclick();
      const pageWrap = document.querySelector("#main .wrap");
      pageWrap.dispatchEvent(new MouseEvent("click", {
        bubbles: true, clientX: x, clientY: y
      }));
    }, { x: box.x + box.width * 0.42, y: box.y + box.height * 0.82 });
    const overlay = page.locator(".ov").last();
    await overlay.waitFor({ state: "visible" });
    await page.evaluate(() => {
      const all = document.querySelectorAll(".ov");
      const el = all[all.length - 1];
      if (!el?.startEdit) throw new Error("Text overlay edit handler is unavailable");
      el.startEdit();
    });
    const before = await page.evaluate(() => {
      const t = document.querySelector(".ov.edit .t");
      const r = t?.getBoundingClientRect();
      return { found: !!t, top: r?.top, bottom: r?.bottom, focused: document.activeElement === t };
    });
    if (!before.found || !before.focused) throw new Error("New text overlay did not enter edit mode: " + JSON.stringify(before));

    // Keep the layout viewport stable while reducing only VisualViewport,
    // matching the common mobile keyboard overlay behavior.
    await page.evaluate(() => {
      Object.defineProperty(window, "visualViewport", {
        configurable: true,
        value: { width: 390, height: 360, offsetLeft: 0, offsetTop: 0, scale: 1 }
      });
      window.dispatchEvent(new Event("resize"));
    });
    await page.waitForTimeout(250);
    const after = await page.evaluate(() => {
      const t = document.querySelector(".ov.edit .t");
      const r = t?.getBoundingClientRect();
      const vv = window.visualViewport;
      const selection = window.getSelection();
      return {
        found: !!t,
        focused: document.activeElement === t,
        top: r?.top,
        bottom: r?.bottom,
        viewportBottom: vv ? vv.offsetTop + vv.height : innerHeight,
        caretInsideEditor: !!selection?.anchorNode && !!t?.contains(selection.anchorNode),
        viewportHeight: vv?.height ?? innerHeight
      };
    });
    if (!after.found || !after.focused || !after.caretInsideEditor ||
        after.bottom > after.viewportBottom - 1 || after.top < -1) {
      throw new Error("Active PDF text was not kept visible when the keyboard reduced the viewport: " + JSON.stringify({ before, after, errors }));
    }
    if (errors.length) throw new Error("Browser page errors: " + errors.join(" | "));
    console.log(JSON.stringify({ status: "passed", before, after, browserErrors: errors }, null, 2));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
