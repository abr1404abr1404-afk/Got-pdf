import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { chromium } from "playwright";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { execFileSync } from "node:child_process";

const root = process.cwd();
const fixtures = ["real-editcore-arabic-source.pdf", "real-editcore-arabic-moe.pdf"]
  .map(name => path.join(root, "tests/e2e/fixtures", name));
let server, browser, baseUrl;

before(async () => {
  for (const fixture of fixtures) assert.ok(fs.existsSync(fixture), "Run prepare_real_editcore_fixture.py before this test: " + fixture);
  server = http.createServer((request, response) => {
    const pathname = new URL(request.url, "http://127.0.0.1").pathname;
    const target = path.resolve(root, "." + decodeURIComponent(pathname));
    if (!target.startsWith(root + path.sep)) return response.writeHead(403).end();
    try {
      const body = fs.readFileSync(target);
      const ext = path.extname(target);
      response.writeHead(200, { "content-type": ext === ".html" ? "text/html; charset=utf-8" : ext === ".js" ? "text/javascript; charset=utf-8" : "application/octet-stream" });
      response.end(body);
    } catch { response.writeHead(404).end("Not found"); }
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  baseUrl = "http://127.0.0.1:" + server.address().port;
  browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROMIUM_PATH || undefined,
  });
});

after(async () => { await browser?.close(); await new Promise(resolve => server?.close(resolve)); });

