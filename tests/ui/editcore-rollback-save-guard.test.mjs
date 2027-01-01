import assert from "node:assert/strict";
import { test } from "node:test";
import { PdfEngine } from "../../vendor/bentopdf-editcore/editcore/core.js";

function makeEngine(module) {
  const engine = new PdfEngine(module);
  engine.session = 7;
  engine.doc = 11;
  engine.page = 0;
  engine._pageDirty = false;
  return engine;
}

test("session rollback save guard fails closed without falling back to legacy save", () => {
  const calls = [];
  const heap = new Uint32Array(4);
  const module = {
    HEAPU32: heap,
    _malloc: () => 4,
    _free: () => {},
    _ec_save_document_for_session: (session, flags, sizePtr) => {
      calls.push(["session-save", session, flags]);
      heap[sizePtr >> 2] = 0;
      return 0;
    },
    _ec_save_document: () => {
      calls.push(["legacy-save"]);
      throw new Error("legacy save must not bypass the rollback guard");
    },
  };
  const engine = makeEngine(module);

  assert.equal(engine.save(), null);
  assert.deepEqual(calls, [["session-save", 7, 2]]);
});

test("document rollback taint is forgotten before the PDF document handle is closed", () => {
  const calls = [];
  const module = {
    _ec_session_destroy: (session) => calls.push(["session-destroy", session]),
    _ec_document_forget_rollback_failure: (doc) => calls.push(["forget-taint", doc]),
    _FPDF_CloseDocument: (doc) => calls.push(["document-close", doc]),
    _free: () => {},
  };
  const engine = makeEngine(module);

  engine.close();

  assert.deepEqual(calls, [
    ["session-destroy", 7],
    ["forget-taint", 11],
    ["document-close", 11],
  ]);
  assert.equal(engine.doc, 0);
  assert.equal(engine.session, 0);
});
