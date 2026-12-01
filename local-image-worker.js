/* Image preprocessing worker. All work happens off the UI thread. */
"use strict";
self.onmessage = async event => {
  try {
    const data = event.data || {};
    if (data.type !== "preprocess-image" || !(data.file instanceof Blob)) throw new Error("طلب معالجة صورة غير صالح.");
    const bitmap = await createImageBitmap(data.file);
    const maxEdge = Math.max(600, Math.min(3200, Number(data.maxEdge) || 1800));
    const scale = Math.min(2.5, maxEdge / Math.max(bitmap.width, bitmap.height));
    const width = Math.max(1, Math.round(bitmap.width * scale));
    const height = Math.max(1, Math.round(bitmap.height * scale));
    const canvas = new OffscreenCanvas(width, height);
    const context = canvas.getContext("2d", { alpha: false });
    if (!context) throw new Error("تعذّر إنشاء مساحة معالجة الصورة.");
    context.drawImage(bitmap, 0, 0, width, height);
    bitmap.close();
    if (data.mode === "grayscale" || data.mode === "ocr") {
      const frame = context.getImageData(0, 0, width, height);
      const pixels = frame.data;
      const histogram = data.mode === "ocr" ? new Uint32Array(256) : null;
      let total = 0;
      for (let i = 0; i < pixels.length; i += 4) {
        const gray = Math.round(0.299 * pixels[i] + 0.587 * pixels[i + 1] + 0.114 * pixels[i + 2]);
        pixels[i] = pixels[i + 1] = pixels[i + 2] = gray;
        if (histogram) { histogram[gray]++; total += gray; }
      }
      if (histogram) {
        let count = 0, low = 0, high = 255;
        for (let i = 0; i < 256; i++) { count += histogram[i]; if (count >= width * height * 0.01) { low = i; break; } }
        count = 0;
        for (let i = 255; i >= 0; i--) { count += histogram[i]; if (count >= width * height * 0.01) { high = i; break; } }
        const invert = total / Math.max(1, width * height) < 110;
        const factor = high - low > 30 ? 255 / (high - low) : 1;
        for (let i = 0; i < pixels.length; i += 4) {
          let value = Math.max(0, Math.min(255, (pixels[i] - (high - low > 30 ? low : 0)) * factor));
          if (invert) value = 255 - value;
          pixels[i] = pixels[i + 1] = pixels[i + 2] = value;
        }
      }
      context.putImageData(frame, 0, 0);
    }
    const blob = await canvas.convertToBlob({ type: "image/png" });
    self.postMessage({ ok: true, result: { blob, width, height, sourceWidth: Math.round(width / scale), sourceHeight: Math.round(height / scale), scale } });
  } catch (error) {
    self.postMessage({ ok: false, error: String(error && error.message || error).slice(0, 240) });
  }
};
