/* Local-first device runtime for Alfalqi PDF.
 * Conservative resource budgeting: never assumes the whole device is available.
 */
(() => {
  "use strict";
  const clamp = (n, min, max) => Math.max(min, Math.min(max, n));
  const state = { profile: null, active: 0, queue: [], workerUrl: "./local-image-worker.js" };

  function inspect() {
    const nav = typeof navigator !== "undefined" ? navigator : {};
    const cores = clamp(Number(nav.hardwareConcurrency) || 2, 1, 64);
    const memoryGB = clamp(Number(nav.deviceMemory) || 2, 0.5, 64);
    const ua = String(nav.userAgent || "");
    const isIOS = /iPad|iPhone|iPod/.test(ua) || (nav.platform === "MacIntel" && Number(nav.maxTouchPoints) > 1);
    const wasm = typeof WebAssembly !== "undefined";
    const worker = typeof Worker !== "undefined";
    const offscreenCanvas = typeof OffscreenCanvas !== "undefined";
    const webgpu = !!(nav.gpu && typeof nav.gpu.requestAdapter === "function");
    const hasIndexedDB = typeof indexedDB !== "undefined";
    const opfs = !!(typeof navigator !== "undefined" && navigator.storage && navigator.storage.getDirectory);
    const lowMemory = memoryGB <= 2 || cores <= 2 || isIOS;
    const maxWorkers = lowMemory ? 1 : clamp(Math.floor(cores / 2), 1, 3);
    const maxImagePixels = lowMemory ? 3_500_000 : memoryGB <= 4 ? 7_000_000 : 14_000_000;
    state.profile = {
      cores, memoryGB, isIOS, wasm, worker, offscreenCanvas, webgpu,
      indexedDB: hasIndexedDB, opfs, maxWorkers, maxImagePixels,
      profile: lowMemory ? "conservative" : memoryGB >= 8 && cores >= 8 ? "high" : "balanced",
      localPdfEditing: true,
      localOcrReady: false,
      cloudFallbackRecommended: true
    };
    return { ...state.profile };
  }

  function getProfile() {
    return state.profile ? { ...state.profile } : inspect();
  }

  function runWorkerTask(payload, options = {}) {
    const p = getProfile();
    if (!p.worker) return Promise.reject(new Error("هذا المتصفح لا يدعم Web Workers."));
    const url = options.workerUrl || state.workerUrl;
    return new Promise((resolve, reject) => {
      const task = { payload, url, resolve, reject, timeout: clamp(Number(options.timeoutMs) || 45000, 1000, 120000) };
      state.queue.push(task);
      pump();
    });
  }

  function pump() {
    const p = getProfile();
    while (state.active < p.maxWorkers && state.queue.length) {
      const task = state.queue.shift();
      state.active += 1;
      let worker;
      let finished = false;
      const finish = (error, value) => {
        if (finished) return;
        finished = true;
        clearTimeout(timer);
        if (worker) worker.terminate();
        state.active = Math.max(0, state.active - 1);
        if (error) task.reject(error); else task.resolve(value);
        pump();
      };
      const timer = setTimeout(() => finish(new Error("انتهت مهلة المعالجة المحلية.")), task.timeout);
      try {
        worker = new Worker(task.url);
        worker.onmessage = event => {
          const data = event.data || {};
          if (data.ok) finish(null, data.result);
          else finish(new Error(data.error || "تعذّرت المعالجة المحلية."));
        };
        worker.onerror = () => finish(new Error("تعطّل عامل المعالجة المحلي."));
        worker.postMessage(task.payload);
      } catch (error) {
        finish(error instanceof Error ? error : new Error(String(error)));
      }
    }
  }

  async function preprocessImage(file, options = {}) {
    if (!(file instanceof Blob)) throw new TypeError("يجب تحديد ملف صورة صالح.");
    const p = getProfile();
    const maxEdge = clamp(Number(options.maxEdge) || (p.profile === "conservative" ? 1500 : 2200), 600, 3200);
    return runWorkerTask({ type: "preprocess-image", file, maxEdge, mode: options.mode || "color" }, { timeoutMs: options.timeoutMs });
  }

  const api = Object.freeze({
    inspect, getProfile, runWorkerTask, preprocessImage,
    get queueLength() { return state.queue.length; },
    get activeWorkers() { return state.active; }
  });
  if (typeof window !== "undefined") {
    window.GotPdfDevice = api;
    window.dispatchEvent(new CustomEvent("gotpdf:device-ready", { detail: getProfile() }));
  }
})();
