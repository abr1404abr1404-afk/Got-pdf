/* Browser-local Arabic PaddleOCR adapter for Alfalqi PDF.
 * Uses the MIT-licensed ppu-paddle-ocr web entry and Paddle PP-OCRv5 ONNX models.
 * Page images stay in the browser; only public SDK/model assets are downloaded.
 */
(() => {
  "use strict";
  const SDK_URL = "https://cdn.jsdelivr.net/npm/ppu-paddle-ocr@6.7.1/web/index.js";
  const services = new Map();
  let sdkPromise = null;

  function presetFor(language) {
    const value = String(language || "ara").toLowerCase();
    if (/^(eng|en|english)$/.test(value)) return { key: "en", exportName: "V5_EN_MOBILE_MODEL" };
    if (value.includes("+")) return { key: "mixed", exportName: "V6_TINY_MODEL" };
    return { key: "ar", exportName: "V5_ARABIC_MOBILE_MODEL" };
  }

  function serviceOptions(preset) {
    return {
      language: preset.key,
      modelPreset: preset.exportName,
      processing: { engine: "canvas-native" },
      recognition: {
        minimumConfidence: 0.25,
        mainThreadYieldMs: 20
      }
    };
  }

  async function loadSdk() {
    if (!sdkPromise) {
      sdkPromise = import(SDK_URL).catch(error => {
        sdkPromise = null;
        throw error;
      });
    }
    return sdkPromise;
  }

  async function createService(preset) {
    const options = serviceOptions(preset);
    if (typeof window.__ALFALQI_PADDLEOCR_FACTORY__ === "function") {
      const mocked = await window.__ALFALQI_PADDLEOCR_FACTORY__(options);
      if (mocked && typeof mocked.initialize === "function") await mocked.initialize();
      return mocked;
    }
    const sdk = await loadSdk();
    const Model = sdk && sdk[preset.exportName];
    if (!sdk || typeof sdk.PaddleOcrService !== "function" || !Model) {
      throw new Error("لم يتم تحميل إصدار PaddleOCR العربي المتوافق.");
    }
    const service = new sdk.PaddleOcrService({
      model: Model,
      processing: options.processing,
      recognition: options.recognition
    });
    await service.initialize();
    if (typeof service.isInitialized === "function" && !service.isInitialized()) {
      throw new Error("لم تكتمل تهيئة نموذج PaddleOCR.");
    }
    return service;
  }

  function restoreArabicLogicalOrder(value) {
    const text = String(value || "");
    if (!/[\\u0600-\\u06FF\\u0750-\\u077F\\u08A0-\\u08FF]/u.test(text)) return text;
    // PaddleOCR returns Arabic word runs in visual order. Reverse word order
    // and reverse graphemes only inside Arabic words. Keep Latin words and
    // numeric runs in logical LTR order; reversing the entire line corrupts
    // model names, dates, legal article numbers and mixed-script identifiers.
    return text.trim().split(/\\s+/u).reverse().map(token => {
      if (!/[\\u0600-\\u06FF\\u0750-\\u077F\\u08A0-\\u08FF]/u.test(token)) return token;
      const match = token.match(/^([^\\p{L}\\p{N}]*)([\\p{L}\\p{N}]+)([^\\p{L}\\p{N}]*)$/u);
      const core = match ? match[2] : token;
      const prefix = match ? match[1] : "";
      const suffix = match ? match[3] : "";
      const graphemes = typeof Intl !== "undefined" && typeof Intl.Segmenter === "function"
        ? Array.from(new Intl.Segmenter("ar", { granularity: "grapheme" }).segment(core), part => part.segment)
        : Array.from(core);
      return prefix + graphemes.reverse().join("") + suffix;
    }).join(" ");
  }

  function normalizeGroup(group, direction) {
    const items = Array.isArray(group) ? group.filter(item =>
      item && typeof item.text === "string" && item.text.trim() && item.box &&
      Number.isFinite(Number(item.box.x)) && Number.isFinite(Number(item.box.y)) &&
      Number.isFinite(Number(item.box.width)) && Number.isFinite(Number(item.box.height))
    ) : [];
    if (!items.length) return null;
    // ppu-paddle-ocr documents line items as left-to-right sorted. For Arabic,
    // restore the right-to-left word order by geometry, then restore each
    // recognizer's visual-order glyph sequence to logical Unicode.
    const orderedItems = direction === "ar"
      ? items.slice().sort((a, b) =>
          (Number(b.box.x) + Number(b.box.width) / 2) -
          (Number(a.box.x) + Number(a.box.width) / 2))
      : items;
    const text = orderedItems.map(item => direction === "ar"
      ? restoreArabicLogicalOrder(item.text.trim()) : item.text.trim())
      .filter(Boolean).join(" ").replace(/\\s+/g, " ").trim();
    if (!text) return null;
    const x0 = Math.min(...items.map(item => Number(item.box.x)));
    const y0 = Math.min(...items.map(item => Number(item.box.y)));
    const x1 = Math.max(...items.map(item => Number(item.box.x) + Number(item.box.width)));
    const y1 = Math.max(...items.map(item => Number(item.box.y) + Number(item.box.height)));
    const scores = items.map(item => Number(item.confidence)).filter(Number.isFinite);
    const confidence = scores.length ? scores.reduce((sum, score) => sum + score, 0) / scores.length : 0;
    if (x1 <= x0 || y1 <= y0) return null;
    return {
      text,
      confidence: Math.max(0, Math.min(100, confidence * 100)),
      bbox: [Math.floor(x0), Math.floor(y0), Math.ceil(x1), Math.ceil(y1)],
      engine: "ppu-paddle-ocr-web"
    };
  }

  async function recognize(canvas, language = "ara", options = {}) {
    if (!canvas || !Number(canvas.width) || !Number(canvas.height)) {
      throw new TypeError("يجب تمرير صورة صفحة صالحة إلى PaddleOCR.");
    }
    const preset = presetFor(language);
    if (typeof options.onStatus === "function") {
      options.onStatus("تحميل نموذج PaddleOCR " + (preset.key === "en" ? "الإنجليزي" : preset.key === "mixed" ? "متعدد اللغات" : "العربي") + "…");
    }
    let servicePromise = services.get(preset.key);
    if (!servicePromise) {
      servicePromise = Promise.resolve().then(() => createService(preset)).catch(error => {
        services.delete(preset.key);
        throw error;
      });
      services.set(preset.key, servicePromise);
    }
    const service = await servicePromise;
    if (!service || typeof service.recognize !== "function") {
      throw new Error("لم يتهيأ محرك PaddleOCR للمتصفح.");
    }
    if (typeof options.onStatus === "function") {
      options.onStatus("جارٍ قراءة الصفحة محليًا باستخدام نموذج PaddleOCR…");
    }
    const result = await service.recognize(canvas, {
      flatten: false,
      strategy: "per-line",
      minimumConfidence: 0.25
    });
    const lines = (result && Array.isArray(result.lines) ? result.lines : [])
      .map(group => normalizeGroup(group, preset.key))
      .filter(Boolean)
      .sort((a, b) => a.bbox[1] - b.bbox[1]);
    if (!lines.length) throw new Error("لم يُرجع نموذج PaddleOCR أي أسطر نصية.");
    return {
      lines,
      image_width: canvas.width,
      image_height: canvas.height,
      confidence: Number(result.confidence) || 0,
      engine: "ppu-paddle-ocr-web",
      model: preset.exportName
    };
  }

  window.GotPdfPaddleOCR = Object.freeze({ recognize });
  window.addEventListener("pagehide", () => {
    for (const promise of services.values()) {
      Promise.resolve(promise).then(service => service && service.destroy && service.destroy()).catch(() => {});
    }
    services.clear();
  });
})();
