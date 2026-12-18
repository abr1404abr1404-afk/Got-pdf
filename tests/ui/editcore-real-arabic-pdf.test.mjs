import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { chromium } from "playwright";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { execFileSync } from "node:child_process";

const root = process.cwd();
const fixturePath = path.join(root, "tests/e2e/fixtures/real-editcore-arabic-source.pdf");
let server, browser, baseUrl;

before(async () => {
  assert.ok(fs.existsSync(fixturePath), "Run prepare_real_editcore_fixture.py before this test");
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
  browser = await chromium.launch({ headless: true });
});

after(async () => {
  await browser?.close();
  await new Promise(resolve => server?.close(resolve));
});

test("EditCore edits and saves a paragraph from an authentic Arabic PDF", { timeout: 240000 }, async () => {
  const page = await browser.newPage({ acceptDownloads: true });
  const pageErrors = [];
  page.on("pageerror", error => pageErrors.push(error.message));
  try {
    await page.goto(baseUrl + "/edit-pdf-text.html?testDiagnostics=1", { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => window.__pdfSourceChangeReady === true, null, { timeout: 30000 });
    await page.locator("#pdf-source").setInputFiles({ name: "real-arabic-source.pdf", mimeType: "application/pdf", buffer: fs.readFileSync(fixturePath) });
    await page.waitForFunction(() => document.querySelector("#docName")?.textContent === "real-arabic-source.pdf" || (document.querySelector("#editor-status")?.textContent || "").includes("تعذر"), null, { timeout: 120000 });
    assert.equal(await page.locator("#docName").textContent(), "real-arabic-source.pdf", "EditCore must open the authentic PDF");
    await page.waitForFunction(() => document.querySelector("#page")?.width > 0 && typeof window.__editCoreDiagnostics === "function", null, { timeout: 30000 });
    const diagnostics = await page.evaluate(() => window.__editCoreDiagnostics());
    const paragraphs = diagnostics.paragraphs || [];
    const targetIndex = paragraphs.findIndex(p => /[\u0600-\u06FF]/u.test(p.text || "") && (p.text || "").trim().length >= 8);
    assert.ok(targetIndex >= 0, "PDFium must expose at least one Arabic paragraph as native editable text: " + JSON.stringify(diagnostics));
    const originalText = paragraphs[targetIndex].text;
    const boxes = page.locator("#overlay .para-box:not(.block-box)");
    assert.ok(await boxes.count() > targetIndex, "Editable paragraph overlay must correspond to the PDFium diagnostic paragraph");
    await boxes.nth(targetIndex).click({ force: true });
    const editor = page.locator("#overlay .editor [contenteditable=true]");
    await editor.waitFor({ state: "visible", timeout: 20000 });
    assert.match(await editor.textContent(), /[\u0600-\u06FF]/u, "Selected native editor must contain Arabic text");
    await editor.fill("تم اختبار تحرير فقرة من ملف عربي حقيقي");
    const editorAfterFill = await editor.textContent();
    await editor.press("Tab");
    await page.waitForFunction(() => !document.querySelector("#save")?.disabled, null, { timeout: 20000 });
    const downloadPromise = page.waitForEvent("download");
    await page.locator("#save").click();
    const download = await downloadPromise;
    const savedPath = await download.path();
    assert.ok(savedPath, "EditCore must export the edited real PDF");
    const saved = fs.readFileSync(savedPath);
    assert.equal(saved.subarray(0, 5).toString(), "%PDF-");
    const extracted = execFileSync("python", ["-c", "import pymupdf,sys; d=pymupdf.open(sys.argv[1]); print(chr(10).join(p.get_text() for p in d))", savedPath], { encoding: "utf8" });
    const artifactDir = path.join(root, "tests/e2e/artifacts");
    fs.mkdirSync(artifactDir, { recursive: true });
    fs.copyFileSync(savedPath, path.join(artifactDir, "editcore-real-arabic-roundtrip.pdf"));
    fs.writeFileSync(path.join(artifactDir, "editcore-real-arabic-debug.json"), JSON.stringify({ targetIndex, originalText, editorAfterFill, extracted }, null, 2), "utf8");
    const normalizeArabic = value => value.normalize("NFKC").replace(/[\u0640\u200B\u2060\s]/gu, "").replace(/\p{M}/gu, "");
    const normalizedExtracted = normalizeArabic(extracted);
    const normalizedEdit = normalizeArabic("تم اختبار تحرير فقرة من ملف عربي حقيقي");
    assert.ok(normalizedExtracted.includes(normalizedEdit), "Edited Arabic must remain searchable after Unicode compatibility normalization. Diagnostics: " + JSON.stringify({ targetIndex, originalText, editorAfterFill, extracted: extracted.slice(0, 8000) }));
    assert.ok(extracted.length > 40, "Saved authentic PDF must retain substantial surrounding text");
    for (const anchor of ["مقطع الطريق العريض", "تحديد عرض الرصف"]) {
      assert.ok(normalizedExtracted.includes(normalizeArabic(anchor)), "Unedited neighboring Arabic content must survive: " + anchor);
    }
    assert.deepEqual(pageErrors, [], "Browser runtime must not report uncaught errors");
    fs.writeFileSync(path.join(artifactDir, "editcore-real-arabic-roundtrip.json"), JSON.stringify({
      result: "pass", source_page_text: originalText.slice(0, 500), edited_text: "تم اختبار تحرير فقرة من ملف عربي حقيقي",
      saved_bytes: saved.length, searchable_edit_verified: true, preserved_neighboring_text_verified: true, remaining_extracted_chars: extracted.length
    }, null, 2), "utf8");
    console.log("EDITCORE_REAL_ARABIC_PDF=PASS", JSON.stringify({ targetIndex, savedBytes: saved.length, extractedChars: extracted.length }));
  } finally {
    await page.close();
  }
});
