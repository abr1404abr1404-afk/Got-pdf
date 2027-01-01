import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import vm from "node:vm";

const engineBase = new URL("../../vendor/bentopdf-editcore/editcore/pdfium/", import.meta.url);
const engineJs = fs.readFileSync(new URL("pdfium.js", engineBase));
const engineWasm = fs.readFileSync(new URL("pdfium.wasm", engineBase));
const sha256 = bytes => crypto.createHash("sha256").update(bytes).digest("hex");
assert.equal(sha256(engineJs), "803aa4a52066752daffe77e8933957e79e01f1e98c8c105ca184186c2d52565b");
assert.equal(sha256(engineWasm), "f4d1b0bd79f30c839f560a94c8ff45bdc369d92dc1d79e526109246916ef7755");
assert.deepEqual([...engineWasm.subarray(0, 4)], [0, 97, 115, 109], "bundled WASM must have a valid header");
const engineJsText = engineJs.toString("utf8");
assert.ok(engineJsText.includes("_ec_save_document_for_session"));
assert.ok(engineJsText.includes("_ec_document_forget_rollback_failure"));
assert.ok(!engineJsText.includes("_ec_test_set_failpoint"), "production bundle must not expose test failpoints");
assert.ok(fs.existsSync(new URL("LICENSE", engineBase)));
assert.ok(fs.existsSync(new URL("LICENSE.pdfium", engineBase)));

const libraryBase = new URL("../../vendor/local-libs/", import.meta.url);
const localLibraries = [
  ["pdfjs-3.11.174/pdf.min.js", "5b5799e6f8c680663207ac5b42ee14eed2a406fa7af48f50c154f0c0b1566946"],
  ["pdfjs-3.11.174/pdf.worker.min.js", "feabdf309770ed24bba31a5467836cdc8cf639c705af27d52b585b041bb8527b"],
  ["pdf-lib-1.17.1/pdf-lib.min.js", "0f9a5cad07941f0826586c94e089d89b918c46e5c17cf2d5a3c6f666e3bc694f"],
  ["jszip-3.10.1/jszip.min.js", "acc7e41455a80765b5fd9c7ee1b8078a6d160bbbca455aeae854de65c947d59e"]
];
for (const [relativePath, expectedHash] of localLibraries) {
  const bytes = fs.readFileSync(new URL(relativePath, libraryBase));
  assert.equal(sha256(bytes), expectedHash, `${relativePath} integrity`);
}
assert.ok(fs.existsSync(new URL("pdfjs-3.11.174/LICENSE", libraryBase)));
assert.ok(fs.existsSync(new URL("pdf-lib-1.17.1/LICENSE.md", libraryBase)));
assert.ok(fs.existsSync(new URL("jszip-3.10.1/LICENSE.markdown", libraryBase)));
const indexHtml = fs.readFileSync(new URL("../../index.html", import.meta.url), "utf8");
assert.ok(indexHtml.includes("./vendor/local-libs/pdfjs-3.11.174/pdf.min.js"));
assert.ok(indexHtml.includes("./vendor/local-libs/pdf-lib-1.17.1/pdf-lib.min.js"));
assert.ok(indexHtml.includes("./vendor/local-libs/pdfjs-3.11.174/pdf.worker.min.js"));
assert.ok(indexHtml.includes("./vendor/local-libs/jszip-3.10.1/jszip.min.js"));
assert.ok(!indexHtml.includes("cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174"));
assert.ok(!indexHtml.includes("cdnjs.cloudflare.com/ajax/libs/pdf-lib/1.17.1"));
assert.ok(!indexHtml.includes("cdnjs.cloudflare.com/ajax/libs/jszip/3.10.1"));
const serviceWorkerSource = fs.readFileSync(new URL("../../sw.js", import.meta.url), "utf8");
assert.ok(serviceWorkerSource.includes('const CACHE_VERSION = "shell-v11";'));
for (const [path] of localLibraries) {
  assert.ok(serviceWorkerSource.includes("./vendor/local-libs/" + path));
}
const requiredRuntimeAssets = [
  "pdfjs-document-adapter.js",
  "overlay-geometry.js",
  "viewer-upgrade.js",
  "experience-toolbar.js",
  "render-tools.js"
];
for (const path of requiredRuntimeAssets) {
  assert.ok(serviceWorkerSource.includes('"./' + path + '"'), `${path} must be a required offline runtime asset`);
}
const additionalShellAssets = [
  "config.js",
  "experience.css",
  "viewer-upgrade.css",
  "engine-inspection-report.css",
  "browser-ocr-runtime.js",
  "paddleocr-browser.js",
  "device-runtime.js",
  "engine-inspection-report.js"
];
for (const path of additionalShellAssets) {
  assert.ok(serviceWorkerSource.includes('"./' + path + '"'), `${path} must be precached as an app-shell asset`);
}

