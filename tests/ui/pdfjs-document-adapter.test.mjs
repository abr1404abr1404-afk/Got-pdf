import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { createHash } from "node:crypto";
const require = createRequire(import.meta.url);
const adapter = require("../../pdfjs-document-adapter.js");

function uuid5Url(name) {
  const namespace = Buffer.from("6ba7b8119dad11d180b400c04fd430c8", "hex");
  const digest = createHash("sha1").update(Buffer.concat([namespace, Buffer.from(name)])).digest();
  digest[6] = (digest[6] & 0x0f) | 0x50;
  digest[8] = (digest[8] & 0x3f) | 0x80;
  const hex = digest.subarray(0, 16).toString("hex");
  return hex.slice(0, 8) + "-" + hex.slice(8, 12) + "-" +
    hex.slice(12, 16) + "-" + hex.slice(16, 20) + "-" + hex.slice(20);
}

test("maps PDF.js text matrices into unrotated CropBox top-left points", () => {
  const mapped = adapter.transformTextItem(
    { str: "مرحبا", transform: [12, 0, 0, 12, 30, 100], width: 40, dir: "rtl", fontName: "F1", hasEOL: true },
    { transform: [1, 0, 0, -1, -10, 320], scale: 1 },
    null
  );
  assert.deepEqual(mapped.bounds, { x0: 20, y0: 208, x1: 60, y1: 220 });
  assert.equal(mapped.direction, "rtl");
  assert.equal(mapped.font_name, "F1");
  assert.equal(mapped.has_eol, true);
  assert.deepEqual(mapped.transform, [12, 0, 0, -12, 20, 220]);
});

test("multiplies affine matrices in PDF.js order", () => {
  assert.deepEqual(
    adapter.multiply([1, 0, 0, -1, -10, 320], [12, 0, 0, 12, 30, 100]),
    [12, 0, 0, -12, 20, 220]
  );
});

test("inspects a PDF into read-only canonical text objects without mutating bytes", async () => {
  const bytes = new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x2d, 0x31]);
  const original = bytes.slice();
  let destroyed = false;
  const page = {
    view: [10, 20, 210, 320],
    rotate: 90,
    userUnit: 1,
    getViewport: ({ scale, rotation }) => {
      assert.equal(scale, 1);
      assert.equal(rotation, 0);
      return { width: 200, height: 300, scale: 1, transform: [1, 0, 0, -1, -10, 320] };
    },
    getTextContent: async () => ({
      items: [{ str: "مرحبا", transform: [12, 0, 0, 12, 30, 100], width: 40, dir: "rtl", fontName: "F1", hasEOL: true }]
    }),
    getOperatorList: async () => ({ fnArray: [1, 2, 3] })
  };
  const pdfjs = {
    OPS: { paintImageXObject: 1, constructPath: 2, stroke: 3 },
    getDocument: ({ data }) => {
      assert.notEqual(data, bytes);
      return { promise: Promise.resolve({
        numPages: 1,
        getPage: async () => page,
        destroy: async () => { destroyed = true; }
      }) };
    }
  };
  const snapshot = await adapter.inspect(bytes, pdfjs);
  assert.equal(snapshot.schema_version, "1.0");
  const sourceHash = createHash("sha256").update(original).digest("hex");
  const expectedDocumentId = uuid5Url("alfaqi:pdf:sha256:" + sourceHash);
  assert.equal(snapshot.document_id, expectedDocumentId);
  assert.equal(snapshot.pages[0].page_id, uuid5Url("alfqi:" + expectedDocumentId + ":page:0"));
  assert.equal(snapshot.pages.length, 1);
  assert.deepEqual(snapshot.pages[0].crop_box, { x0: 0, y0: 0, x1: 200, y1: 300 });
  assert.equal(snapshot.pages[0].rotation, 90);
  assert.deepEqual(snapshot.pages[0].metadata.local_analysis, {
    text_items: 1, image_ops: 1, vector_ops: 2, operator_analysis_available: true
  });
  assert.equal(snapshot.objects.length, 1);
  assert.equal(snapshot.objects[0].text, "مرحبا");
  assert.equal(snapshot.objects[0].editable, false);
  assert.equal(snapshot.objects[0].source_refs[0].engine, "pdfjs");
  assert.deepEqual(snapshot.objects[0].bounds, { x0: 20, y0: 208, x1: 60, y1: 220 });
  assert.match(snapshot.source_sha256, /^[a-f0-9]{64}$/);
  assert.deepEqual(bytes, original);
  assert.equal(destroyed, true);
});

test("rejects non-PDF input and missing PDF.js", async () => {
  await assert.rejects(adapter.inspect(new Uint8Array([1, 2, 3]), {}), /PDF.js must be loaded/);
  await assert.rejects(adapter.inspect(new Uint8Array([1, 2, 3]), { getDocument() {} }), /PDF header/);
});


test("keeps PDF.js canonical text bounds independent of display rotation and CropBox origin", async () => {
  const bytes = new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x2d, 0x31]);
  const expectedBounds = { x0: 30, y0: 138, x1: 70, y1: 150 };

  for (const rotation of [0, 90, 180, 270]) {
    const page = {
      view: [50, 100, 250, 400],
      rotate: rotation,
      userUnit: 1,
      getViewport: ({ scale, rotation: requestedRotation }) => {
        assert.equal(scale, 1);
        // Canonical snapshots deliberately use unrotated page space.
        assert.equal(requestedRotation, 0);
        return {
          width: 200, height: 300, scale: 1,
          transform: [1, 0, 0, -1, -50, 400]
        };
      },
      getTextContent: async () => ({
        items: [{
          str: "coordinate",
          transform: [12, 0, 0, 12, 80, 250],
          width: 40, dir: "ltr", fontName: "F1", hasEOL: false
        }]
      })
    };
    const pdfjs = {
      getDocument: () => ({
        promise: Promise.resolve({
          numPages: 1,
          getPage: async () => page,
          destroy: async () => {}
        })
      })
    };

    const snapshot = await adapter.inspect(bytes, pdfjs);
    assert.equal(snapshot.pages[0].rotation, rotation);
    assert.deepEqual(snapshot.pages[0].crop_box, {
      x0: 0, y0: 0, x1: 200, y1: 300
    });
    assert.deepEqual(snapshot.objects[0].bounds, expectedBounds);
  }
});
