/* Local-first adaptive device runtime for Alfalqi PDF.
 * Uses conservative browser capability hints and adapts after real OCR outcomes.
 * Device pages and document content are never sent anywhere by this module.
 */
(() => {
  "use strict";
  const clamp = (n, min, max) => Math.max(min, Math.min(max, n));
  const state = {
    profile: null, active: 0, queue: [], workerUrl: "./local-image-worker.js",
    pressureLevel: 0, slowRuns: 0, goodRuns: 0, readyEngines: new Set()
  };

  function inspect() {
    const nav = typeof navigator !== "undefined" ? navigator : {};
    const rawCores = Number(nav.hardwareConcurrency);
    const cores = clamp(Number.isFinite(rawCores) && rawCores > 0 ? rawCores : 2, 1, 64);
    const rawMemory = Number(nav.deviceMemory);
    const memoryKnown = Number.isFinite(rawMemory) && rawMemory > 0;
    const memoryGB = memoryKnown ? clamp(rawMemory, 0.5, 64) : null;
    const ua = String(nav.userAgent || "");
    const isIOS = /iPad|iPhone|iPod/.test(ua) || (nav.platform === "MacIntel" && Number(nav.maxTouchPoints) > 1);
    const connection = nav.connection || nav.mozConnection || nav.webkitConnection || {};
    const saveData = connection.saveData === true;
    const slowNetwork = /^(slow-2g|2g)$/.test(String(connection.effectiveType || ""));
    const wasm = typeof WebAssembly !== "undefined";
    const worker = typeof Worker !== "undefined";
    const offscreenCanvas = typeof OffscreenCanvas !== "undefined";
    const webgpuApiAvailable = !!(nav.gpu && typeof nav.gpu.requestAdapter === "function");
    const hasIndexedDB = typeof indexedDB !== "undefined";
    const storage = nav.storage || {};
    const opfs = typeof storage.getDirectory === "function";
    const conservative = cores <= 2 || (memoryKnown && memoryGB <= 2) || saveData ||
      (isIOS && cores <= 4);
    const high = !conservative && memoryKnown && memoryGB >= 8 && cores >= 8;
    const baseTier = conservative ? "conservative" : high ? "high" : "balanced";
    const pressure = state.pressureLevel;
    const tier = pressure > 0
      ? (baseTier === "high" && pressure === 1 ? "balanced" : "conservative")
      : baseTier;
    const maxWorkers = tier === "high" ? clamp(Math.floor(cores / 3), 2, 3) : tier === "balanced" ? 2 : 1;
    // iOS Safari is classified conservatively because deviceMemory is usually hidden,
    // but the old 2.5 MP / 1.5x cap often undersampled small Arabic table text.
    // Use a measured middle step on iOS while retaining one worker and serial pages.
    const iosSafeBoost = isIOS && pressure === 0 && !saveData;
    const maxImagePixels = tier === "high" ? 12_000_000 : tier === "balanced" ? 6_000_000
      : iosSafeBoost ? 3_500_000 : 2_500_000;
    const maxEdge = tier === "high" ? 2600 : tier === "balanced" ? 1900
      : iosSafeBoost ? 1750 : 1350;
    const renderScale = tier === "high" ? 3 : tier === "balanced" ? 2.2
      : iosSafeBoost ? 1.9 : 1.5;
    state.profile = {
      cores, memoryGB, memoryKnown, isIOS, wasm, worker, offscreenCanvas,
      webgpuApiAvailable, webgpuReady: false, indexedDB: hasIndexedDB, opfs,
      saveData, slowNetwork, maxWorkers, maxImagePixels, maxEdge, renderScale,
      profile: tier, baseProfile: baseTier, pressureLevel: pressure,
      localPdfEditing: true,
      localOcrReady: state.readyEngines.size > 0,
      readyOcrEngines: Array.from(state.readyEngines),
      paddleRecommended: tier === "high" && pressure === 0 && wasm && worker,
      paddleAllowed: pressure === 0 && (tier === "high" ||
        (tier === "balanced" && memoryKnown && memoryGB >= 6 && cores >= 6)) && wasm && worker,
      cloudFallbackRecommended: false
    };
    return { ...state.profile };
  }

  function getProfile() {
    return inspect();
  }

  function getOcrPlan(options = {}) {
    const p = inspect();
    const requestedEngine = options.requestedEngine === "paddle" ? "paddle" : "tesseract";
    return {
      tier: p.profile,
      requestedEngine,
      maxWorkers: p.maxWorkers,
      maxImagePixels: p.maxImagePixels,
      maxEdge: p.maxEdge,
      renderScale: p.renderScale,
      enableRecoveryPasses: p.profile !== "conservative" || (p.isIOS && p.pressureLevel === 0 && !p.saveData),
      // Balanced/high profiles can afford pixel-bounded poster recovery;
      // conservative and data-saver profiles retain their lighter OCR plan.
      enableLayoutTiles: !p.saveData && p.profile !== "conservative",
      allowPaddle: p.paddleAllowed,
      recommendPaddle: p.paddleRecommended,
      pageConcurrency: 1,
      saveData: p.saveData,
      webgpuReady: p.webgpuReady,
      note: p.profile === "high" ? "تم اختيار إعدادات موسعة لهذا الجهاز."
        : p.profile === "balanced" ? "تم اختيار إعدادات متوازنة للحفاظ على سرعة الجهاز."
        : "تم اختيار إعدادات خفيفة لتقليل استهلاك الذاكرة والحرارة."
    };
  }

  function markEngineReady(engine, ready = true) {
    const key = String(engine || "").trim();
    if (!key) return getProfile();
    if (ready) state.readyEngines.add(key);
    else state.readyEngines.delete(key);
    return inspect();
  }

  function reportOcrOutcome(outcome = {}) {
    const elapsed = Number(outcome.elapsedMs);
    const failed = outcome.success === false;
    if (failed || (Number.isFinite(elapsed) && elapsed > 45000)) {
      state.slowRuns += 1;
      state.goodRuns = 0;
      if (state.slowRuns >= 2) state.pressureLevel = Math.min(2, state.pressureLevel + 1);
    } else if (outcome.success === true) {
      state.goodRuns += 1;
      state.slowRuns = 0;
      if (state.goodRuns >= 3 && state.pressureLevel > 0) {
        state.pressureLevel -= 1;
        state.goodRuns = 0;
      }
    }
    return inspect();
  }

  async function probeStorage() {
    const nav = typeof navigator !== "undefined" ? navigator : {};
    try {
      if (!nav.storage || typeof nav.storage.estimate !== "function") return { supported: false };
      const estimate = await nav.storage.estimate();
      return {
        supported: true,
        quota: Number.isFinite(estimate.quota) ? estimate.quota : null,
        usage: Number.isFinite(estimate.usage) ? estimate.usage : null,
        available: Number.isFinite(estimate.quota) && Number.isFinite(estimate.usage)
          ? Math.max(0, estimate.quota - estimate.usage) : null
      };
    } catch (error) {
      return { supported: true, error: String(error && error.message || error) };
    }
  }

  async function probeWebGPU() {
    const nav = typeof navigator !== "undefined" ? navigator : {};
    if (!nav.gpu || typeof nav.gpu.requestAdapter !== "function") return { supported: false, ready: false };
    let adapter;
    try {
      adapter = await nav.gpu.requestAdapter({ powerPreference: "low-power" });
      if (!adapter) return { supported: true, ready: false };
      const info = adapter.info || {};
      const result = { supported: true, ready: true, vendor: info.vendor || "", architecture: info.architecture || "" };
      if (typeof adapter.destroy === "function") adapter.destroy();
      return result;
    } catch (error) {
      return { supported: true, ready: false, error: String(error && error.message || error) };
    }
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
    const plan = getOcrPlan();
    const maxEdge = clamp(Number(options.maxEdge) || plan.maxEdge, 600, 3200);
    return runWorkerTask({ type: "preprocess-image", file, maxEdge, mode: options.mode || "color" }, { timeoutMs: options.timeoutMs });
  }

  const api = Object.freeze({
    inspect, getProfile, getOcrPlan, markEngineReady, reportOcrOutcome,
    probeStorage, probeWebGPU, runWorkerTask, preprocessImage,
    get queueLength() { return state.queue.length; },
    get activeWorkers() { return state.active; }
  });
  if (typeof window !== "undefined") {
    window.GotPdfDevice = api;
    window.dispatchEvent(new CustomEvent("gotpdf:device-ready", { detail: getProfile() }));
  }
})();