for (const fixturePath of fixtures) {
  const fixtureName = path.basename(fixturePath);
  const scenario = fixtureName === "real-editcore-arabic-source.pdf"
    ? " with explicit Amiri fallback"
    : "";
  test("EditCore safely blocks unsupported RTL or fully gates an exported Arabic PDF in " + fixtureName + scenario, { timeout: 240000 }, async () => {
    const sourceText = execFileSync("python", ["-c", 'import pymupdf,sys; d=pymupdf.open(sys.argv[1]); print(d[0].get_text("text"))', fixturePath], { encoding: "utf8" });
    const page = await browser.newPage({ acceptDownloads: true });
    const pageErrors = [];
    page.on("pageerror", error => pageErrors.push(error.message));
    try {
      await page.goto(baseUrl + "/edit-pdf-text.html?testDiagnostics=1", { waitUntil: "domcontentloaded" });
      await page.waitForFunction(() => window.__pdfSourceChangeReady === true, null, { timeout: 30000 });
      await page.locator("#pdf-source").setInputFiles({ name: fixtureName, mimeType: "application/pdf", buffer: fs.readFileSync(fixturePath) });
      await page.waitForFunction(name => document.querySelector("#docName")?.textContent === name || (document.querySelector("#editor-status")?.textContent || "").includes("تعذر"), fixtureName, { timeout: 120000 });
      assert.equal(await page.locator("#docName").textContent(), fixtureName, "EditCore must open this authentic Arabic PDF");
      await page.waitForFunction(() => document.querySelector("#page")?.width > 0 && typeof window.__editCoreDiagnostics === "function", null, { timeout: 30000 });
      const diagnostics = await page.evaluate(() => window.__editCoreDiagnostics());
      // The overlay renders only editable, visible paragraphs. Keep the same
      // filtered order when mapping a PDFium paragraph to its DOM hit target;
      // indexing the unfiltered diagnostics list can click an unrelated box.
      const paragraphs = (diagnostics.paragraphs || []).filter(p => p.editable && !p.invisible);
      const targetIndex = paragraphs.findIndex(p => /[\\u0600-\\u06FF]/u.test(p.text || "") && (p.text || "").trim().length >= 8);
      assert.ok(targetIndex >= 0, "PDFium must expose native Arabic editable text: " + JSON.stringify(diagnostics));
      const originalText = paragraphs[targetIndex].text;
      const boxes = page.locator("#overlay .para-box:not(.block-box)");
      assert.ok(await boxes.count() > targetIndex, "Editable overlay must correspond to the selected PDFium paragraph");
      const clickedBox = boxes.nth(targetIndex);
      const clickProbe = [];
      await page.evaluate(() => {
        window.__editCoreClickProbe = [];
        document.querySelector("#overlay")?.addEventListener("mousedown", event => {
          window.__editCoreClickProbe.push({
            target: event.target?.className?.baseVal || event.target?.className || event.target?.tagName,
            x: event.clientX,
            y: event.clientY,
          });
        }, true);
      });
      const boxRect = await clickedBox.boundingBox();
      await clickedBox.click({ force: true });
      await page.waitForTimeout(250);
      const clickState = await page.evaluate(() => ({
        title: document.title,
        status: document.querySelector("#editor-status")?.textContent || "",
        overlayChildren: [...(document.querySelector("#overlay")?.children || [])].map(el => ({
          className: el.className,
          html: el.outerHTML.slice(0, 700),
        })),
        mousedown: window.__editCoreClickProbe || [],
        pageErrors: window.__editCoreClickProbeErrors || [],
      }));
      console.log("EDITCORE_REAL_ARABIC_CLICK_DIAGNOSTICS", JSON.stringify({
        fixture: fixtureName,
        targetIndex,
        boxRect,
        boxCount: await boxes.count(),
        clickState,
      }));
      const editor = page.locator("#overlay .editor [contenteditable=true]");
      await editor.waitFor({ state: "visible", timeout: 5000 }).catch(async () => {
        assert.fail("Clicking the selected native Arabic paragraph did not open an editor: " + JSON.stringify({
          fixture: fixtureName, targetIndex, boxRect, clickState,
        }));
      });
      const fontDiagnostics = await page.evaluate(() => window.__editCoreFontDiagnostics?.() || null);
      let fontFallbackChoice = null;
      assert.match(await editor.textContent(), /[\u0600-\u06FF]/u, "Selected native editor must contain Arabic text");
      if (fixtureName === "real-editcore-arabic-source.pdf") {
        assert.ok(fontDiagnostics?.length, "Capture embedded font coverage before editing");
        assert.ok(fontDiagnostics.every(run => run.synth?.coversTarget === false && run.embedded?.coversTarget === false),
          "The Bahij subset must be proven unable to encode the replacement text; never imply original-font preservation: " + JSON.stringify(fontDiagnostics));
      } else {
        assert.ok(fontDiagnostics?.some(run => run.synth?.coversTarget === true),
          "The ministry PDF must demonstrate a usable synthesized-font path without manual substitution: " + JSON.stringify(fontDiagnostics));
      }
      const editedText = "تم اختبار تحرير ملف عربي أصيل";
      await editor.fill(editedText);
      const editorTextAfterFill = await editor.textContent();
      if (fixtureName === "real-editcore-arabic-source.pdf") {
        await page.locator('#fFamily option[value="Amiri"]').waitFor({ state: "attached", timeout: 30000 });
        await page.locator("#fFamily").selectOption("Amiri");
        await page.waitForFunction(() => {
          const spans = [...document.querySelectorAll("#overlay .editor span[data-src]")];
          return spans.length > 0 && spans.every(span => span.dataset.family === "Amiri");
        }, null, { timeout: 30000 });
        fontFallbackChoice = "Amiri";
      }
      await editor.press("Tab");
      await page.waitForFunction(() => !document.querySelector("#save")?.disabled, null, { timeout: 20000 });
      const downloadPromise = page.waitForEvent("download", { timeout: 5000 })
        .then(download => download, () => null);
      const blockReasonPromise = page.waitForFunction(
        () => /protect the original page rendering/i.test(document.querySelector("#toast")?.textContent || ""),
        null,
        { timeout: 5000 },
      ).then(() => true, () => false);
      await page.locator("#save").click();
      const [download, blockReasonShown] = await Promise.all([downloadPromise, blockReasonPromise]);
      const afterSaveDiagnostics = await page.evaluate(() => window.__editCoreDiagnostics?.() || null);
      console.log("EDITCORE_SAVE_PATH", JSON.stringify({
        lastCommitSurgical: afterSaveDiagnostics?.lastCommitSurgical,
        unsafeTextFallback: afterSaveDiagnostics?.unsafeTextFallback,
        splicePlanCount: afterSaveDiagnostics?.splicePlanCount,
      }));
      if (!download) {
        assert.equal(afterSaveDiagnostics?.lastCommitSurgical, false, "The blocked replacement must miss native surgical commit");
        assert.equal(afterSaveDiagnostics?.unsafeTextFallback, true, "The Arabic replacement must set the fail-closed export guard");
        assert.equal(afterSaveDiagnostics?.splicePlanCount, 0, "No native splice plan should be fabricated in JavaScript");
        assert.equal(blockReasonShown, true, "The UI must explain that export is blocked to protect the original page rendering");
        assert.deepEqual(pageErrors, [], "Browser runtime must not report uncaught errors");
        console.log("EDITCORE_REAL_ARABIC_PDF=SAFE_BLOCK", JSON.stringify(afterSaveDiagnostics));
        return;
      }

      assert.equal(afterSaveDiagnostics?.unsafeTextFallback, false, "Export requires a supported native splice path");
      assert.ok(afterSaveDiagnostics?.splicePlanCount > 0, "Export requires an engine-generated splice plan");
      const savedPath = await download.path();
      assert.ok(savedPath, "EditCore must export the edited PDF");
      const saved = fs.readFileSync(savedPath);
      assert.equal(saved.subarray(0, 5).toString(), "%PDF-");
      const integrityProbe = JSON.parse(execFileSync("python", [
        "tests/e2e/verify_pdf_roundtrip_integrity.py", fixturePath, savedPath, editedText,
      ], { encoding: "utf8" }));
      assert.equal(integrityProbe.result, "pass", "Saved PDF must pass structural, search, geometry, and visual gates");
      const extracted = execFileSync("python", ["-c", 'import pymupdf,sys; d=pymupdf.open(sys.argv[1]); print(chr(10).join(p.get_text() for p in d))', savedPath], { encoding: "utf8" });
      const normalizeArabic = value => value.normalize("NFKC").replace(/[\u0640\u200B\u2060\s]/gu, "").replace(/\p{M}/gu, "");
      const debug = {
        fixture: fixtureName,
        targetIndex,
        selectedParagraph: paragraphs[targetIndex],
        editorTextAfterFill,
        editedText,
        fontDiagnostics,
        fontFallbackChoice,
        extractedChars: extracted.length,
        extracted,
        sourceChars: sourceText.length,
        afterSaveDiagnostics,
      };
      const artifactDir = path.join(root, "artifacts");
      fs.mkdirSync(artifactDir, { recursive: true });
      fs.copyFileSync(savedPath, path.join(artifactDir, fixtureName.replace(/\.pdf$/u, "-editcore-saved.pdf")));
      fs.writeFileSync(path.join(artifactDir, fixtureName.replace(/\.pdf$/u, "-editcore-debug.json")), JSON.stringify(debug, null, 2), "utf8");
      console.log("EDITCORE_REAL_ARABIC_DIAGNOSTICS", JSON.stringify(debug));
      // PDF text extractors may emit Arabic runs in visual (right-to-left)
      // order, and some embedded legacy fonts split a leading hamza into its
      // own searchable glyph. Verify the actual PDF text index word-by-word
      // and in right-to-left geometry instead of requiring a Latin-order
      // substring from get_text().
      const searchableOutput = execFileSync("python", ["-c", [
        "import fitz,json,sys,re",
        "doc=fitz.open(sys.argv[1]); p=doc[0]",
        "source_doc=fitz.open(sys.argv[2]); source_fonts=[{'basefont':f[3],'encoding':f[5]} for f in source_doc[0].get_fonts(full=True)]",
        "terms=['تم','اختبار','تحرير','ملف','عربي','صيل']",
        "out=[]",
        "for term in terms:",
        " hits=[r for r in p.search_for(term) if r.y0 < 145 and r.y1 < 140]",
        " if not hits: out.append({'term':term,'found':False})",
        " else: out.append({'term':term,'found':True,'x0':min(r.x0 for r in hits),'x1':max(r.x1 for r in hits),'y0':min(r.y0 for r in hits),'y1':max(r.y1 for r in hits)})",
        "line=next((x for x in p.get_text().splitlines() if 'ﺗﻢ' in x), '')",
        "exact=[]",
        "for term in line.split():",
        " hits=[r for r in p.search_for(term) if r.y0 < 145 and r.y1 < 140]",
        " exact.append({'term':term,'found':bool(hits),'hits':len(hits)})",
        "spans=[]",
        "for block in p.get_text('dict')['blocks']:",
        " for line_data in block.get('lines',[]):",
        "  for span in line_data.get('spans',[]):",
        "   if span['bbox'][1] < 150: spans.append({'font':span['font'],'text':span['text'],'bbox':span['bbox']})",
        "font_info=[]",
        "for font in p.get_fonts(full=True):",
        " xref=font[0]; obj=doc.xref_object(xref); match=re.search(r'/ToUnicode\\s+(\\d+)\\s+0\\s+R',obj)",
        " cmap=doc.xref_stream(int(match.group(1))) if match else b''",
        " blocks=re.findall(rb'(?:beginbfchar|beginbfrange).*?(?:endbfchar|endbfrange)',cmap,re.S)",
        " mapping_preview=b'\\n'.join(blocks).decode('latin1','replace')[:5000]",
        " font_info.append({'xref':xref,'basefont':font[3],'encoding':font[5],'to_unicode_xref':int(match.group(1)) if match else None,'cmap_bytes':len(cmap),'bfchar_count':cmap.count(b'beginbfchar'),'bfrange_count':cmap.count(b'beginbfrange'),'mapping_preview':mapping_preview})",
        "print(json.dumps({'searchable':out,'exact_glyph_probe':exact,'spans':spans,'source_fonts':source_fonts,'font_mappings':font_info},ensure_ascii=False))"
      ].join("\n"), savedPath, fixturePath], { encoding: "utf8" });
      // PyMuPDF may emit non-JSON warning lines on stdout; parse its JSON result line.
      const searchableJson = searchableOutput.trim().split(/\r?\n/u).filter(line => line.startsWith("{")).at(-1);
      assert.ok(searchableJson, "PDF text search helper must return JSON: " + searchableOutput);
      const searchDiagnostics = JSON.parse(searchableJson);
      console.log("EDITCORE_REAL_ARABIC_SEARCH_DIAGNOSTICS", JSON.stringify(searchDiagnostics));
      const searchable = searchDiagnostics.searchable;
      assert.ok(searchable.every(item => item.found), "Every edited Arabic word/glyph must remain searchable in the saved PDF: " + JSON.stringify({ debug, ...searchDiagnostics }));
      const rtlCenters = searchable.map(item => (item.x0 + item.x1) / 2);
      assert.ok(rtlCenters.every((center, index) => index === 0 || rtlCenters[index - 1] > center), "Edited Arabic words must retain right-to-left visual order in the saved PDF: " + JSON.stringify(searchable));
      assert.ok(extracted.length > 40, "Saved PDF must retain substantial surrounding text");
      const sourceTokens = [...sourceText.matchAll(/[\u0600-\u06FF]{5,}/gu)].map(match => match[0]);
      const neighbor = sourceTokens.find(token => !normalizeArabic(originalText).includes(normalizeArabic(token)));
      if (neighbor) assert.ok(normalizeArabic(extracted).includes(normalizeArabic(neighbor)), "Unedited neighboring Arabic text must survive: " + neighbor);
      assert.deepEqual(pageErrors, [], "Browser runtime must not report uncaught errors");
      await page.locator("#pdf-source").setInputFiles({
        name: "real-arabic-edited.pdf", mimeType: "application/pdf", buffer: saved,
      });
      await page.waitForFunction(() =>
        document.querySelector("#docName")?.textContent === "real-arabic-edited.pdf" &&
        typeof window.__editCoreDiagnostics === "function", null, { timeout: 60000 }
      );
      const reopenedDiagnostics = await page.evaluate(() => window.__editCoreDiagnostics());
      assert.ok(normalizeArabic(reopenedDiagnostics.pageText).includes(normalizeArabic(editedText)),
        "The edited phrase must remain in PDFium copy-text after reopening");
      console.log("EDITCORE_REAL_ARABIC_PDF=PASS", JSON.stringify({
        fixture: fixtureName, targetIndex, savedBytes: saved.length,
        extractedChars: extracted.length, neighborVerified: Boolean(neighbor),
        textSearchEngine: integrityProbe.text_search_engine,
        outsideChangedPixelRatio: integrityProbe.outside_changed_pixel_ratio,
        reopened: true,
      }));
    } finally { await page.close(); }
  });
}
