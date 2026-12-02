/* Free, browser-local PaddleOCR adapter for Alfalqi PDF.
 * The SDK and Arabic model are loaded only after the user explicitly selects PaddleOCR.
 * Images are passed to ONNX Runtime Web in the browser; this adapter never uploads them.
 */
(() => {
  "use strict";
  const SDK_URL = "https://cdn.jsdelivr.net/npm/@paddleocr/paddleocr-js@0.4.2/+esm";
  const WASM_PATHS = "https://cdn.jsdelivr.net/npm/onnxruntime-web@1.24.3/dist/";
  const engines = new Map();
  let sdkPromise = null;

  function modelLanguage(language) {
    const value = String(language || "ara").toLowerCase();
    return /^(eng|en|english)$/.test(value) ? "en" : "ar";
  }
  function engineOptions(language) {
    return {
      lang: language,
      ocrVersion: "PP-OCRv5",
      worker: false,
      ortOptions: {
        backend: "wasm",
        wasmPaths: WASM_PATHS,
        numThreads: 1,
        simd: true
      }
    };
  }
  async function createEngine(language) {
    const options = engineOptions(language);
    if (typeof window.__ALFALQI_PADDLEOCR_FACTORY__ === "function") {
      return window.__ALFALQI_PADDLEOCR_FACTORY__(options);
    }
    if (!sdkPromise) sdkPromise = import(SDK_URL).catch(error => { sdkPromise = null; throw error; });
    const sdk = await sdkPromise;
    if (!sdk || !sdk.PaddleOCR || typeof sdk.PaddleOCR.create !== "function") {
      throw new Error("لم يتم العثور على واجهة PaddleOCR.js الرسمية.");
    }
    return sdk.PaddleOCR.create(options);
  }
  function normalizePolygon(poly) {
    if (ArrayBuffer.isView(poly)) {
      const values = Array.from(poly), points = [];
      for (let i = 0; i + 1 < values.length; i += 2) points.push([Number(values[i]), Number(values[i + 1])]);
      return points;
    }
    if (!Array.isArray(poly)) return [];
    return poly.map(point => {
      if (Array.isArray(point)) return [Number(point[0]), Number(point[1])];
      if (point && typeof point === "object") return [Number(point.x), Number(point.y)];
      return [NaN, NaN];
    });
  }
  function itemToLine(item) {
    const text = String(item && item.text || "").trim().replace(/\s+/g, " ");
    const points = normalizePolygon(item && item.poly).filter(point =>
      point.length === 2 && Number.isFinite(point[0]) && Number.isFinite(point[1])
    );
    if (!text || points.length < 4) return null;
    const xs = points.map(point => point[0]), ys = points.map(point => point[1]);
    const rawScore = Number(item.score);
    const confidence = Number.isFinite(rawScore)
      ? Math.max(0, Math.min(100, rawScore <= 1 ? rawScore * 100 : rawScore)) : 0;
    const bbox = [Math.floor(Math.min(...xs)), Math.floor(Math.min(...ys)),
      Math.ceil(Math.max(...xs)), Math.ceil(Math.max(...ys))];
    if (bbox[2] <= bbox[0] || bbox[3] <= bbox[1]) return null;
    return { text, confidence, bbox, engine: "paddleocr-browser" };
  }
  async function recognize(canvas, language = "ara", options = {}) {
    if (!canvas || !Number(canvas.width) || !Number(canvas.height)) {
      throw new TypeError("يجب تمرير صورة صفحة صالحة إلى PaddleOCR.");
    }
    const lang = modelLanguage(language);
    if (typeof options.onStatus === "function") options.onStatus("تحميل نموذج PaddleOCR " + (lang === "ar" ? "العربي" : "الإنجليزي") + "…");
    let enginePromise = engines.get(lang);
    if (!enginePromise) {
      enginePromise = Promise.resolve().then(() => createEngine(lang)).catch(error => {
        engines.delete(lang);
        throw error;
      });
      engines.set(lang, enginePromise);
    }
    const engine = await enginePromise;
    if (!engine || typeof engine.predict !== "function") throw new Error("لم يتهيأ محرك PaddleOCR.");
    if (typeof options.onStatus === "function") options.onStatus("جارٍ قراءة الصفحة محليًا باستخدام PaddleOCR…");
    const results = await engine.predict(canvas);
    const result = Array.isArray(results) ? results[0] : results;
    const lines = (result && Array.isArray(result.items) ? result.items : []).map(itemToLine).filter(Boolean);
    if (!lines.length) throw new Error("لم يُرجع PaddleOCR أي أسطر نصية.");
    return {
      lines,
      image_width: Number(result.image && result.image.width) || canvas.width,
      image_height: Number(result.image && result.image.height) || canvas.height,
      metrics: result.metrics || null,
      runtime: result.runtime || null
    };
  }
  window.GotPdfPaddleOCR = Object.freeze({ recognize });
})();
