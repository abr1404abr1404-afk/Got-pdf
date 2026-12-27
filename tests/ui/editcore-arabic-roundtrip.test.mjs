import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chromium } from "playwright";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";

const root = process.cwd();
const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), "alfalqi-editcore-arabic-"));
const fixturePath = path.join(tempDir, "arabic-source.pdf");
const preservedArabicCases = [
  "السلام",
  "عليكم",
  "رقم الطلب 12345",
  "المرجع العربي",
  "Order A-17",
  "Customer Invoice A-17",
  "الأرقام العربية",
  "اللاتينية 67890",
  "علامات الترقيم",
  "اختبار",
];
let server;
let browser;
let baseUrl;

before(async () => {
  execFileSync("python", ["tests/ui/create_editcore_arabic_fixture.py", fixturePath], {
    cwd: root,
    stdio: "inherit"
  });
  server = http.createServer((request, response) => {
    const pathname = new URL(request.url, "http://127.0.0.1").pathname;
    const target = path.resolve(root, "." + decodeURIComponent(pathname));
    if (!target.startsWith(root + path.sep)) {
      response.writeHead(403).end();
      return;
    }
    try {
      const body = fs.readFileSync(target);
      const ext = path.extname(target);
      const type = ext === ".html" ? "text/html; charset=utf-8" :
        ext === ".js" ? "text/javascript; charset=utf-8" :
        ext === ".css" ? "text/css; charset=utf-8" : "application/octet-stream";
      response.writeHead(200, { "content-type": type });
      response.end(body);
    } catch {
      response.writeHead(404).end("Not found");
    }
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  baseUrl = "http://127.0.0.1:" + server.address().port;
  browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROMIUM_PATH || undefined,
  });
});

after(async () => {
  await browser?.close();
  await new Promise(resolve => server?.close(resolve));
  fs.rmSync(tempDir, { recursive: true, force: true });
});

