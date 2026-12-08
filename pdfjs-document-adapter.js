/* Alfalqi PDF.js -> canonical document snapshot adapter.
 * Read-only bridge. It never writes PDF bytes and never marks imported text editable.
 * Canonical coordinates: PDF points, unrotated CropBox, top-left origin.
 */
(function (root) {
  "use strict";

  function multiply(a, b) {
    return [
      a[0] * b[0] + a[2] * b[1],
      a[1] * b[0] + a[3] * b[1],
      a[0] * b[2] + a[2] * b[3],
      a[1] * b[2] + a[3] * b[3],
      a[0] * b[4] + a[2] * b[5] + a[4],
      a[1] * b[4] + a[3] * b[5] + a[5]
    ];
  }

  function transformTextItem(item, viewport, util) {
    if (!item || typeof item.str !== "string" || !Array.isArray(item.transform) ||
        item.transform.length !== 6 || !viewport || !Array.isArray(viewport.transform)) {
      return null;
    }
    const matrix = util && typeof util.transform === "function"
      ? util.transform(viewport.transform, item.transform)
      : multiply(viewport.transform, item.transform);
    const baselineLength = Math.hypot(matrix[0], matrix[1]);
    const ascentLength = Math.hypot(matrix[2], matrix[3]);
    const width = Math.abs(Number(item.width) || 0) * (Number(viewport.scale) || 1);
    const height = ascentLength || Math.abs(Number(item.height) || 0) * (Number(viewport.scale) || 1);
    if (!baselineLength || !height || !Number.isFinite(width + height)) return null;

    const ux = matrix[0] / baselineLength;
    const uy = matrix[1] / baselineLength;
    const vx = matrix[2] / height;
    const vy = matrix[3] / height;
    const x0 = matrix[4], y0 = matrix[5];
    const corners = [
      [x0, y0], [x0 + ux * width, y0 + uy * width],
      [x0 + vx * height, y0 + vy * height],
      [x0 + ux * width + vx * height, y0 + uy * width + vy * height]
    ];
    const xs = corners.map(point => point[0]);
    const ys = corners.map(point => point[1]);
    const bounds = {
      x0: Math.min.apply(null, xs), y0: Math.min.apply(null, ys),
      x1: Math.max.apply(null, xs), y1: Math.max.apply(null, ys)
    };
    if (![bounds.x0, bounds.y0, bounds.x1, bounds.y1].every(Number.isFinite)) return null;
    return {
      text: item.str,
      bounds: bounds,
      direction: item.dir || "ltr",
      font_name: item.fontName || null,
      font_size: height,
      transform: matrix.slice(),
      has_eol: Boolean(item.hasEOL),
      width: width
    };
  }

  async function sha256Hex(bytes) {
    const data = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    if (root.crypto && root.crypto.subtle) {
      const digest = await root.crypto.subtle.digest("SHA-256", data);
      return Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
    }
    throw new Error("A secure SHA-256 implementation is required for stable PDF identities.");
  }

  function uuidFromHex(hex) {
    const value = hex.slice(0, 32);
    return value.slice(0, 8) + "-" + value.slice(8, 12) + "-" +
      value.slice(12, 16) + "-" + value.slice(16, 20) + "-" + value.slice(20);
  }

  const URL_NAMESPACE = new Uint8Array([
    0x6b,0xa7,0xb8,0x11,0x9d,0xad,0x11,0xd1,
    0x80,0xb4,0x00,0xc0,0x4f,0xd4,0x30,0xc8
  ]);

  async function uuid5(name) {
    const nameBytes = new TextEncoder().encode(name);
    const input = new Uint8Array(URL_NAMESPACE.length + nameBytes.length);
    input.set(URL_NAMESPACE, 0);
    input.set(nameBytes, URL_NAMESPACE.length);
    const digest = new Uint8Array(await root.crypto.subtle.digest("SHA-1", input));
    digest[6] = (digest[6] & 0x0f) | 0x50;
    digest[8] = (digest[8] & 0x3f) | 0x80;
    const hex = Array.from(digest.slice(0, 16), b => b.toString(16).padStart(2, "0")).join("");
    return uuidFromHex(hex);
  }

  async function stableObjectId(documentId, pageId, engine, sourceId, fingerprint) {
    const value = [documentId, pageId, engine, sourceId, fingerprint].join("\0");
    return uuidFromHex(await sha256Hex(new TextEncoder().encode(value)));
  }

  async function inspect(pdfBytes, pdfjs) {
    if (!pdfjs || typeof pdfjs.getDocument !== "function") {
      throw new Error("PDF.js must be loaded before inspecting a document.");
    }
    const bytes = pdfBytes instanceof Uint8Array ? pdfBytes : new Uint8Array(pdfBytes);
    if (!bytes.length || bytes[0] !== 0x25 || bytes[1] !== 0x50 ||
        bytes[2] !== 0x44 || bytes[3] !== 0x46) {
      throw new Error("Input does not have a PDF header.");
    }
    const sourceHash = await sha256Hex(bytes);
    const documentId = await uuid5("alfaqi:pdf:sha256:" + sourceHash);
    const loadingTask = pdfjs.getDocument({ data: bytes.slice() });
    const pdf = await loadingTask.promise;
    const pages = [];
    const objects = [];
    try {
      for (let index = 0; index < pdf.numPages; index++) {
        const page = await pdf.getPage(index + 1);
        const viewport = page.getViewport({ scale: 1, rotation: 0 });
        const pageId = await uuid5("alfqi:" + documentId + ":page:" + index);
        const view = Array.isArray(page.view) ? page.view : [0, 0, viewport.width, viewport.height];
        const content = await page.getTextContent({ includeMarkedContent: false, disableNormalization: false });
        let textIndex = 0;
        let imageOps = 0;
        let vectorOps = 0;
        if (typeof page.getOperatorList === "function" && pdfjs.OPS) {
          try {
            const operatorList = await page.getOperatorList();
            const imageNames = ["paintImageXObject", "paintInlineImageXObject", "paintImageMaskXObject", "paintImageXObjectRepeat", "paintImageMaskXObjectGroup"];
            const vectorNames = ["constructPath", "stroke", "closeStroke", "fill", "eoFill", "fillStroke", "eoFillStroke", "closeFillStroke", "closeEOFillStroke"];
            const imageCodes = new Set(imageNames.map(name => pdfjs.OPS[name]).filter(Number.isFinite));
            const vectorCodes = new Set(vectorNames.map(name => pdfjs.OPS[name]).filter(Number.isFinite));
            for (const code of operatorList.fnArray || []) {
              if (imageCodes.has(code)) imageOps++;
              else if (vectorCodes.has(code)) vectorOps++;
            }
          } catch (error) {
            // A failed optional operator inspection must not invalidate text extraction.
          }
        }
        pages.push({
          page_id: pageId, index: index,
          width: Number(viewport.width), height: Number(viewport.height),
          rotation: ((Number(page.rotate) % 360) + 360) % 360,
          crop_box: { x0: 0, y0: 0, x1: Number(viewport.width), y1: Number(viewport.height) },
          metadata: {
            source_engine: "pdfjs", view_box: view.slice(), user_unit: Number(page.userUnit) || 1,
            local_analysis: {
              text_items: content.items.filter(item => item && typeof item.str === "string" && item.str.length > 0).length,
              image_ops: imageOps, vector_ops: vectorOps,
              operator_analysis_available: Boolean(pdfjs.OPS && typeof page.getOperatorList === "function")
            }
          }
        });
        for (let itemIndex = 0; itemIndex < content.items.length; itemIndex++) {
          const item = content.items[itemIndex];
          if (!item || typeof item.str !== "string" || !item.str.length) continue;
          const mapped = transformTextItem(item, viewport, pdfjs.Util);
          if (!mapped || mapped.bounds.x1 <= mapped.bounds.x0 || mapped.bounds.y1 <= mapped.bounds.y0) continue;
          const fingerprint = await sha256Hex(new TextEncoder().encode(
            sourceHash + ":" + index + ":" + itemIndex + ":" + JSON.stringify(mapped)
          ));
          objects.push({
            object_id: await stableObjectId(documentId, pageId, "pdfjs", "page:" + index + "/text:" + itemIndex, fingerprint), page_id: pageId, kind: "text",
            bounds: mapped.bounds,
            source_refs: [{ engine: "pdfjs", source_id: "page:" + index + "/text:" + itemIndex, fingerprint: fingerprint }],
            text: mapped.text, z_order: textIndex++, editable: false, confidence: null,
            metadata: {
              direction: mapped.direction, font_name: mapped.font_name,
              font_size: mapped.font_size, transform: mapped.transform,
              has_eol: mapped.has_eol, source_item_index: itemIndex,
              source_engine: "pdfjs", geometry_quality: "text-run-approximation"
            }
          });
        }
      }
    } finally {
      await pdf.destroy();
    }
    return {
      schema_version: "1.0", document_id: await documentId,
      revision: 0, source_sha256: sourceHash, pages: pages, objects: objects,
      metadata: { import_engine: "pdfjs", import_mode: "read_only_text_layer", page_count: pages.length, object_count: objects.length }
    };
  }

  const api = { inspect: inspect, transformTextItem: transformTextItem, multiply: multiply };
  root.AlFaqiPdfJsAdapter = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
