const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");

const base = process.env.APP_URL || "http://127.0.0.1:4173";
const fixture = path.join(process.cwd(), "tests/e2e/fixtures/real-dubai-law.pdf");
const artifactDir = path.join(process.cwd(), "tests/e2e/artifacts");
const reportPath = path.join(artifactDir, "editcore-arabic-roundtrip.json");
const outputPdf = path.join(artifactDir, "editcore-arabic-roundtrip.pdf");
const invisible = /[\u200B\u2060]/g;
const clean = value => String(value || "").replace(invisible, "");

function graphemeBoundaries(value) {
  const text = clean(value);
  const segmenter = new Intl.Segmenter("ar", { granularity: "grapheme" });
  return [0, ...Array.from(segmenter.segment(text), part => part.index + part.segment.length)];
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({
      viewport: { width: 390, height: 844 },
      deviceScaleFactor: 2,
      isMobile: true,
      hasTouch: true,
      acceptDownloads: true,
    });
    const page = await context.newPage();
    page.setDefaultTimeout(30000);
    const pageErrors = [];
    const failedRequests = [];
    const engineResponses = [];
    const consoleErrors = [];
    page.on("pageerror", error => pageErrors.push({
      message: error.message, stack: error.stack || "",
      name: error.name,
    }));
    page.on("console", message => {
      if (message.type() === "error") {
        const location = message.location();
        consoleErrors.push({
          text: message.text(),
          url: location.url || "",
          lineNumber: location.lineNumber ?? null,
          columnNumber: location.columnNumber ?? null,
        });
      }
    });
    page.on("response", response => {
      if (/\.m?js(?:\?|$)/i.test(response.url())) {
        engineResponses.push({ url: response.url(), status: response.status(), contentType: response.headers()["content-type"] || "" });
      }
    });
    page.on("requestfailed", request => failedRequests.push({
      url: request.url(),
      error: request.failure()?.errorText || "request failed",
    }));
    page.on("response", response => {
      if (/pdfium|jsdelivr|raw\.githubusercontent/i.test(response.url())) {
        engineResponses.push({ url: response.url(), status: response.status() });
      }
    });

    await page.goto(base + "/edit-pdf-text.html?testhooks=1", { waitUntil: "domcontentloaded" });
    await page.locator("#pdf-source").setInputFiles(fixture);

    try {
      await page.waitForFunction(() => {
        const app = document.getElementById("text-editor-app");
        const status = document.getElementById("editor-status")?.textContent || "";
        const toast = document.getElementById("toast")?.textContent || "";
        return (app && !app.hidden) ||
          status.includes("تعذر فتح الملف") ||
          toast.includes("Failed to load the WASM engine") ||
          document.title.startsWith("JSERROR:") ||
          document.title.startsWith("UNHANDLED:");
      }, null, { timeout: 90000 });
    } catch (error) {
      const diagnostic = await page.evaluate(() => ({
        title: document.title,
        status: document.getElementById("editor-status")?.textContent || "",
        toast: document.getElementById("toast")?.textContent || "",
        bodyText: document.body.innerText.slice(-1800),
        entryHidden: !!document.getElementById("editor-entry")?.hidden,
        editorHidden: !!document.getElementById("text-editor-app")?.hidden,
        appScripts: [...document.scripts].map(script => script.src || "inline module"),
        moduleScripts: [...document.querySelectorAll('script[type="module"]')].map(script => ({ src: script.src, text: script.textContent.slice(0, 500) })),
      }));
      fs.mkdirSync(artifactDir, { recursive: true });
      await page.screenshot({ path: path.join(artifactDir, "editcore-boot-timeout.png"), fullPage: true });
      throw new Error("EditCore boot did not reach a terminal state within 90s: " +
        JSON.stringify({ diagnostic, pageErrors, consoleErrors: consoleErrors.slice(-20),
          failedRequests: failedRequests.slice(-12), engineResponses: engineResponses.slice(-12) }) + " Original: " + error.message);
    }

    const boot = await page.evaluate(() => ({
      editorVisible: !document.getElementById("text-editor-app").hidden,
      status: document.getElementById("editor-status")?.textContent || "",
      title: document.title,
      hooks: !!window.__editCoreTest,
    }));
    if (!boot.editorVisible) {
      throw new Error("The real PDF editor did not boot: " + JSON.stringify({
        ...boot, pageErrors, failedRequests: failedRequests.slice(-8),
      }));
    }

    await page.locator("#pageWrap").waitFor({ state: "visible" });
    await page.locator("#inspector").waitFor({ state: "visible" });
    await page.waitForFunction(() => window.__editCoreTest?.paragraphs?.().length > 0);
    // Use a body-text page rather than the cover's unusual embedded-font title.
    await page.evaluate(() => window.__editCoreTest.goToPage(1));
    await page.waitForFunction(() => window.__editCoreTest.pageIndex() === 1);
    await page.waitForFunction(() => window.__editCoreTest.paragraphs().length > 0);

    // Save the untouched source document before entering edit mode. This
    // separates source-document serialization from edits/commit mutations.
    const baselineBytes = await page.evaluate(() => window.__editCoreTest.saveRawNoRegenForTest());
    if (!baselineBytes?.length) throw new Error("Untouched baseline save returned no PDF bytes");
    fs.mkdirSync(artifactDir, { recursive: true });
    const baselineSavePath = outputPdf.replace(/\.pdf$/i, "-untouched-baseline.pdf");
    fs.writeFileSync(baselineSavePath, Buffer.from(baselineBytes));

    const controls = await page.evaluate(() => {
      const ids = ["fFamily", "fSize", "fColor", "fAlign", "fToggles", "fDir"];
      const result = {};
      for (const id of ids) {
        const el = document.getElementById(id);
        if (!el) {
          result[id] = { visible: false, missing: true };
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
      if (!state.visible) throw new Error("Mobile format control hidden: " + id + " " + JSON.stringify(state));
    }
    if (!["auto", "scroll"].includes(controls.inspector.overflowY)) {
      throw new Error("Mobile format panel is not independently scrollable: " + JSON.stringify(controls.inspector));
    }

    const candidates = await page.evaluate(() =>
      window.__editCoreTest.paragraphs().filter(p =>
        p.editable && p.rtl && /[\u0600-\u06FF]/.test(p.text) &&
        !/[A-Za-z]/.test(p.text) && p.text.replace(/[\u200B\u2060\s]/g, "").length >= 30
      )
    );
    let chosen = null;
    let mobileFocusScroll = null;
    for (const paragraph of candidates) {
      const beforeFocus = await page.evaluate(() => ({
        stage: document.getElementById("stage")?.scrollTop ?? 0,
        window: window.scrollY,
        document: document.scrollingElement?.scrollTop ?? 0,
      }));
      const editing = await page.evaluate(id => window.__editCoreTest.beginEdit(id), paragraph.id);
      const afterFocus = await page.evaluate(() => ({
        stage: document.getElementById("stage")?.scrollTop ?? 0,
        window: window.scrollY,
        document: document.scrollingElement?.scrollTop ?? 0,
      }));
      if (editing?.locked && editing.rtl) {
        chosen = { paragraph, editing };
        mobileFocusScroll = {
          before: beforeFocus,
          after: afterFocus,
          visualHeight: await page.locator("#text-editor-app").evaluate(el => getComputedStyle(el).height),
          viewportHeight: await page.evaluate(() => window.visualViewport?.height ?? window.innerHeight),
        };
        break;
      }
      await page.evaluate(() => window.__editCoreTest.cancel());
    }
    if (!chosen) {
      throw new Error("No real editable RTL Arabic paragraph was found. Candidates: " +
        JSON.stringify(candidates.slice(0, 8)));
    }
    for (const scroller of ["stage", "window", "document"]) {
      if (Math.abs(mobileFocusScroll.after[scroller] - mobileFocusScroll.before[scroller]) > 1) {
        throw new Error("Opening the selected Arabic paragraph moved the mobile PDF viewport (" +
          scroller + "): " + JSON.stringify(mobileFocusScroll));
      }
    }
    const before = clean(chosen.editing.text);
    const boundaries = graphemeBoundaries(before);
    if (boundaries.length < 5) throw new Error("Arabic paragraph too short for caret regression test");

    const editor = page.locator(".editor [contenteditable='true']");
    await editor.waitFor({ state: "visible" });

    // Visual left in an RTL paragraph advances to the next logical grapheme.
    const arrowStart = boundaries[2];
    const arrowExpected = boundaries[3];
    await page.evaluate(offset => window.__editCoreTest.setCaret(offset), arrowStart);
    await editor.press("ArrowLeft");
    const afterLeft = await page.evaluate(() => window.__editCoreTest.caret());
    if (afterLeft !== arrowExpected) {
      throw new Error("RTL ArrowLeft moved to the wrong logical grapheme: " +
        JSON.stringify({ arrowStart, afterLeft, arrowExpected, before }));
    }
    await editor.press("ArrowRight");
    const afterRight = await page.evaluate(() => window.__editCoreTest.caret());
    if (afterRight !== arrowStart) {
      throw new Error("RTL ArrowRight did not return to the previous grapheme: " +
        JSON.stringify({ arrowStart, afterRight, before }));
    }

    // Backspace at logical end must remove the preceding grapheme, not the
    // visually adjacent character on the wrong side or a partial diacritic.
    const beforeBackspace = clean((await page.evaluate(() => window.__editCoreTest.editing())).text);
    const backspaceBoundaries = graphemeBoundaries(beforeBackspace);
    const expectedBackspace = beforeBackspace.slice(0, backspaceBoundaries[backspaceBoundaries.length - 2]);
    await page.evaluate(length => window.__editCoreTest.setCaret(length), beforeBackspace.length);
    const caretBeforeBackspace = await page.evaluate(() => {
      const sel = window.getSelection();
      const node = sel?.anchorNode;
      return {
        logicalCaret: window.__editCoreTest.caret(),
        anchorOffset: sel?.anchorOffset ?? null,
        anchorText: node?.textContent ?? null,
        anchorNodeType: node?.nodeType ?? null,
        editorText: document.querySelector(".editor [contenteditable='true']")?.textContent ?? null,
      };
    });
    await editor.press("Backspace");
    try {
      await page.waitForFunction(expected =>
        String(window.__editCoreTest.editing()?.text || "").replace(/[\u200B\u2060]/g, "") === expected, expectedBackspace);
    } catch (error) {
      const diagnostic = await page.evaluate(() => {
        const ed = document.querySelector(".editor [contenteditable='true']");
        const sel = window.getSelection();
        const node = sel?.anchorNode;
        return {
          liveText: window.__editCoreTest.editing()?.text ?? null,
          liveTextClean: String(window.__editCoreTest.editing()?.text || "").replace(/[\u200B\u2060]/g, ""),
          logicalCaret: window.__editCoreTest.caret(),
          selection: {
            anchorOffset: sel?.anchorOffset ?? null,
            focusOffset: sel?.focusOffset ?? null,
            anchorText: node?.textContent ?? null,
            anchorNodeType: node?.nodeType ?? null,
            anchorParent: node?.parentElement?.outerHTML?.slice(0, 1000) ?? null,
            isCollapsed: sel?.isCollapsed ?? null,
          },
          editorText: ed?.textContent ?? null,
          editorHtml: ed?.innerHTML ?? null,
          editing: window.__editCoreTest.editing(),
          lastDelete: window.__editCoreLastDelete || null,
          deletionProbePresent: !!window.__editCoreLastDelete,
        };
      });
      await page.screenshot({ path: path.join(artifactDir, "editcore-backspace-failure.png"), fullPage: true });
      throw new Error("Arabic Backspace did not remove the preceding grapheme: " +
        JSON.stringify({ beforeBackspace, expectedBackspace, caretBeforeBackspace, diagnostic,
          pageErrors, consoleErrors: consoleErrors.slice(-12), failedRequests: failedRequests.slice(-8) }) +
        " Original: " + error.message);
    }
    const afterBackspace = clean((await page.evaluate(() => window.__editCoreTest.editing())).text);

    // Delete at logical start must remove the first complete grapheme.
    const deleteBoundaries = graphemeBoundaries(afterBackspace);
    const expectedDelete = afterBackspace.slice(deleteBoundaries[1]);
    await page.evaluate(() => window.__editCoreTest.setCaret(0));
    await editor.press("Delete");
    await page.waitForFunction(expected =>
      String(window.__editCoreTest.editing()?.text || "").replace(/[\u200B\u2060]/g, "") === expected, expectedDelete);
    const afterDelete = clean((await page.evaluate(() => window.__editCoreTest.editing())).text);

    await page.evaluate(() => window.__editCoreTest.commit());
    const committed = clean(await page.evaluate(id => window.__editCoreTest.textFor(id), chosen.paragraph.id));
    // The editable DOM stores visual soft lines as separate .eline blocks, so
    // textContent joins them; parseEditor intentionally restores those line
    // boundaries as newline characters in the committed PDF model.
    const pageTextAfterCommit = await page.evaluate(() => window.__editCoreTest.pageTextSnapshot());
    const committedWithoutLineBreaks = committed.replace(/\n/g, "");
    const originalLineBreaks = (chosen.paragraph.text.match(/\n/g) || []).length;
    const committedLineBreaks = (committed.match(/\n/g) || []).length;
    if (committedWithoutLineBreaks !== afterDelete || committedLineBreaks !== originalLineBreaks) {
      throw new Error("Committed PDF model text differs from the live edited text: " +
        JSON.stringify({ committed, afterDelete, originalLineBreaks, committedLineBreaks }));
    }

    fs.mkdirSync(artifactDir, { recursive: true });
    const spliceDiagnostics = await page.evaluate(() => window.__editCoreTest.spliceDiagnostics());
    // Capture a save without regenerating page content to isolate PDFium's
    // page-content regeneration from document serialization.
    const rawBytes = await page.evaluate(() => window.__editCoreTest.saveRawNoRegenForTest());
    if (!rawBytes?.length) throw new Error("No-regeneration diagnostic save returned no PDF bytes");
    const rawSavePath = outputPdf.replace(/\.pdf$/i, "-no-regen.pdf");
    fs.writeFileSync(rawSavePath, Buffer.from(rawBytes));
    // Keep production font-dealiasing enabled for the baseline export test.
    // Each export below starts from the same in-memory document state.
    // Isolate paint normalization while keeping normal font dealiasing active.
    await page.evaluate(() => window.__editCoreTest.skipPaintNormalizeForTest());
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.evaluate(() => window.__editCoreTest.save()),
    ]);
    await download.saveAs(outputPdf);
    const fullSavePath = outputPdf.replace(/\.pdf$/i, "-full-save.pdf");
    const [fullDownload] = await Promise.all([
      page.waitForEvent("download"),
      page.evaluate(() => window.__editCoreTest.saveFull()),
    ]);
    await fullDownload.saveAs(fullSavePath);
    const incrementalSavePath = outputPdf.replace(/\.pdf$/i, "-incremental-save.pdf");
    const [incrementalDownload] = await Promise.all([
      page.waitForEvent("download"),
      page.evaluate(() => window.__editCoreTest.saveIncremental()),
    ]);
    await incrementalDownload.saveAs(incrementalSavePath);
    const saveDiagnosticsAfterExports = await page.evaluate(() => window.__editCoreTest.saveDiagnostics());
    fs.writeFileSync(reportPath, JSON.stringify({
      source: path.basename(fixture),
      paragraphId: chosen.paragraph.id,
      before,
      afterBackspace,
      afterDelete,
      committed,
      pageTextAfterCommit,
      outputPdf,
      rawSavePath,
      baselineSavePath,
      fullSavePath,
      incrementalSavePath,
      spliceDiagnostics,
      saveDiagnosticsAfterExports,
      controls,
      rtlArrow: { start: arrowStart, afterLeft, afterRight, expectedLeft: arrowExpected },
      errors: pageErrors,
      failedRequests,
    }, null, 2), "utf8");

    if (pageErrors.length) throw new Error("Browser errors: " + pageErrors.join(" | "));
    console.log(JSON.stringify({
      status: "passed",
      fixture: path.basename(fixture),
      actualPdfTextEditor: true,
      rtlCaretNavigation: "passed",
      backspaceGraphemeDeletion: "passed",
      deleteGraphemeDeletion: "passed",
      commitToPdfModel: "passed",
      savedPdf: outputPdf,
      mobileFormattingControls: "visible and scrollable",
      errors: pageErrors,
    }, null, 2));
    await context.close();
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exit(1);
});