test("Arabic RTL edits either export through verified splice or fail closed", { timeout: 240000 }, async () => {
  const page = await browser.newPage({ acceptDownloads: true });
  const pageErrors = [];
  page.on("pageerror", error => pageErrors.push(error.message));
  await page.addInitScript(() => {
    window.__testPageErrors = [];
    window.addEventListener("error", event => {
      window.__testPageErrors.push({
        message: event.message,
        filename: event.filename,
        line: event.lineno,
        column: event.colno,
        stack: event.error?.stack || ""
      });
    });
    window.addEventListener("unhandledrejection", event => {
      window.__testPageErrors.push({
        message: String(event.reason?.message || event.reason),
        stack: event.reason?.stack || ""
      });
    });
  });
  const consoleErrors = [];
  const failedRequests = [];
  page.on("console", message => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });
  page.on("requestfailed", request => failedRequests.push({
    url: request.url(),
    error: request.failure()?.errorText || "unknown"
  }));
  page.on("pageerror", error => page.evaluate(message => window.__testPageErrors.push(message), error.message).catch(() => {}));
  try {
    await page.goto(baseUrl + "/edit-pdf-text.html?testDiagnostics=1", { waitUntil: "domcontentloaded" });
    try {
      await page.waitForFunction(() =>
        document.querySelectorAll('#fFamily optgroup[data-arabic-fonts="1"] option').length === 44,
        null, { timeout: 15000 }
      );
    } catch (error) {
      const startup = await page.evaluate(() => ({
        pickerPresent: Boolean(document.querySelector("#fFamily")),
        pickerOptions: document.querySelectorAll("#fFamily option").length,
        arabicOptions: document.querySelectorAll('#fFamily optgroup[data-arabic-fonts="1"] option').length,
        pageErrors: window.__testPageErrors || []
      }));
      throw new Error("Arabic font catalogue did not initialize: " +
        JSON.stringify({ startup, consoleErrors, failedRequests }) + " | " + error.message);
    }
    const arabicFontFamilies = await page.locator("#fFamily option").evaluateAll(options =>
      options.map(option => option.value)
    );
    const requiredArabicFonts = [
      "Amiri", "Aref Ruqaa", "Cairo", "El Messiri", "Harmattan",
      "IBM Plex Sans Arabic", "Lateef", "Mada", "Markazi Text", "Mirza",
      "Noto Kufi Arabic", "Noto Naskh Arabic", "Noto Sans Arabic",
      "Readex Pro", "Reem Kufi", "Scheherazade New", "Tajawal",
      "Vazirmatn", "Kufam", "Rubik",
      "Almarai", "Alexandria", "Alkalami", "Amiri Quran", "Badeen Display",
      "Baloo Bhaijaan 2", "Beiruti", "Blaka", "Changa", "Fustat", "Gulzar",
      "Jomhuria", "Katibeh", "Lalezar", "Lemonada", "Marhey",
      "Noto Nastaliq Urdu", "Rakkas", "Ruwudu", "Zain", "Qahiri", "Vibes",
      "Parastoo", "Playpen Sans Arabic"
    ];
    for (const family of requiredArabicFonts) {
      assert.ok(arabicFontFamilies.includes(family),
        "Arabic font selector must expose " + family);
    }
    await page.locator("#fFamily").evaluate(select => {
      select.value = "Amiri";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await page.waitForFunction(() =>
      [...document.fonts].some(face =>
        face.family.replace(/["']/g, "") === "Amiri" && face.status === "loaded"
      ),
      null, { timeout: 45000 }
    );
    try {
      await page.waitForFunction(() => window.__pdfSourceChangeReady === true, null, { timeout: 15000 });
    } catch {
      const startup = await page.evaluate(() => ({
        title: document.title,
        pickerPresent: Boolean(document.querySelector("#pdf-source")),
        status: document.querySelector("#editor-status")?.textContent || "",
        pageErrors: window.__testPageErrors || []
      }));
      throw new Error("Native editor module did not register its PDF picker: " +
        JSON.stringify({ startup, consoleErrors, failedRequests }));
    }
    await page.locator("#pdf-source").setInputFiles({
      name: "arabic-source.pdf",
      mimeType: "application/pdf",
      buffer: fs.readFileSync(fixturePath)
    });

    await page.waitForFunction(() => {
      const name = document.querySelector("#docName").textContent;
      const status = document.querySelector("#editor-status").textContent;
      return name === "arabic-source.pdf" || status.includes("تعذر");
    }, null, { timeout: 120000 });
    const openState = await page.evaluate(() => ({
      name: document.querySelector("#docName").textContent,
      status: document.querySelector("#editor-status").textContent,
      title: document.title,
      pageWidth: document.querySelector("#page").width,
      pageErrors: window.__testPageErrors || [],
    }));
    assert.equal(
      openState.name,
      "arabic-source.pdf",
      "EditCore did not finish opening the Arabic PDF: " + JSON.stringify(openState)
    );
    await page.waitForFunction(() =>
      document.querySelector("#page").width > 0 &&
      typeof window.__editCoreDiagnostics === "function",
      null, { timeout: 30000 }
    );
    const diagnostics = await page.evaluate(() => window.__editCoreDiagnostics());
    const editableBoxes = page.locator("#overlay .para-box:not(.block-box)");
    const editableParagraphs = await editableBoxes.count();
    assert.ok(
      editableParagraphs >= 6,
      "PDFium must expose all six Arabic/RTL source paragraphs as editable. Diagnostics: " +
        JSON.stringify(diagnostics)
    );

    // PDFium may split one source paragraph into multiple editable boxes
    // (for example, when Arabic combining marks become separate text runs).
    // Locate mixed-script paragraphs by extracted content, never by source index.
    const paragraphTexts = diagnostics.paragraphs.map(paragraph => paragraph.text || "");
    const arabicDominantIndex = paragraphTexts.findIndex(text =>
      text.includes("Order A-17") && /[\u0600-\u06FF]/u.test(text)
    );
    const latinDominantIndex = paragraphTexts.findIndex(text =>
      text.includes("Customer Invoice A-17") && /[\u0600-\u06FF]/u.test(text)
    );
    assert.ok(arabicDominantIndex >= 0,
      "PDFium diagnostics must expose the Arabic-dominant mixed-script paragraph: " +
      JSON.stringify(diagnostics.paragraphs));
    assert.ok(latinDominantIndex >= 0,
      "PDFium diagnostics must expose the Latin-dominant mixed-script paragraph: " +
      JSON.stringify(diagnostics.paragraphs));

    // Arabic-dominant text with a Latin run must resolve to RTL.
    await editableBoxes.nth(arabicDominantIndex).click({ force: true });
    const mixedScriptEditor = page.locator("#overlay .editor [contenteditable=true]");
    await mixedScriptEditor.waitFor({ state: "visible", timeout: 15000 });
    assert.equal(await mixedScriptEditor.evaluate(element => getComputedStyle(element).direction), "rtl",
      "An Arabic-dominant paragraph with a Latin run must infer RTL automatically: " +
      paragraphTexts[arabicDominantIndex]);
    await mixedScriptEditor.press("Escape");

    // Latin-dominant text with an Arabic suffix must resolve to LTR.
    await editableBoxes.nth(latinDominantIndex).click({ force: true });
    const latinDominantEditor = page.locator("#overlay .editor [contenteditable=true]");
    await latinDominantEditor.waitFor({ state: "visible", timeout: 15000 });
    assert.equal(await latinDominantEditor.evaluate(element => getComputedStyle(element).direction), "ltr",
      "A Latin-dominant paragraph with Arabic text must infer LTR automatically: " +
      paragraphTexts[latinDominantIndex]);
    await latinDominantEditor.press("Escape");

    await editableBoxes.first().click({ force: true });
    const editor = page.locator("#overlay .editor [contenteditable=true]");
    await editor.waitFor({ state: "visible", timeout: 15000 });
    await page.locator('#fDir button[data-d="2"]').click();
    assert.equal(await editor.getAttribute("dir"), "rtl",
      "Choosing RTL must update the active native paragraph editor direction.");
    await editor.fill("تم تعديل النص العربي بنجاح");

    // Exercise a real RTL caret deletion and reinsertion before saving.
    const caretReady = await editor.evaluate(ed => {
      const walker = document.createTreeWalker(ed, NodeFilter.SHOW_TEXT);
      let last = null;
      while (walker.nextNode()) {
        if (walker.currentNode.textContent) last = walker.currentNode;
      }
      if (!last) return false;
      const range = document.createRange();
      range.setStart(last, last.textContent.length);
      range.collapse(true);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      return true;
    });
    assert.ok(caretReady, "RTL editor must expose a text caret.");
    await editor.press("Backspace");
    const afterDelete = (await editor.textContent() || "")
      .replace(/[\u200B\u2060]/g, "");
    assert.ok(afterDelete.endsWith("بنجا"),
      "Backspace at the logical end must remove the final Arabic character: " + afterDelete);
    await editor.type("ح");
    const afterReinsert = (await editor.textContent() || "")
      .replace(/[\u200B\u2060]/g, "");
    assert.ok(afterReinsert.includes("تم تعديل النص العربي بنجاح"),
      "Typing at the RTL caret must restore the intended Arabic phrase: " + afterReinsert);

    // Regression: formatting controls may steal the browser selection. The
    // color and size changes must remain scoped to the selected five chars.
    const selectedFormatting = await editor.evaluate(ed => {
      const walker = document.createTreeWalker(ed, NodeFilter.SHOW_TEXT);
      let node = walker.nextNode();
      while (node && !node.textContent.length) node = walker.nextNode();
      if (!node || node.textContent.length < 6) return { error: "editable text node is too short" };
      const range = document.createRange();
      range.setStart(node, 0);
      range.setEnd(node, 5);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      document.dispatchEvent(new Event("selectionchange"));
      return { selectedText: range.toString() };
    });
    assert.equal(selectedFormatting.selectedText.length, 5,
      "The formatting regression must select exactly five characters.");
    await page.locator("#fFamily").selectOption("Amiri");
    await page.waitForFunction(() =>
      [...document.fonts].some(face =>
        face.family.replace(/["']/g, "") === "Amiri" && face.status === "loaded"
      ), null, { timeout: 30000 });
    await page.locator("#fColor").evaluate(input => {
      input.focus();
      input.value = "#12ab34";
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await page.locator("#fSize").evaluate(input => {
      input.value = "21";
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
    const formattedChars = await editor.evaluate(ed =>
      [...ed.querySelectorAll("span[data-src]")].flatMap(span =>
        [...span.textContent].map(ch => ({
          ch,
          family: span.dataset.family,
          color: Number(span.dataset.rgba) >>> 0,
          size: Number(span.dataset.size)
        }))
      )
    );
    assert.equal(formattedChars.length, "تم تعديل النص العربي بنجاح".length,
      "Formatting must preserve all edited characters.");
    assert.ok(formattedChars.slice(0, 5).every(ch =>
      ch.family === "Amiri" && ch.color === 0x12ab34ff && Math.round(ch.size) === 21
    ), "Only the selected five characters should receive the requested font, color, and size: " +
      JSON.stringify(formattedChars));
    assert.ok(formattedChars.slice(5).every(ch =>
      ch.color !== 0x12ab34ff && Math.round(ch.size) !== 21
    ), "Unselected characters must retain their original color and size: " +
      JSON.stringify(formattedChars));

    await editor.press("Tab");
    await page.waitForFunction(() => !document.querySelector("#save").disabled, null, { timeout: 15000 });

    const downloadPromise = page.waitForEvent("download", { timeout: 1500 })
      .then(download => download, () => null);
    await page.locator("#save").click();
    const download = await downloadPromise;
    if (!download) {
      const saveDiagnostics = await page.evaluate(() => window.__editCoreDiagnostics?.() || {});
      assert.equal(saveDiagnostics.unsafeTextFallback, true,
        "A missing download must be caused by the Arabic fallback safety guard.");
      assert.equal(saveDiagnostics.lastCommitSurgical, false,
        "The blocked edit must have missed native surgical commit.");
      assert.equal(saveDiagnostics.splicePlanCount, 0,
        "The guard must not fabricate a splice plan in JavaScript.");
      await page.waitForFunction(() => {
        const toast = document.querySelector("#toast");
        return toast && !toast.hidden && toast.textContent.includes("protect the original page rendering");
      }, null, { timeout: 1000 });
      assert.deepEqual(pageErrors, [], "Browser runtime must not report uncaught errors.");
      console.log("EDITCORE_ARABIC_ROUNDTRIP=SAFE_BLOCK", JSON.stringify({
        surgical: saveDiagnostics.lastCommitSurgical,
        splicePlans: saveDiagnostics.splicePlanCount,
      }));
      return;
    }
    const savedPath = await download.path();
    assert.ok(savedPath, "EditCore must produce a downloadable PDF");
    const savedBytes = fs.readFileSync(savedPath);
    assert.ok(savedBytes.subarray(0, 5).toString() === "%PDF-", "Export must be a PDF");
    assert.notDeepEqual(savedBytes, fs.readFileSync(fixturePath), "Exported PDF must contain the edit");

    const extracted = execFileSync("python", ["-c",
      "import pymupdf as fitz,sys,unicodedata; d=fitz.open(sys.argv[1]); print(unicodedata.normalize('NFKC',chr(10).join(p.get_text() for p in d)))",
      savedPath
    ], { encoding: "utf8" });
    assert.ok(extracted.includes("تم تعديل النص العربي بنجاح"),
      "Saved PDF text extraction/search must preserve the edited Arabic phrase: " + extracted);
    const styleProbe = JSON.parse(execFileSync("python", ["-c",
      "import pymupdf as fitz,json,sys; d=fitz.open(sys.argv[1]); print(json.dumps([{'text':s.get('text',''),'font':s.get('font',''),'size':s.get('size',0),'color':s.get('color',0)} for p in d for b in p.get_text('dict')['blocks'] if 'lines' in b for l in b['lines'] for s in l['spans']], ensure_ascii=False))",
      savedPath
    ], { encoding: "utf8" }));
    assert.ok(styleProbe.some(span =>
      span.text.includes("تم تع") && span.font.includes("Amiri") &&
      Math.abs(span.size - 21) < 0.75 && span.color === 0x12ab34
    ), "Saved searchable PDF must retain the selected word's font size and color: " +
      JSON.stringify(styleProbe));
    const visibleProbe = JSON.parse(execFileSync("python", ["-c",
      "import pymupdf as fitz,json,sys; d=fitz.open(sys.argv[1]); p=d[0]; spans=[s for b in p.get_text('dict')['blocks'] if 'lines' in b for l in b['lines'] for s in l['spans'] if 'تم تع' in s.get('text','')]; r=fitz.Rect(spans[0]['bbox']) if spans else fitz.Rect(); pix=p.get_pixmap(matrix=fitz.Matrix(3,3),clip=r,alpha=False) if spans else None; n=pix.n if pix else 3; ink=sum(1 for i in range(0,len(pix.samples),n) if min(pix.samples[i:i+3])<245) if pix else 0; print(json.dumps({'visible_ink_pixels':ink,'span_found':bool(spans)}))",
      savedPath
    ], { encoding: "utf8" }));
    assert.ok(visibleProbe.span_found && visibleProbe.visible_ink_pixels > 2,
      "The edited Arabic must render visibly in the saved PDF, not only exist as hidden searchable text: " +
      JSON.stringify(visibleProbe));
    const untouchedRegionProbe = JSON.parse(execFileSync("python", ["-c",
      "import pymupdf as fitz,numpy as np,json,sys; a=fitz.open(sys.argv[1])[0]; b=fitz.open(sys.argv[2])[0]; assert abs(a.rect.width-b.rect.width)<0.1 and abs(a.rect.height-b.rect.height)<0.1, 'page geometry changed'; spans=[s for block in b.get_text('dict')['blocks'] if 'lines' in block for line in block['lines'] for s in line['spans'] if 'تم تع' in s.get('text','')]; assert spans, 'cannot locate edited paragraph in saved PDF'; r=fitz.Rect(spans[0]['bbox']); r.x0-=24; r.y0-=24; r.x1+=24; r.y1+=24; m=fitz.Matrix(2,2); x=a.get_pixmap(matrix=m,alpha=False); y=b.get_pixmap(matrix=m,alpha=False); assert (x.width,x.height,x.n)==(y.width,y.height,y.n), 'render dimensions changed'; xa=np.frombuffer(x.samples,dtype=np.uint8).reshape(x.height,x.width,x.n)[:,:,:3].astype(np.int16); ya=np.frombuffer(y.samples,dtype=np.uint8).reshape(y.height,y.width,y.n)[:,:,:3].astype(np.int16); mask=np.ones((x.height,x.width),dtype=bool); x0=max(0,int(r.x0*2)); x1=min(x.width,int(r.x1*2)); y0=max(0,int(r.y0*2)); y1=min(x.height,int(r.y1*2)); mask[y0:y1,x0:x1]=False; d=np.max(np.abs(xa-ya),axis=2)[mask]; print(json.dumps({'outside_mean_abs_diff':float(d.mean()),'outside_changed_pixel_ratio':float((d>8).mean()),'masked_edit_region_px':[x0,y0,x1,y1]}))",
      fixturePath, savedPath
    ], { encoding: "utf8" }));
    assert.ok(untouchedRegionProbe.outside_mean_abs_diff < 2.5 &&
      untouchedRegionProbe.outside_changed_pixel_ratio < 0.01,
      "Unedited page content must remain visually stable outside the edited paragraph: " +
      JSON.stringify(untouchedRegionProbe));
    const compactUnicode = value => value.normalize("NFKC")
      .replace(/\s+/gu, "")
      .replace(/\p{M}/gu, "");
    for (const phrase of preservedArabicCases) {
      assert.ok(compactUnicode(extracted).includes(compactUnicode(phrase)),
        "Saving an Arabic paragraph must preserve neighboring RTL/mixed-script content " +
          JSON.stringify(phrase) + ": " + extracted);
    }
    for (const digit of "١٢٣٤٥") {
      assert.ok(extracted.includes(digit),
        "Saving an Arabic paragraph must preserve Arabic-Indic digit " + digit);
    }
    assert.ok((extracted.match(/\p{M}/gu) || []).length >= 4,
      "Saving an Arabic paragraph must preserve its combining diacritics: " + extracted);

    await page.locator("#file").setInputFiles({
      name: "arabic-edited.pdf",
      mimeType: "application/pdf",
      buffer: savedBytes
    });
    await page.waitForFunction(() =>
      document.querySelector("#docName").textContent === "arabic-edited.pdf" &&
      document.querySelectorAll("#overlay .para-box:not(.block-box)").length >= 6,
      null, { timeout: 60000 });

    const reopenedBoxes = page.locator("#overlay .para-box:not(.block-box)");
    const reopenedParagraphs = await reopenedBoxes.count();
    const reopenedTexts = [];
    for (let i = 0; i < reopenedParagraphs; i++) {
      await reopenedBoxes.nth(i).click({ force: true });
      const reopenedEditor = page.locator("#overlay .editor [contenteditable=true]");
      await reopenedEditor.waitFor({ state: "visible", timeout: 15000 });
      const reopenedText = (await reopenedEditor.textContent()) || "";
      assert.ok(reopenedText.trim().length > 0,
        "Every Arabic/RTL paragraph must remain editable after reopening (paragraph " + i + ")");
      const reopenedDirection = await reopenedEditor.evaluate(element =>
        getComputedStyle(element).direction
      );
      // The final fixture paragraph is intentionally dir=auto and begins
      // with an English phrase, so its correct base direction is LTR even
      // though Arabic text follows. Arabic-first/explicit-RTL paragraphs
      // must remain RTL after reopening.
      if (reopenedText.includes("Customer Invoice A-17")) {
        assert.equal(reopenedDirection, "ltr",
          "English-first mixed text must retain its LTR base direction (paragraph " + i + "): " +
            JSON.stringify({ text: reopenedText, dir: await reopenedEditor.getAttribute("dir"),
              computedDirection: reopenedDirection }));
      } else if (/[\u0621-\u064A\u066E-\u06D3\u06FA-\u06FC]/u.test(reopenedText)) {
        assert.equal(reopenedDirection, "rtl",
          "Reopened Arabic text must resolve to RTL direction (paragraph " + i + "): " +
            JSON.stringify({ text: reopenedText, dir: await reopenedEditor.getAttribute("dir"),
              computedDirection: reopenedDirection }));
      }
      if (i === 0) {
        assert.ok(reopenedText.normalize("NFKC").includes("تم تعديل النص العربي بنجاح"),
          "Reopened PDFium model must contain the edited Arabic text: " + reopenedText);
      }
      reopenedTexts.push(reopenedText);
      await reopenedEditor.press("Escape");
    }

    assert.deepEqual(pageErrors, [], "Browser runtime must not report uncaught errors");

    const artifactDir = path.join(root, "tests", "e2e", "artifacts");
    fs.mkdirSync(artifactDir, { recursive: true });
    const artifactPdf = path.join(artifactDir, "editcore-arabic-roundtrip.pdf");
    const artifactJson = path.join(artifactDir, "editcore-arabic-roundtrip.json");
    fs.copyFileSync(savedPath, artifactPdf);
    fs.writeFileSync(artifactJson, JSON.stringify({
      result: "pass",
      saved_pdf: path.basename(artifactPdf),
      saved_bytes: savedBytes.length,
      visible_probe: visibleProbe,
      untouched_region_probe: untouchedRegionProbe,
      edited_text: "تم تعديل النص العربي بنجاح",
      extracted_text_verified: true,
      font_style_verified: true,
      preserved_cases: preservedArabicCases.length,
      reopened_paragraphs: reopenedParagraphs,
      arabic_indic_digits_verified: true,
      diacritics_verified: true
    }, null, 2), "utf8");
    console.log("EDITCORE_ARABIC_RTL_ROUND_TRIP=PASS", JSON.stringify({
      editableParagraphs,
      reopenedParagraphs,
      savedBytes: savedBytes.length,
      extractedArabic: extracted.includes("تم تعديل النص العربي بنجاح"),
      preservedCases: preservedArabicCases.length,
      reopenedArabic: reopenedTexts[0]
    }));
  } finally {
    await page.close();
  }
});
