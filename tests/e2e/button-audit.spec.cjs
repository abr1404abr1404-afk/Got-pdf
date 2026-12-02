const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");

const base = process.env.APP_URL || "http://127.0.0.1:4173";
const fixture = path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law.pdf");

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
    const page = await context.newPage();
    page.setDefaultTimeout(60000);
    const pageErrors = [];
    const browserConsoleErrors = [];
    page.on("pageerror", error => pageErrors.push(error.message));
    page.on("console", message => { if (message.type() === "error") browserConsoleErrors.push(message.text()); });
    // The save flow asks for local PDF-history consent; accept it so CI can
    // exercise the complete save path rather than silently dismissing the dialog.
    page.on("dialog", dialog => dialog.accept());

    // Observe listeners installed by the application without changing their behavior.
    await page.addInitScript(() => {
      // Isolate browser CI from any host-provided downloads bridge.
      // The regular browser save sheet must be exercised in this test.
      try {
        Object.defineProperty(window, "claude", {
          configurable: true,
          value: { use: async () => { throw new Error("Host downloads bridge disabled in browser CI"); } }
        });
      } catch (_) {
        window.claude = { use: async () => { throw new Error("Host downloads bridge disabled in browser CI"); } };
      }
      const registry = new WeakMap();
      Object.defineProperty(window, "__gotPdfClickRegistry", { value: registry });
      Object.defineProperty(window, "claude", {
        configurable: true, writable: true,
        value: { use: async () => ({ save: async () => { throw new Error("host download bridge intentionally unavailable in browser test"); } }) }
      });
      const original = EventTarget.prototype.addEventListener;
      EventTarget.prototype.addEventListener = function(type, listener, options) {
        if (type === "click" && listener) {
          const list = registry.get(this) || [];
          list.push(listener);
          registry.set(this, list);
        }
        return original.call(this, type, listener, options);
      };
    });

    await page.addInitScript(() => localStorage.setItem("alfalqi_pdf_history_consent", "yes"));
    await page.goto(base, { waitUntil: "domcontentloaded" });
    // The editor intentionally hides most tools until their matching toolbar tab is selected.
    await page.locator("#hybrid-tab-smart").click();
    await page.locator("#file").setInputFiles(fixture);
    await page.locator(".wrap").first().waitFor({ state: "visible", timeout: 90000 });

    const audit = await page.evaluate(() => {
      const buttons = [...document.querySelectorAll("button")];
      const ids = buttons.map(button => button.id).filter(Boolean);
      const duplicateIds = [...new Set(ids.filter((id, index) => ids.indexOf(id) !== index))];
      const registry = window.__gotPdfClickRegistry;
      const rows = buttons.map((button, index) => {
        const chain = [];
        for (let node = button; node; node = node.parentNode) {
          const listeners = registry?.get(node) || [];
          if (listeners.length) chain.push({ target: node === document ? "document" : node === document.body ? "body" :
            node.id ? "#" + node.id : node.tagName?.toLowerCase(), count: listeners.length });
        }
        const windowListeners = registry?.get(window) || [];
        if (windowListeners.length) chain.push({ target: "window", count: windowListeners.length });
        const style = getComputedStyle(button);
        const visible = !!(button.getClientRects().length && style.visibility !== "hidden" && style.display !== "none" &&
          !button.closest("[hidden]"));
        const disabled = button.disabled || button.getAttribute("aria-disabled") === "true";
        const label = (button.getAttribute("aria-label") || button.getAttribute("title") ||
          button.innerText || button.textContent || "").trim().replace(/\\s+/g, " ");
        return { index, id: button.id || "(no id)", label: label.slice(0, 90), visible, disabled,
          clickHandler: typeof button.onclick === "function" || chain.length > 0, handlerChain: chain };
      });
      return {
        total: rows.length,
        duplicateIds,
        missingAccessibleNames: rows.filter(row => !row.label),
        enabledVisible: rows.filter(row => row.visible && !row.disabled).length,
        disabledOrHidden: rows.filter(row => !row.visible || row.disabled).length,
        unhandledEnabledVisible: rows.filter(row => row.visible && !row.disabled && !row.clickHandler),
        rows
      };
    });

    if (audit.duplicateIds.length) throw new Error("Duplicate button IDs: " + audit.duplicateIds.join(", "));
    if (audit.missingAccessibleNames.length) throw new Error("Buttons without accessible names: " +
      audit.missingAccessibleNames.map(row => row.id).join(", "));
    if (audit.unhandledEnabledVisible.length) throw new Error("Visible enabled buttons have no registered click handler: " +
      audit.unhandledEnabledVisible.map(row => row.id + " (" + row.label + ")").join("; "));
    if (pageErrors.length) throw new Error("Browser errors: " + pageErrors.join(" | "));

    // Exercise common, reversible navigation and panel actions with a real PDF loaded.
    const interactions = [];
    const clickAndCheck = async (id, check, description) => {
      const control = page.locator("#" + id);
      await control.waitFor({ state: "visible" });
      await control.click();
      await check();
      interactions.push({ id, description, status: "passed" });
    };
    await page.locator("#hybrid-tab-pages").click();
    await clickAndCheck("thumbs", async () => {
      await page.locator("#thumbsPanel").waitFor({ state: "visible" });
    }, "open page thumbnails");
    await page.locator("#thumbsClose").click();
    await page.locator("#hybrid-tab-edit").click();
    await clickAndCheck("ann", async () => {
      await page.locator("#anp").waitFor({ state: "visible" });
    }, "open annotation tools");
    await page.locator("#annToolsClose").click();
    await clickAndCheck("bcb", async () => {
      await page.locator("#bcm").waitFor({ state: "visible" });
    }, "open barcode panel");
    await page.locator("#bcx").click();
    await page.locator("#hybrid-tab-pages").click();
    await clickAndCheck("spl", async () => {
      await page.locator("#spm").waitFor({ state: "visible" });
    }, "open split dialog");
    await page.locator("#spx").click();
    await page.locator("#hybrid-tab-smart").click();
    await clickAndCheck("pdfSearchBtn", async () => {
      await page.locator("#pdfSearch").waitFor({ state: "visible" });
    }, "open local PDF search");
    await page.locator("#pdfSearchClose").click();

    // Add a real page image and verify that it survives a complete PDF download.
    await page.locator("#hybrid-tab-edit").click();
    await page.locator("#img").setInputFiles(path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law-page1.png"));
    await page.locator(".im").first().waitFor({ state: "visible" });
    const insertedImageObjects = await page.locator(".im").count();
    if (insertedImageObjects < 1) throw new Error("The image insertion tool did not create a visible image object.");
    await page.locator("#hybrid-tab-file").click();
    // Record which part of the real save pipeline is still running if the browser
    // stalls. This is diagnostic only; every wrapper delegates to the original function.
    await page.evaluate(() => {
      window.__saveDiagnostics = { stage: "before-save", startedAt: Date.now() };
      for (const [name, stage] of [["buildPdf", "buildPdf"], ["saveFile", "saveFile"],
        ["recordPdfVersion", "recordPdfVersion"], ["showReady", "showReady"]]) {
        const original = window[name];
        if (typeof original !== "function") continue;
        window[name] = async function(...args) {
          window.__saveDiagnostics.stage = stage + ":started";
          try {
            const result = await original.apply(this, args);
            window.__saveDiagnostics.stage = stage + ":finished";
            return result;
          } catch (error) {
            window.__saveDiagnostics.stage = stage + ":failed";
            window.__saveDiagnostics.error = String(error?.stack || error);
            throw error;
          }
        };
      }
    });
    // The editor intentionally presents a "ready to save" sheet in a normal browser.
    // The host downloads plugin is available only inside the ChatGPT app, so CI must
    // verify the actual Blob URL exposed by the sheet instead of waiting for a download event.
    // The host bridge is stubbed before application scripts run, so this test
    // exercises the normal browser ready-sheet and Blob URL path.

    // Force the browser/mobile save path so a runner-provided host bridge
    // cannot intercept the click and suppress the ready-to-save sheet.
    await page.evaluate(() => {
      Object.defineProperty(navigator, "userAgent", {
        configurable: true,
        value: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1"
      });
    });
    await page.locator("#save").click();
    try {
      // Playwright's third argument is the options object; the previous call accidentally
      // passed this timeout as the callback argument and silently used the 60s default.
      await page.waitForFunction(() => document.querySelector("#rdm")?.classList.contains("on") ||
        (document.querySelector("#toast")?.textContent || "").includes("تعذّر"), null, { timeout: 180000 });
    } catch (error) {
      const diagnostics = await page.evaluate(() => ({
        toast: document.querySelector("#toast")?.textContent || "",
        saveDisabled: document.querySelector("#save")?.disabled,
        modalClasses: document.querySelector("#rdm")?.className || "",
        savePipeline: window.__saveDiagnostics || null,
        browserEnvironment: { userAgent: navigator.userAgent, platform: navigator.platform, maxTouchPoints: navigator.maxTouchPoints, hostBridgePresent: typeof window.claude?.use === "function" },
        pageText: (document.body.innerText || "").slice(-1200)
      }));
      fs.writeFileSync("button-audit-results.json", JSON.stringify({
        status: "failed", stage: "pdf-save", diagnostics, pageErrors, browserConsoleErrors
      }, null, 2));
      throw new Error("PDF save flow did not reach the ready sheet: " + JSON.stringify({ diagnostics, pageErrors, browserConsoleErrors }) +
        " Original wait: " + error.message);
    }
    if (!(await page.locator("#rdm.on").isVisible())) {
      const toastText = await page.locator("#toast").textContent().catch(() => "");
      throw new Error("PDF save flow failed before showing the ready sheet: " + toastText + " | " +
        JSON.stringify({ pageErrors, browserConsoleErrors }));
    }
    const imagePdfArray = await page.evaluate(async () => {
      const link = document.querySelector("#rdd");
      if (!link?.href?.startsWith("blob:")) throw new Error("The save sheet did not expose a PDF Blob URL.");
      const response = await fetch(link.href);
      if (!response.ok) throw new Error("Could not read the prepared PDF Blob.");
      return Array.from(new Uint8Array(await response.arrayBuffer()));
    });
    const imagePdfBytes = Buffer.from(imagePdfArray);
    if (imagePdfBytes.subarray(0, 5).toString("ascii") !== "%PDF-") {
      throw new Error("The image-edited download is not a valid PDF.");
    }
    const savedImageCount = await page.evaluate(async base64 => {
      const raw = atob(base64);
      const data = Uint8Array.from(raw, char => char.charCodeAt(0));
      const pdf = await pdfjsLib.getDocument({ data }).promise;
      const firstPage = await pdf.getPage(1);
      const ops = await firstPage.getOperatorList();
      const imageOps = new Set([
        pdfjsLib.OPS.paintImageXObject,
        pdfjsLib.OPS.paintJpegXObject,
        pdfjsLib.OPS.paintImageMaskXObject,
        pdfjsLib.OPS.paintInlineImageXObject
      ].filter(value => value !== undefined));
      return ops.fnArray.filter(value => imageOps.has(value)).length;
    }, imagePdfBytes.toString("base64"));
    if (savedImageCount < 1) throw new Error("The saved PDF does not contain the inserted image.");
    interactions.push({ id: "img", description: "insert image and save edited PDF", status: "passed",
      inserted_objects: insertedImageObjects, saved_image_operations: savedImageCount });

    const report = {
      status: "passed",
      button_audit: {
        total: audit.total,
        enabled_visible: audit.enabledVisible,
        disabled_or_hidden: audit.disabledOrHidden,
        every_enabled_visible_button_has_click_handler: true,
        accessible_names_present: true,
        unique_ids: true
      },
      reversible_interactions: interactions,
      browser_errors: pageErrors,
      browser_console_errors: browserConsoleErrors
    };
    fs.writeFileSync("button-audit-results.json", JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
