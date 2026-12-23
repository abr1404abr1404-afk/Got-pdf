import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const html = readFileSync(new URL("../../index.html", import.meta.url), "utf8");
const smartEditStart = html.indexOf("engineInspectButton.onclick=async()=>{");
const smartEditEnd = html.indexOf("\n\nrender();", smartEditStart);
assert.ok(smartEditStart >= 0 && smartEditEnd > smartEditStart, "smart edit handler should be present");
const smartEdit = html.slice(smartEditStart, smartEditEnd);

test("smart edit uses local OCR only for image-only scan pages", () => {
  assert.match(smartEdit, /if\s*\(imageOnlyPages\s*>\s*0\)\s*\{/);
  assert.match(smartEdit, /window\.GotPdfLocalOCR\.recognizePdfPage\(doc\.pdf,pageNumber,["']ara\+eng["']\)/);
  assert.doesNotMatch(smartEdit, /fetch\s*\(/, "smart edit must not call remote APIs");
  assert.doesNotMatch(smartEdit, /\/api\/ocr\/pdf|\/api\/pdf\/document\/reconcile|\/api\/pdf\/operations\/plan/);
});

test("local OCR results are appended to the review report as read-only", () => {
  assert.match(smartEdit, /doc\.engineOcrSnapshot\s*=\s*ocrSnapshot/);
  assert.match(smartEdit, /doc\.engineParagraphPlans\.push\(\.\.\.ocrPlans\)/);
  assert.match(smartEdit, /route:\s*["']manual_review["']/);
  assert.match(smartEdit, /editable:\s*false/);
  assert.match(smartEdit, /candidateForPreview:\s*false/);
});

test("OCR failure remains optional and does not abort local structure inspection", () => {
  assert.match(smartEdit, /Local scanned-page OCR unavailable/);
  assert.match(smartEdit, /اكتمل الفحص المحلي، لكن تعذّر OCR/);
});

test("OCR snapshot maps pages by page number and preserves stable page IDs", () => {
  assert.match(smartEdit, /const ocrPageNumbers=new Map/);
  assert.match(smartEdit, /page_id:scanPage\.page_id/);
  assert.match(smartEdit, /ocrPageNumbers\.get\(object\.page_id\)/);
});

test("the standalone OCR path never posts document pages to a remote OCR endpoint", () => {
  assert.match(html, /Strict local-only OCR: page images are never posted to a remote OCR endpoint/);
  assert.doesNotMatch(html, /fetch\(apiBase\s*\+\s*["']\/api\/ocr\/image/);
  assert.match(html, /window\.GotPdfLocalOCR=Object\.freeze/);
});
