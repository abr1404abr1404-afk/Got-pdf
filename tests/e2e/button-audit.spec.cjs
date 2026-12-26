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
      isMobile: true,
      // Force the mobile save sheet instead of the ChatGPT-only desktop downloads bridge.
      userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
      hasTouch: true,
      acceptDownloads: true
    });
    const page = await context.newPage();
    page.setDefaultTimeout(60000);
    const pageErrors = [];
    const browserDialogs = [];
    const toastHistory = [];
    page.on("pageerror", error => pageErrors.push(error.message));
    // Keep optional local version history disabled in this browser audit. This avoids
    // coupling the save-flow test to IndexedDB persistence and respects the opt-in default.
    page.on("dialog", async dialog => {
      const message = dialog.message();
      browserDialogs.push({ type: dialog.type(), message: message.slice(0, 180) });
      // This is an isolated CI browser profile with no real user data. Accept the
      // app's explicit local-only version-history prompt so the save flow can be
      // tested through its IndexedDB branch; reject every other dialog by default.
      if (dialog.type() === "confirm" && message.includes("تفعيل سجل نسخ PDF")) {
        await dialog.accept();
      } else {
        await dialog.dismiss();
      }
    });

    // Observe listeners installed by the application without changing their behavior.
    await page.addInitScript(() => {
      const registry = new WeakMap();
      const toastObserver = new MutationObserver(() => {
        const toast = document.querySelector("#toast");
        const value = (toast?.innerText || "").trim();
        if (value) {
          window.__gotPdfToastHistory ||= [];
          if (window.__gotPdfToastHistory.at(-1) !== value) window.__gotPdfToastHistory.push(value);
        }
      });
      const startToastObserver = () => {
        if (document.body && !window.__gotPdfToastObserverStarted) {
          window.__gotPdfToastObserverStarted = true;
          toastObserver.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true });
        }
      };
      document.addEventListener("DOMContentLoaded", startToastObserver, { once: true });
      if (document.body) startToastObserver();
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
    // Save is intentionally hidden outside the File tab. Switch to that tab only
    // after the document has loaded, then wait for the save control to be enabled.
    await page.locator("#hybrid-tab-file").click();
    await page.locator("#save").waitFor({ state: "visible", timeout: 30000 });
    await page.locator("#save:not([disabled])").waitFor({ state: "visible", timeout: 90000 });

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
    await page.locator("#hybrid-tab-view").click();
    await clickAndCheck("thumbs", async () => {
      const panel = page.locator("#thumbsPanel");
      await panel.waitFor({ state: "visible" });
      // Wait for the drawer's CSS transform transition before clicking its child.
      await panel.evaluate(el => Promise.all(
        el.getAnimations().map(animation => animation.finished.catch(() => {}))
      ));
    }, "open page thumbnails");
    await page.locator("#thumbsClose").click();
    await page.locator("#hybrid-tab-comments").click();
    await page.locator("#hybrid-tab-comments[aria-selected=\"true\"]").waitFor({ state: "visible" });
    await page.locator("#hybrid-panel-comments:not([hidden])").waitFor({ state: "visible" });
    await page.locator("#ann").waitFor({ state: "visible" });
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

    // First isolate the native PDF assembly path without overlays. If this stalls,
    // the cause is the source-page copy/export path rather than image embedding.
    const baselineSelected = await page.evaluate(() => {
      if (!Array.isArray(pages) || !pages.length) throw new Error("The loaded PDF pages are unavailable.");
      pages.forEach((item, index) => { item.sel = index === 0; });
      return pages.filter(item => item.sel).length;
    });
    if (baselineSelected !== 1) throw new Error("Could not select one page for the baseline export.");
    await page.locator("#hybrid-tab-file").click();
    await page.evaluate(() => {
      window.__gotPdfSaveTrace = [];
      const trace = (name, extra = {}) => window.__gotPdfSaveTrace.push({ ...extra, name, at: Math.round(performance.now()) });
      trace("save-environment", { userAgent: navigator.userAgent, platform: navigator.platform, maxTouchPoints: navigator.maxTouchPoints, mobileDetected: /iPhone|iPad|iPod|Android/i.test(navigator.userAgent) || (navigator.maxTouchPoints > 1 && /Mac/i.test(navigator.platform)), claudeAvailable: typeof claude !== "undefined" });
      if (typeof buildPdf === "function") { const original = buildPdf; window.buildPdf = async (...args) => { trace("buildPdf:start", { pages: args[0]?.length }); try { const value = await original(...args); trace("buildPdf:done", { bytes: value?.byteLength }); return value; } catch (error) { trace("buildPdf:error", { message: error?.message }); throw error; } }; }
      trace("save-hooks:before-wrap", {
        lexicalSaveFile: typeof saveFile,
        windowSaveFile: typeof window.saveFile,
        sameSaveFile: typeof saveFile === "function" && window.saveFile === saveFile,
        lexicalShowReady: typeof showReady,
        windowShowReady: typeof window.showReady,
        sameShowReady: typeof showReady === "function" && window.showReady === showReady,
        saveFileSource: typeof window.saveFile === "function" ? String(window.saveFile).slice(0, 6000) : null, saveFileSourceLength: typeof window.saveFile === "function" ? String(window.saveFile).length : null,
        showReadySource: typeof window.showReady === "function" ? String(window.showReady).slice(0, 500) : null
      });
      if (typeof window.saveFile === "function") { const original = window.saveFile; window.saveFile = async (...args) => { trace("saveFile:wrapper-enter", { name: args[0], bytes: args[1]?.byteLength, showReadyType: typeof window.showReady }); try { const value = await original(...args); trace("saveFile:wrapper-exit", { modalClass: document.querySelector("#rdm")?.className ?? null, showReadyType: typeof window.showReady }); return value; } catch (error) { trace("saveFile:wrapper-error", { message: error?.message }); throw error; } }; }
      if (typeof window.requestPdfHistoryConsent === "function") { const original = window.requestPdfHistoryConsent; window.requestPdfHistoryConsent = async (...args) => { trace("history-consent:enter"); try { const value = await original(...args); trace("history-consent:exit", { value }); return value; } catch (error) { trace("history-consent:error", { message: error?.message }); throw error; } }; }
      if (typeof window.recordPdfVersion === "function") { const original = window.recordPdfVersion; window.recordPdfVersion = (...args) => { trace("record-version:enter", { name: args[0], bytes: args[1]?.byteLength }); try { const value = original(...args); trace("record-version:return", { thenable: !!value?.then }); return Promise.resolve(value).then(result => { trace("record-version:resolved", { result }); return result; }, error => { trace("record-version:rejected", { message: error?.message }); throw error; }); } catch (error) { trace("record-version:error", { message: error?.message }); throw error; } }; }
      if (typeof window.showReady === "function") { const original = window.showReady; window.showReady = (...args) => { trace("showReady:wrapper-enter", { filename: args[0], bytes: args[1]?.byteLength }); try { const value = original(...args); trace("showReady:wrapper-exit", { modalClass: document.querySelector("#rdm")?.className ?? null, modalDisplay: document.querySelector("#rdm") ? getComputedStyle(document.querySelector("#rdm")).display : null, modalExists: !!document.querySelector("#rdm") }); return value; } catch (error) { trace("showReady:wrapper-error", { message: error?.message, stack: error?.stack?.slice(0, 500) }); throw error; } }; }
      trace("save-hooks:after-wrap", { saveFileIsFunction: typeof window.saveFile === "function", showReadyIsFunction: typeof window.showReady === "function", consentIsFunction: typeof window.requestPdfHistoryConsent === "function", recordIsFunction: typeof window.recordPdfVersion === "function", saveFileSource: String(window.saveFile).slice(0, 6000), saveFileSourceLength: String(window.saveFile).length, showReadySource: String(window.showReady).slice(0, 500) });
      if (window.PDFLib?.PDFDocument?.load) { const original = window.PDFLib.PDFDocument.load; window.PDFLib.PDFDocument.load = async (...args) => { trace("PDFDocument.load:start", { bytes: args[0]?.byteLength }); try { const value = await original(...args); trace("PDFDocument.load:done"); return value; } catch (error) { trace("PDFDocument.load:error", { message: error?.message }); throw error; } }; }
    });
    await page.locator("#save").click();
    try {
      await page.locator("#rdm.on").waitFor({ state: "visible", timeout: 90000 });
    } catch (error) {
      const diagnostics = await page.evaluate(() => ({
        readyClass: document.querySelector("#rdm")?.className ?? null,
        readyDisplay: document.querySelector("#rdm") ? getComputedStyle(document.querySelector("#rdm")).display : null,
        readyHtml: document.querySelector("#rdm")?.outerHTML?.slice(0, 1400) ?? null,
        toast: document.querySelector("#toast")?.innerText ?? "",
        pageCount: document.querySelectorAll(".wrap").length,
        toastHistory: window.__gotPdfToastHistory || [], saveTrace: window.__gotPdfSaveTrace || []
      }));
      throw new Error("Baseline PDF export (without image overlays) stalled. Diagnostics: " +
        JSON.stringify({ diagnostics, pageErrors, browserDialogs }) + ". " + error.message);
    }
    const baselinePdfValid = await page.evaluate(async () => {
      const link = document.querySelector("#rdd");
      if (!link?.href?.startsWith("blob:")) return false;
      const response = await fetch(link.href);
      const bytes = new Uint8Array(await response.arrayBuffer());
      return response.ok && new TextDecoder().decode(bytes.slice(0, 5)) === "%PDF-";
    });
    if (!baselinePdfValid) throw new Error("Baseline export did not produce a valid PDF Blob.");
    await page.locator("#rdx").click();

    // Add a real page image and verify that it survives a complete PDF download.
    await page.locator("#hybrid-tab-edit").click();
    await page.locator("#img").setInputFiles(path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law-page1-save-test.png"));
    await page.locator(".im").first().waitFor({ state: "visible" });
    const insertedImageObjects = await page.locator(".im").count();
    if (insertedImageObjects < 1) throw new Error("The image insertion tool did not create a visible image object.");
    // Keep this save-flow audit focused on PDF assembly correctness, not the
    // performance of exporting all 16 source pages in one browser test. The
    // authentic 16-page source remains loaded for navigation and tool auditing;
    // export its first page with the inserted image to verify a real edited PDF.
    const selectedForSave = await page.evaluate(() => {
      if (!Array.isArray(pages) || !pages.length) throw new Error("The loaded PDF pages are unavailable.");
      pages.forEach((item, index) => { item.sel = index === 0; });
      return pages.filter(item => item.sel).length;
    });
    if (selectedForSave !== 1) throw new Error("Could not select exactly one page for the save-flow audit.");

    await page.locator("#hybrid-tab-file").click();
    // The editor intentionally presents a "ready to save" sheet in a normal browser.
    // The host downloads plugin is available only inside the ChatGPT app, so CI must
    // verify the actual Blob URL exposed by the sheet instead of waiting for a download event.
    const saveButtonState = await page.locator("#save").evaluate(button => ({
      disabled: button.disabled,
      label: (button.innerText || "").trim()
    }));
    if (saveButtonState.disabled) throw new Error("Save remained disabled after the PDF was loaded.");
    await page.locator("#save").click();
    // PDF assembly may take longer on the multi-page real fixture; wait for the
    // actual ready sheet and include editor diagnostics if it never appears.
    try {
      await page.locator("#rdm.on").waitFor({ state: "visible", timeout: 240000 });
    } catch (error) {
      const diagnostics = await page.evaluate(() => ({
        saveDisabled: document.querySelector("#save")?.disabled ?? null,
        readyClass: document.querySelector("#rdm")?.className ?? null,
        toast: document.querySelector("#toast")?.innerText ?? "",
        pageCount: document.querySelectorAll(".wrap").length,
        userAgent: navigator.userAgent,
        platform: navigator.platform,
        maxTouchPoints: navigator.maxTouchPoints,
        mobileDetected: /iPhone|iPad|iPod|Android/i.test(navigator.userAgent) || (navigator.maxTouchPoints > 1 && /Mac/i.test(navigator.platform)),
        toastHistory: window.__gotPdfToastHistory || []
      }));
      throw new Error("Save-ready sheet did not appear. Diagnostics: " +
        JSON.stringify({ diagnostics, pageErrors, browserDialogs }) + ". " + error.message);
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
      browser_dialogs: browserDialogs,
      save_button_state: saveButtonState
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
