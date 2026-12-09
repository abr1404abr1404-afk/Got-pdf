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
      hasTouch: true,
    });
    const page = await context.newPage();
    page.setDefaultTimeout(90000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));

    await page.goto(base + "/edit-pdf-text.html", { waitUntil: "domcontentloaded" });
    await page.locator("#pdf-source").setInputFiles(
      path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law.pdf")
    );
    await page.locator("#text-editor-app").waitFor({ state: "visible" });
    await page.locator("#pageWrap").waitFor({ state: "visible" });
    await page.locator("#inspector").waitFor({ state: "visible" });

    const controls = await page.evaluate(() => {
      const ids = ["fFamily", "fSize", "fColor", "fAlign", "fToggles", "fDir"];
      const result = {};
      for (const id of ids) {
        const el = document.getElementById(id);
        if (!el) {
          result[id] = { missing: true };
          continue;
        }
        const rect = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        result[id] = {
          visible: style.display !== "none" && style.visibility !== "hidden" &&
            rect.width > 0 && rect.height > 0,
          width: Math.round(rect.width),
          height: Math.round(rect.height),
          display: style.display,
        };
      }
      const inspector = document.getElementById("inspector");
      return {
        controls: result,
        inspector: {
          maxHeight: getComputedStyle(inspector).maxHeight,
          overflowY: getComputedStyle(inspector).overflowY,
          height: Math.round(inspector.getBoundingClientRect().height),
        },
      };
    });

    for (const [id, state] of Object.entries(controls.controls)) {
      if (!state.visible) throw new Error("Mobile format control is hidden or has no hit area: " + id + " " + JSON.stringify(state));
    }
    if (controls.inspector.overflowY !== "auto" && controls.inspector.overflowY !== "scroll") {
      throw new Error("Mobile formatting panel must scroll independently: " + JSON.stringify(controls.inspector));
    }
    if (errors.length) throw new Error("Browser errors: " + errors.join(" | "));

    console.log(JSON.stringify({
      status: "passed",
      viewport: page.viewportSize(),
      font_family_size_color_alignment_style_and_direction_controls_visible: true,
      formatting_panel_scrollable: true,
      controls: controls.controls,
      inspector: controls.inspector,
      errors,
    }, null, 2));
    await context.close();
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exit(1);
});
