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
      acceptDownloads: true
    });
    const page = await context.newPage();
    page.setDefaultTimeout(60000);
    const pageErrors = [];
    const dialogs = [];
    const embeddedEditorApiRequests = [];
    page.on("request", request => {
      const frameUrl = request.frame()?.url() || "";
      if (frameUrl.includes("edit-pdf-text.html") && /\/api\//.test(request.url())) {
        embeddedEditorApiRequests.push(request.url());
      }
    });
    page.on("pageerror", error => pageErrors.push(error.message));
    page.on("dialog", async dialog => {
      dialogs.push(dialog.message());
      if (dialog.type() === "confirm" &&
          dialog.message().includes("يتطلب فحص المحركات إرسال نسخة")) {
        await dialog.accept();
      } else {
        await dialog.dismiss();
      }
    });

    const smartEditApiRequests = [];
    page.on("request", request => {
      if (/\/api\//.test(request.url())) smartEditApiRequests.push(request.url());
    });

    await page.goto(base, { waitUntil: "domcontentloaded" });
    await page.locator("#file").setInputFiles(fixture);
    await page.locator(".wrap").first().waitFor({ state: "visible", timeout: 90000 });

    // The Render tools panel must open the already-selected PDF directly,
    // without showing the diagnostics modal or asking for a second file.
    await page.locator("#hybrid-tab-smart").click();
    const renderEditorButton = page.locator("#renderToolsButton");
    await renderEditorButton.waitFor({ state: "visible" });
    await renderEditorButton.click();
    await page.locator("#nativePdfEditorFrame").waitFor({ state: "visible", timeout: 90000 });
    const renderEditorFrame = page.frameLocator("#nativePdfEditorFrame");
    await renderEditorFrame.locator('#text-editor-app[data-opened-file-name="real-dubai-law.pdf"]')
      .waitFor({ state: "visible", timeout: 120000 });
    if (await page.locator("#renderToolsModal.on").count()) {
      throw new Error("Opening the current PDF from Render tools unexpectedly showed the diagnostics modal.");
    }
    await page.locator("#nativePdfEditorOverlayClose").click();
    await page.locator("#nativePdfEditorOverlay").waitFor({ state: "detached" });
    await page.locator("#hybrid-tab-file").click();

    // The current product exposes one Smart Edit action, not the retired
    // hybrid tabs or a separate "inspect engines" toolbar button.
    const smartEditButton = page.locator("#smartEditPdf");
    await smartEditButton.waitFor({ state: "attached" });
    await page.locator("#save:not([disabled])").waitFor({ state: "visible" });
    await page.locator(".hr2").evaluate(element => {
      const button = element.querySelector("#smartEditPdf");
      if (button) button.scrollIntoView({ block: "nearest", inline: "nearest" });
    });
    const toolbarState = await smartEditButton.evaluate(element => {
      const details = [];
      for (let node = element; node && details.length < 5; node = node.parentElement) {
        const style = getComputedStyle(node);
        const rect = node.getBoundingClientRect();
        details.push({
          tag: node.tagName,
          id: node.id,
          className: String(node.className || ""),
          display: style.display,
          visibility: style.visibility,
          hidden: node.hidden,
          rect: { x: rect.x, y: rect.y, width: rect.width, height: rect.height }
        });
      }
      return details;
    });
    if (!(await smartEditButton.isVisible())) {
      throw new Error("Smart Edit toolbar action is not visible after loading a PDF: " + JSON.stringify(toolbarState));
    }
    const smartEditPanel = await smartEditButton.evaluate(element => element.closest(".hybrid-panel")?.id || "");
    if (smartEditPanel !== "hybrid-panel-file") {
      throw new Error("Smart Edit must remain in the default File tab, not a hidden secondary panel: " + smartEditPanel);
    }
    await smartEditButton.click();
    await page.locator("#engineInspectionReport.on").waitFor({ state: "visible", timeout: 90000 });

    if (smartEditApiRequests.length) {
      throw new Error("Smart Edit must remain browser-local and make no API requests: " + smartEditApiRequests.join(", "));
    }
    const title = await page.locator("#engineInspectionReportTitle").textContent();
    if (!title.includes("تقرير فحص محركات PDF")) {
      throw new Error("The inspection report dialog title is missing: " + title);
    }
    const reportText = await page.locator("#engineInspectionReport").innerText();
    for (const expected of ["مقاطع النص المكتشفة", "مطابقة المحركات (غير متاحة في التحليل المحلي)", "العناصر المتجهية", "الأبعاد (نقطة)"]) {
      if (!reportText.includes(expected)) throw new Error("Inspection report is missing: " + expected);
    }
    if (!reportText.includes("real-dubai-law.pdf")) {
      throw new Error("Report does not identify the inspected PDF.");
    }

    const downloadPromise = page.waitForEvent("download");
    await page.locator("#engineInspectionReport button").filter({ hasText: "تنزيل التقرير JSON" }).click();
    const download = await downloadPromise;
    const savedPath = await download.path();
    if (!savedPath) throw new Error("Inspection JSON download did not produce a file.");
    const payload = JSON.parse(fs.readFileSync(savedPath, "utf8"));
    if (payload.schema_version !== "1.0" || payload.documents?.length !== 1) {
      throw new Error("Inspection report JSON has an unexpected schema.");
    }
    if (payload.documents[0].analysis_mode !== "local_only") {
      throw new Error("Inspection report must disclose local-only analysis mode: " + payload.documents[0].analysis_mode);
    }
    const savedSummary = payload.documents[0].summary;
    if (!Number.isFinite(savedSummary.pageCount) || savedSummary.pageCount < 1) {
      throw new Error("Downloaded report does not contain page summary data.");
    }
    if (Object.hasOwn(payload.documents[0], "pdf_bytes") || Object.hasOwn(payload.documents[0], "data")) {
      throw new Error("Downloaded report must not include original PDF bytes.");
    }
    if (!payload.report_scope.includes("no PDF bytes")) {
      throw new Error("Downloaded report must disclose its structural-only scope.");
    }

    // The report's single editor action must hand the same local PDF bytes to
    // the product-owned PDFium editor inside the Alfalqi interface.
    await page.locator("#engineInspectionReport .engine-report-native-edit").click();
    const nativeEditor = page.frameLocator("#nativePdfEditorFrame");
    const editorApp = nativeEditor.locator("#text-editor-app");
    await editorApp.waitFor({ state: "visible", timeout: 120000 });
    await nativeEditor.locator("#text-editor-app[data-opened-file-name=\"real-dubai-law.pdf\"]").waitFor({ state: "visible", timeout: 120000 });
    const openedName = await editorApp.getAttribute("data-opened-file-name");
    if (openedName !== "real-dubai-law.pdf") {
      throw new Error("Native editor did not confirm opening the inspected PDF: " + openedName);
    }
    if (embeddedEditorApiRequests.length) {
      throw new Error("Embedded local editor unexpectedly called the Alfalqi API: " + embeddedEditorApiRequests.join(", "));
    }
    await page.locator("#nativePdfEditorOverlayClose").click();
    await page.locator("#nativePdfEditorOverlay").waitFor({ state: "detached" });

    await page.locator("#engineInspectionReport button").filter({ hasText: "إغلاق" }).click();
    await page.locator("#engineInspectionReport.on").waitFor({ state: "hidden" });
    if (pageErrors.length) throw new Error("Browser errors: " + pageErrors.join(" | "));
    console.log(JSON.stringify({
      status: "passed",
      smartEditApiRequests: smartEditApiRequests.length,
      analysisMode: payload.documents[0].analysis_mode,
      pages: savedSummary.pageCount,
      matchedTextObjects: savedSummary.matching.matchedTextObjects,
      browserTextObjects: savedSummary.matching.browserTextObjects,
      downloadedJson: true,
      dialogs
    }));
    await context.close();
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
