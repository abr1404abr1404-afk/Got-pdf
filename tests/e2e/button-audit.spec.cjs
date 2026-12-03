const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");

const base = process.env.APP_URL || "http://127.0.0.1:4173";
const fixture = path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law.pdf");

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      acceptDownloads: true,
      // Exercise the browser save-sheet fallback used by mobile Safari/iOS.
      // Desktop host-download integration is not available in CI.
      userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
    });
    const page = await context.newPage();
    // Keep the browser test deterministic: exercise the normal ready-to-save
    // sheet rather than any optional host download bridge.
    await page.addInitScript(() => {
      window.claude = { use: async () => null };
      window.confirm = () => false;
    });
    page.on("dialog", dialog => dialog.dismiss());
    page.setDefaultTimeout(60000);
    const pageErrors = [];
    page.on("pageerror", error => pageErrors.push(error.message));

    // Observe listeners installed by the application without changing their behavior.
    await page.addInitScript(() => {
      const registry = new WeakMap();
      Object.defineProperty(window, "__gotPdfClickRegistry", { value: registry });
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
    // The editor intentionally presents a "ready to save" sheet in a normal browser.
    // The host downloads plugin is available only inside the ChatGPT app, so CI must
    // verify the actual Blob URL exposed by the sheet instead of waiting for a download event.
    const saveButton = page.locator("#save");
    await saveButton.waitFor({ state: "visible" });
    if (await saveButton.isDisabled()) throw new Error("Save is disabled after inserting an image; PDF editor state did not enable export.");
    await page.evaluate(() => {
      window.__saveTrace = [];
      const trace = (event, detail) => window.__saveTrace.push({ event, detail: detail || null, at: performance.now() });
      window.addEventListener("error", event => trace("window-error", event.message));
      window.addEventListener("unhandledrejection", event => trace("unhandled-rejection", event.reason?.stack || String(event.reason)));
      const toastNode = document.querySelector("#toast");
      if (toastNode) new MutationObserver(() => trace("toast-mutation", {
        text: toastNode.textContent, display: getComputedStyle(toastNode).display
      })).observe(toastNode, { childList: true, subtree: true, characterData: true, attributes: true });
      const originalBuild = window.buildPdf;
      if (typeof originalBuild === "function") window.buildPdf = async (...args) => {
        trace("buildPdf-start", { pages: args[0]?.length });
        try { const result = await originalBuild(...args); trace("buildPdf-end", { bytes: result?.length }); return result; }
        catch (error) { trace("buildPdf-error", error?.stack || String(error)); throw error; }
      };
      const originalSave = window.saveFile;
      if (typeof originalSave === "function") window.saveFile = async (...args) => {
        trace("saveFile-start", { name: args[0], bytes: args[1]?.length, mime: args[2] });
        try { const result = await originalSave(...args); trace("saveFile-end"); return result; }
        catch (error) { trace("saveFile-error", error?.stack || String(error)); throw error; }
      };
      const button = document.querySelector("#save"), originalClick = button?.onclick;
      if (button && typeof originalClick === "function") button.onclick = function(...args) {
        trace("save-click-handler-enter");
        try {
          const result = originalClick.apply(this, args);
          if (result?.then) result.then(() => trace("save-click-handler-resolved"))
            .catch(error => trace("save-click-handler-rejected", error?.stack || String(error)));
          return result;
        } catch (error) { trace("save-click-handler-threw", error?.stack || String(error)); throw error; }
      };
    });
    await saveButton.click();
    try {
      await page.waitForFunction(() => {
        const modal = document.querySelector("#rdm");
        const message = document.querySelector("#toast")?.textContent || "";
        return modal?.classList.contains("on") || /تعذّر|خطأ|فشل/.test(message);
      }, null, { timeout: 20000 });
    } catch (error) {
      const diagnostic = await page.evaluate(() => {
        const button = document.querySelector("#save");
        let appState = null, appStateError = null;
        try { appState = eval("({ pageCount: pages.length, documentCount: docs.length, buildPdfType: typeof buildPdf, toastType: typeof toast, historyConsent: pdfHistorySessionChoice })"); }
        catch (error) { appStateError = error && error.message || String(error); }
        return {
          saveDisabled: !!button?.disabled,
          saveVisible: !!(button?.getClientRects().length),
          saveOnclickType: typeof button?.onclick,
          saveOnclickSource: button?.onclick ? String(button.onclick).slice(0, 1200) : null,
          appState, appStateError,
          readyModalClass: document.querySelector("#rdm")?.className || "",
          toast: document.querySelector("#toast")?.textContent || "",
          toastDisplay: getComputedStyle(document.querySelector("#toast")).display,
          activeElement: document.activeElement?.id || document.activeElement?.tagName || null,
          location: location.href,\n          saveTrace: window.__saveTrace || []
        };
      });
      throw new Error("Save action did not finish: " + JSON.stringify(diagnostic));
    }
    const saveState = await page.evaluate(() => ({
      modalVisible: !!document.querySelector("#rdm")?.classList.contains("on"),
      toast: document.querySelector("#toast")?.textContent || ""
    }));
    if (!saveState.modalVisible) throw new Error("PDF save preparation failed: " + saveState.toast);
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
      browser_errors: pageErrors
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
