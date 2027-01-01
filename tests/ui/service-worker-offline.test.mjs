import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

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
const self = {
  location: new URL("https://app.example.test/"),
  registration: { scope: "https://app.example.test/" },
  clients: { claim: async () => {} },
  skipWaiting: async () => {},
  addEventListener(name, listener) { listeners.set(name, listener); }
};
const context = {
  self,
  caches: { open: async () => cache, keys: async () => ["alfalqi-pdf-shell-v8"] },
  URL,
  Request,
  Response,
  fetch: async request => {
    requested.push(request.url);
    if (!online) throw new TypeError("offline");
    return new Response("pinned engine asset", { status: 200 });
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

const revision = "eec153dd";
const cdnJs = `https://cdn.jsdelivr.net/gh/abr1404abr1404-afk/bentopdf-pdfium-viewer@${revision}/packages/pdfium/src/vendor/pdfium.js`;
const cdnWasm = `https://cdn.jsdelivr.net/gh/abr1404abr1404-afk/bentopdf-pdfium-viewer@${revision}/packages/pdfium/src/vendor/pdfium.wasm`;
const wrongRevision = cdnJs.replace(revision, "main");
const rawJs = `https://raw.githubusercontent.com/abr1404abr1404-afk/bentopdf-pdfium-viewer/${revision}/packages/pdfium/src/vendor/pdfium.js`;
const previousEngine = cdnJs.replace(revision, "3f6b6114b166760de18923d9e737932a5c0adbcb");

const jsResponse = await dispatch(cdnJs, { destination: "script" });
assert.ok(jsResponse, "pinned CDN engine JavaScript must be intercepted");
assert.equal(await (await jsResponse).text(), "pinned engine asset");
assert.ok(cacheEntries.has(cdnJs), "successful engine download is cached");

const wasmResponse = await dispatch(cdnWasm);
assert.ok(wasmResponse, "pinned CDN WASM must be intercepted");
await wasmResponse;
assert.ok(cacheEntries.has(cdnWasm), "successful WASM download is cached");

const rawResponse = await dispatch(rawJs, { destination: "script" });
assert.ok(rawResponse, "the pinned fallback host is supported");
await rawResponse;
assert.ok(cacheEntries.has(rawJs));

online = false;
const cachedJs = await dispatch(cdnJs, { destination: "script" });
assert.equal(await cachedJs.text(), "pinned engine asset", "cached engine remains available offline");
const cachedWasm = await dispatch(cdnWasm);
assert.equal(await cachedWasm.text(), "pinned engine asset", "cached WASM remains available offline");

const beforeRejected = requested.length;
assert.equal(dispatch(wrongRevision, { destination: "script" }), undefined, "unversioned/other revisions are not intercepted");
assert.equal(dispatch(previousEngine, { destination: "script" }), undefined,
  "the prior engine revision is not intercepted after the safety upgrade");
assert.equal(dispatch("https://attacker.example/pdfium.js", { destination: "script" }), undefined);
assert.equal(dispatch("https://app.example.test/api/pdf/workflow/session/1", { mode: "same-origin" }), undefined,
  "API responses are never handled by the cache layer");
assert.equal(requested.length, beforeRejected, "rejected and API requests are not fetched by this cache handler");
console.log("service-worker pinned-engine offline tests passed");
