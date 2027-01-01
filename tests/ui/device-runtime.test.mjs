import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

function loadRuntime(nav) {
  const events = [];
  const context = {
    window: { dispatchEvent: event => events.push(event) },
    navigator: nav,
    indexedDB: {},
    WebAssembly,
    Worker: function Worker() {},
    OffscreenCanvas: function OffscreenCanvas() {},
    CustomEvent: function CustomEvent(type, init) { this.type = type; this.detail = init.detail; },
    setTimeout, clearTimeout, Blob, Promise, Math, Number, String, Object, Array, TypeError, Error
  };
  vm.runInNewContext(fs.readFileSync(new URL("../../device-runtime.js", import.meta.url), "utf8"), context);
  return { api: context.window.GotPdfDevice, events };
}

const strong = loadRuntime({
  hardwareConcurrency: 12, deviceMemory: 16, userAgent: "Desktop Chrome",
  storage: { getDirectory() {}, estimate: async () => ({ quota: 1000, usage: 100 }) },
  gpu: { requestAdapter: async () => ({ info: { vendor: "test" }, destroy() {} }) }
});
const high = strong.api.inspect();
assert.equal(high.profile, "high");
assert.equal(high.maxWorkers, 3);
assert.equal(high.paddleAllowed, true);
assert.equal(high.paddleRecommended, true);
assert.equal(high.localPdfEditing, true);
assert.equal(high.localOcrReady, false);
assert.equal(strong.api.getOcrPlan().enableLayoutTiles, true);
assert.equal(strong.api.getOcrPlan().renderScale, 3);
assert.equal((await strong.api.probeWebGPU()).ready, true);
assert.equal((await strong.api.probeStorage()).available, 900);
strong.api.markEngineReady("Tesseract");
assert.equal(strong.api.getProfile().localOcrReady, true);

const medium = loadRuntime({ hardwareConcurrency: 6, deviceMemory: 4, userAgent: "Android Chrome" });
assert.equal(medium.api.getOcrPlan().tier, "balanced");
assert.equal(medium.api.getOcrPlan().allowPaddle, false, "4 GB devices keep the lightweight Tesseract baseline");
assert.equal(medium.api.getOcrPlan().enableLayoutTiles, true, "balanced devices use bounded tile recovery for low-confidence poster OCR");

const weak = loadRuntime({
  hardwareConcurrency: 2, deviceMemory: 1, userAgent: "iPhone",
  connection: { saveData: true, effectiveType: "2g" }
});
const low = weak.api.getOcrPlan({ requestedEngine: "paddle" });
assert.equal(low.tier, "conservative");
assert.equal(low.maxWorkers, 1);
assert.equal(low.maxImagePixels, 2500000);
assert.equal(low.enableRecoveryPasses, false);
assert.equal(low.allowPaddle, false);
assert.equal(low.pageConcurrency, 1);
assert.ok(low.renderScale < medium.api.getOcrPlan().renderScale);
weak.api.reportOcrOutcome({ success: false });
weak.api.reportOcrOutcome({ success: false });
assert.equal(weak.api.getProfile().pressureLevel, 1);
assert.equal(weak.api.getOcrPlan().tier, "conservative");
console.log("adaptive device-runtime tests passed");


// iOS Safari without data-saver gets a modest OCR-resolution increase while
// retaining a single worker and conservative recovery policy.
const iphone = loadRuntime({ hardwareConcurrency: 4, userAgent: "iPhone", maxTouchPoints: 5 });
const iosPlan = iphone.api.getOcrPlan();
assert.equal(iosPlan.tier, "conservative");
assert.equal(iosPlan.maxWorkers, 1);
assert.equal(iosPlan.maxImagePixels, 3500000);
assert.equal(iosPlan.maxEdge, 1750);
assert.equal(iosPlan.renderScale, 1.9);
assert.equal(iosPlan.enableRecoveryPasses, true, "iPhones without data saver get bounded low-confidence recovery passes");
assert.equal(iosPlan.enableLayoutTiles, false, "conservative iPhones keep the lighter single-page OCR plan");

const iphoneSaver = loadRuntime({ hardwareConcurrency: 4, userAgent: "iPhone", maxTouchPoints: 5, connection: { saveData: true } });
assert.equal(iphoneSaver.api.getOcrPlan().maxImagePixels, 2500000, "data-saver devices keep the original low-memory plan");
assert.equal(iphoneSaver.api.getOcrPlan().enableRecoveryPasses, false, "data-saver devices avoid extra OCR passes");
assert.equal(iphoneSaver.api.getOcrPlan().enableLayoutTiles, false, "data-saver devices avoid layout-tile OCR passes");
