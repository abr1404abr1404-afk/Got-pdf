import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const events = [];
const context = {
  window: { dispatchEvent: event => events.push(event), },
  navigator: { hardwareConcurrency: 12, deviceMemory: 16, userAgent: "Desktop Chrome", storage: { getDirectory() {} }, gpu: { requestAdapter() {} } },
  indexedDB: {},
  WebAssembly,
  Worker: function Worker() {},
  OffscreenCanvas: function OffscreenCanvas() {},
  CustomEvent: function CustomEvent(type, init) { this.type = type; this.detail = init.detail; },
  setTimeout, clearTimeout, Blob, Promise, Math, Number, String, Object, Array, TypeError, Error
};
vm.runInNewContext(fs.readFileSync(new URL("../../device-runtime.js", import.meta.url), "utf8"), context);
const api = context.window.GotPdfDevice;
assert.ok(api, "device runtime should register a public API");
const high = api.inspect();
assert.equal(high.profile, "high");
assert.equal(high.maxWorkers, 3);
assert.equal(high.webgpu, true);
assert.equal(high.localPdfEditing, true);
assert.equal(high.localOcrReady, false, "must not claim OCR runs locally before a local OCR model exists");
context.navigator.deviceMemory = 1;
context.navigator.hardwareConcurrency = 2;
context.navigator.userAgent = "iPhone";
const low = api.inspect();
assert.equal(low.profile, "conservative");
assert.equal(low.maxWorkers, 1);
assert.ok(low.maxImagePixels < high.maxImagePixels);
assert.equal(events.length, 1);
console.log("device-runtime smoke tests passed");
