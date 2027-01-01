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
  caches: { open: async () => cache, keys: async () => ["alfalqi-pdf-shell-v9"] },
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
vm.runInNewContext(fs.readFileSync(new URL("../../sw.js", import.meta.url), "utf8"), context);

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

const localJs = new URL("vendor/bentopdf-editcore/editcore/pdfium/pdfium.js", scope).href;
const localWasm = new URL("vendor/bentopdf-editcore/editcore/pdfium/pdfium.wasm", scope).href;
assert.ok(cacheEntries.has(localJs), "PDFium JS must be cached during service-worker install");
assert.ok(cacheEntries.has(localWasm), "PDFium WASM must be cached during service-worker install");
online = false;
const cachedJs = await dispatch(localJs, { destination: "script", mode: "same-origin" });
assert.equal(await cachedJs.text(), "asset:" + localJs, "local PDFium JS remains available offline");
const cachedWasm = await dispatch(localWasm, { mode: "same-origin" });
assert.equal(await cachedWasm.text(), "asset:" + localWasm, "local PDFium WASM remains available offline");

const beforeRejected = requested.length;
const oldCdn = "https://cdn.jsdelivr.net/gh/abr1404abr1404-afk/bentopdf-pdfium-viewer@eec153dd/packages/pdfium/src/vendor/pdfium.wasm";
const oldRaw = "https://raw.githubusercontent.com/abr1404abr1404-afk/bentopdf-pdfium-viewer/eec153dd/packages/pdfium/src/vendor/pdfium.js";
assert.equal(dispatch(oldCdn), undefined, "PDFium must no longer depend on the external CDN");
assert.equal(dispatch(oldRaw, { destination: "script" }), undefined, "PDFium must not fall back to raw GitHub");
assert.equal(dispatch("https://attacker.example/pdfium.js", { destination: "script" }), undefined);
assert.equal(dispatch(scope + "api/pdf/workflow/session/1", { mode: "same-origin" }), undefined,
  "API responses are never handled by the cache layer");
assert.equal(requested.length, beforeRejected, "external engine and API requests are not fetched by the cache handler");

const failedInstallListeners = new Map();
const failedInstallSelf = {
  ...self,
  addEventListener(name, listener) { failedInstallListeners.set(name, listener); }
};
const failedInstallContext = {
  ...context,
  self: failedInstallSelf,
  caches: { open: async () => cache, keys: async () => ["alfalqi-pdf-shell-v9"] },
  fetch: async request => {
    if (request.url.endsWith("/pdfium.wasm")) throw new TypeError("required PDFium WASM unavailable");
    return new Response("optional asset", { status: 200 });
  }
};
vm.runInNewContext(fs.readFileSync(new URL("../../sw.js", import.meta.url), "utf8"), failedInstallContext);
let failedInstallPromise;
failedInstallListeners.get("install")({ waitUntil(promise) { failedInstallPromise = promise; } });
await assert.rejects(failedInstallPromise, /required PDFium WASM unavailable/,
  "service-worker install must fail instead of claiming offline-ready without the engine");

console.log("service-worker local PDFium offline tests passed");
