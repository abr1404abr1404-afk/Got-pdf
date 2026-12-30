#!/usr/bin/env node
/**
 * Verify the generated browser OCR manifest and every emitted asset.
 * Run after build_browser_ocr_assets.mjs; this never downloads or changes files.
 */
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

const root = process.cwd();
const manifestPath = path.join(root, "static", "runtime-manifest.json");
const indexHtml = fs.readFileSync(path.join(root, "index.html"), "utf8");
const runtimeJs = fs.readFileSync(path.join(root, "browser-ocr-runtime.js"), "utf8");
const serviceWorker = fs.readFileSync(path.join(root, "sw.js"), "utf8");

if (!indexHtml.includes('src="./browser-ocr-runtime.js"') ||
    !indexHtml.includes('new URL("static/vendor/ocr/tesseract.min.js",document.baseURI).href')) {
  fail("index.html must load the same-origin OCR runtime and Tesseract bundle");
}
if (indexHtml.includes("cdn.jsdelivr.net/npm/tesseract.js@") ||
    indexHtml.includes("tessdata.projectnaptha.com") ||
    indexHtml.includes("Tesseract.createWorker(langs,1,{logger")) {
  fail("Tesseract must not fall back to an external CDN or implicit remote defaults");
}
const workerCalls = (indexHtml.match(/Tesseract\\.createWorker\\(langs,1/g) || []).length;
const localWorkerOptions = (indexHtml.match(/GotPdfOcrRuntime\\.workerOptions\\(\\)/g) || []).length;
if (workerCalls !== 3 || localWorkerOptions !== 3) {
  fail("every Tesseract worker creation must use the verified same-origin runtime options");
}
if (!runtimeJs.includes("crypto.subtle.digest") ||
    !runtimeJs.includes("alfalqi-ocr-assets-") ||
    !runtimeJs.includes("-staging") ||
    !runtimeJs.includes("X-Got-Pdf-OCR-SHA256") ||
    !runtimeJs.includes("credentials:\"same-origin\"")) {
  fail("browser OCR installer must verify SHA-256 and stage assets in a versioned local cache");
}
if (!serviceWorker.includes("alfalqi-ocr-assets-") ||
    !serviceWorker.includes("url.pathname.includes(\"/static/vendor/ocr/\")")) {
  fail("service worker must serve verified OCR assets from the local cache");
}
const expected = [
  "vendor/ocr/tesseract.min.js",
  "vendor/ocr/worker.min.js",
  "vendor/ocr/core/tesseract-core-lstm.wasm.js",
  "vendor/ocr/core/tesseract-core-lstm.wasm",
  "vendor/ocr/core/tesseract-core-simd-lstm.wasm.js",
  "vendor/ocr/core/tesseract-core-simd-lstm.wasm",
  "vendor/ocr/lang/ara.traineddata.gz",
  "vendor/ocr/lang/eng.traineddata.gz",
  "vendor/ocr/licenses/tesseract.js-LICENSE.md",
  "vendor/ocr/licenses/tesseract.js-core-LICENSE",
  "vendor/ocr/licenses/ara-SOURCE-NOTICE.txt",
  "vendor/ocr/licenses/eng-SOURCE-NOTICE.txt"
].sort();

function fail(message) {
  console.error("Browser OCR manifest check failed: " + message);
  process.exit(1);
}

let manifest;
try {
  manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
} catch (error) {
  fail("manifest is missing or invalid JSON: " + error.message);
}

if (manifest.schemaVersion !== 1 || manifest.runtime !== "browser-ocr") {
  fail("unexpected manifest schema or runtime identifier");
}
if (!Array.isArray(manifest.packages) || !Array.isArray(manifest.assets)) {
  fail("packages and assets must be arrays");
}
const packageNames = manifest.packages.map(item => item.name + "@" + item.version).sort();
const expectedPackages = [
  "@tesseract.js-data/ara@1.0.0",
  "@tesseract.js-data/eng@1.0.0",
  "tesseract.js@5.1.1",
  "tesseract.js-core@5.1.1"
].sort();
if (JSON.stringify(packageNames) !== JSON.stringify(expectedPackages)) {
  fail("unexpected package set or versions");
}
for (const item of manifest.packages) {
  if (typeof item.integrity !== "string" || !/^sha512-[A-Za-z0-9+/]+={0,2}$/.test(item.integrity)) {
    fail("package is missing a valid SHA-512 SRI value: " + item.name);
  }
  if (item.url || item.downloadUrl || item.source !== "npm registry package") {
    fail("manifest must not expose external runtime download URLs: " + item.name);
  }
}

const actual = manifest.assets.map(item => item.path).sort();
if (JSON.stringify(actual) !== JSON.stringify(expected)) {
  fail("asset inventory differs from the required runtime and license files");
}
for (const item of manifest.assets) {
  if (!Number.isSafeInteger(item.bytes) || item.bytes <= 0 ||
      typeof item.sha256 !== "string" || !/^[a-f0-9]{64}$/.test(item.sha256)) {
    fail("invalid byte count or SHA-256 metadata: " + item.path);
  }
  if (item.path.startsWith("/") || item.path.split("/").includes("..")) {
    fail("unsafe asset path: " + item.path);
  }
  const absolute = path.resolve(root, "static", item.path);
  if (!absolute.startsWith(path.resolve(root, "static") + path.sep)) {
    fail("asset path escapes static directory: " + item.path);
  }
  let bytes;
  try {
    bytes = fs.readFileSync(absolute);
  } catch {
    fail("asset file is missing: " + item.path);
  }
  if (bytes.length !== item.bytes) fail("byte count mismatch: " + item.path);
  const digest = crypto.createHash("sha256").update(bytes).digest("hex");
  if (digest !== item.sha256) fail("SHA-256 mismatch: " + item.path);
}
console.log("Browser OCR manifest passed: " + manifest.assets.length + " assets verified.");
