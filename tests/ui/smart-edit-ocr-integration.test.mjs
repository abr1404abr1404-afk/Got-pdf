import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const html = readFileSync(new URL("../../index.html", import.meta.url), "utf8");

test("smart edit invokes OCR only when the inspection identifies image-only scan pages", () => {
  assert.match(html, /if\s*\(imageOnlyPages\s*>\s*0\)\s*\{/);
  assert.match(html, /fetch\(base\s*\+\s*["']\/api\/ocr\/pdf["']/);
  assert.match(html, /ocrForm\.append\(["']include_document_snapshot["'],\s*["']true["']\)/);
});

test("OCR lines are added to the review report as read-only and never as editable candidates", () => {
  assert.match(html, /doc\.engineOcrSnapshot\s*=\s*ocrSnapshot/);
  assert.match(html, /doc\.engineParagraphPlans\.push\(\.\.\.ocrPlans\)/);
  assert.match(html, /route:\s*["']manual_review["']/);
  assert.match(html, /editable:\s*false/);
  assert.match(html, /candidateForPreview:\s*false/);
});

test("OCR failure remains optional and does not abort the existing smart inspection", () => {
  assert.match(html, /Optional scanned-page OCR analysis unavailable/);
  assert.match(html, /اكتمل تحليل بنية PDF، لكن تعذّر OCR/);
});

test("maps OCR snapshot pages to inspection pages by page number, not unrelated IDs", () => {
  assert.match(html, /const scanPageNumbers\s*=\s*new Set/);
  assert.match(html, /const ocrPageNumbers\s*=\s*new Map/);
  assert.match(html, /scanPageNumbers\.has\(ocrPageNumbers\.get\(object\.page_id\)\)/);
  assert.doesNotMatch(html, /scanPageIds/);
});