const cacheEntries = new Map();
const cache = {
  async match(request) { return cacheEntries.get(request.url || String(request)) || null; },
  async put(request, response) {
    cacheEntries.set(request.url || String(request), response.clone());
  }
};
let online = true;
const requested = [];
const listeners = new Map();
const scope = "https://app.example.test/Got-pdf/";
const self = {
  location: new URL(scope),
  registration: { scope },
  clients: { claim: async () => {} },
  skipWaiting: async () => {},
  addEventListener(name, listener) { listeners.set(name, listener); }
};
const context = {
  self,
  caches: { open: async () => cache, keys: async () => ["alfalqi-pdf-shell-v11"] },
  URL,
  Request,
  Response,
  fetch: async request => {
    requested.push(request.url);
    if (!online) throw new TypeError("offline");
    return new Response("asset:" + request.url, { status: 200 });
  },
  Promise
};
vm.runInNewContext(serviceWorkerSource, context);

function dispatch(url, { destination = "", method = "GET", mode = "cors" } = {}) {
  let responsePromise;
  listeners.get("fetch")({
    request: { url, method, destination, mode },
    respondWith(promise) { responsePromise = promise; }
  });
  return responsePromise;
}

let installPromise;
listeners.get("install")({ waitUntil(promise) { installPromise = promise; } });
await installPromise;

const requiredLocalPaths = [
  "vendor/bentopdf-editcore/editcore/pdfium/pdfium.js",
  "vendor/bentopdf-editcore/editcore/pdfium/pdfium.wasm",
  ...localLibraries.map(([path]) => "vendor/local-libs/" + path),
  ...requiredRuntimeAssets
].map(path => new URL(path, scope).href);
const precachedShellPaths = additionalShellAssets.map(path => new URL(path, scope).href);
for (const path of [...requiredLocalPaths, ...precachedShellPaths]) {
  assert.ok(cacheEntries.has(path), `${path} must be cached during service-worker install`);
}
online = false;
for (const path of [...requiredLocalPaths, ...precachedShellPaths]) {
  const cachedAsset = await dispatch(path, { destination: "script", mode: "same-origin" });
  assert.equal(await cachedAsset.text(), "asset:" + path, `${path} must remain available offline`);
}

const beforeRejected = requested.length;
const oldCdn = "https://cdn.jsdelivr.net/gh/abr1404abr1404-afk/bentopdf-pdfium-viewer@eec153dd/packages/pdfium/src/vendor/pdfium.wasm";
const oldRaw = "https://raw.githubusercontent.com/abr1404abr1404-afk/bentopdf-pdfium-viewer/eec153dd/packages/pdfium/src/vendor/pdfium.js";
const oldPdfJsCdn = "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js";
const oldPdfLibCdn = "https://cdnjs.cloudflare.com/ajax/libs/pdf-lib/1.17.1/pdf-lib.min.js";
const oldJsZipCdn = "https://cdnjs.cloudflare.com/ajax/libs/jszip/3.10.1/jszip.min.js";
assert.equal(dispatch(oldCdn), undefined, "PDFium must no longer depend on the external CDN");
assert.equal(dispatch(oldRaw, { destination: "script" }), undefined, "PDFium must not fall back to raw GitHub");
assert.equal(dispatch(oldPdfJsCdn, { destination: "script" }), undefined, "PDF.js must be local");
assert.equal(dispatch(oldPdfLibCdn, { destination: "script" }), undefined, "pdf-lib must be local");
assert.equal(dispatch(oldJsZipCdn, { destination: "script" }), undefined, "JSZip must be local");
assert.equal(dispatch("https://attacker.example/pdfium.js", { destination: "script" }), undefined);
assert.equal(dispatch(scope + "api/pdf/workflow/session/1", { mode: "same-origin" }), undefined,
  "API responses are never handled by the cache layer");
assert.equal(requested.length, beforeRejected, "external engine and API requests are not fetched by the cache handler");

async function assertRequiredAssetFailure(suffix, message) {
  const failedInstallListeners = new Map();
  const failedInstallSelf = {
    ...self,
    addEventListener(name, listener) { failedInstallListeners.set(name, listener); }
  };
  const failedInstallContext = {
    ...context,
    self: failedInstallSelf,
    caches: { open: async () => cache, keys: async () => ["alfalqi-pdf-shell-v11"] },
    fetch: async request => {
      if (request.url.endsWith(suffix)) throw new TypeError(message);
      return new Response("optional asset", { status: 200 });
    }
  };
  vm.runInNewContext(serviceWorkerSource, failedInstallContext);
  let failedInstallPromise;
  failedInstallListeners.get("install")({ waitUntil(promise) { failedInstallPromise = promise; } });
  await assert.rejects(failedInstallPromise, new RegExp(message),
    `service-worker install must fail when ${suffix} is unavailable`);
}
await assertRequiredAssetFailure("/pdfium.wasm", "required PDFium WASM unavailable");
await assertRequiredAssetFailure("/jszip.min.js", "required JSZip unavailable");
await assertRequiredAssetFailure("/overlay-geometry.js", "required overlay geometry unavailable");

console.log("service-worker offline complete app-shell tests passed");
