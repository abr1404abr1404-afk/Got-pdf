import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const report = require("../../engine-inspection-report.js");

function makeSnapshot() {
  const pages = [
    { page_id: "page-1", index: 0, width: 595, height: 842, rotation: 0 },
    { page_id: "page-2", index: 1, width: 842, height: 595, rotation: 90 }
  ];
  const objects = [
    { page_id: "page-1", kind: "text", source_refs: [{ engine: "pymupdf" }, { engine: "pdfjs" }] },
    { page_id: "page-1", kind: "image", source_refs: [{ engine: "pymupdf" }] },
    { page_id: "page-1", kind: "path", source_refs: [{ engine: "pymupdf" }] },
    { page_id: "page-2", kind: "text", source_refs: [{ engine: "pymupdf" }] },
    { page_id: "page-2", kind: "form_field", source_refs: [{ engine: "pymupdf" }] },
    { page_id: "page-2", kind: "link", source_refs: [{ engine: "pymupdf" }] }
  ];
  return {
    document_id: "doc-1",
    source_sha256: "a".repeat(64),
    pages,
    objects,
    metadata: {
      reconciliation: {
        matched_text_objects: 1,
        unmatched_secondary_objects: 2
      }
    }
  };
}

test("summarizes object kinds and page content without making editability claims", () => {
  const summary = report.summarizeInspection(makeSnapshot(), 3);
  assert.equal(summary.pageCount, 2);
  assert.equal(summary.totalObjects, 6);
  assert.equal(summary.counts.text, 2);
  assert.equal(summary.counts.image, 1);
  assert.equal(summary.counts.path, 1);
  assert.equal(summary.counts.form_field, 1);
  assert.equal(summary.counts.link, 1);
  assert.deepEqual(summary.pages.map(page => page.contentType), ["mixed", "native_text"]);
  assert.equal(summary.pages[1].rotation, 90);
  assert.equal(summary.pages[0].matchedTextObjects, 1);
  assert.equal(summary.pages[1].matchedTextObjects, 0);
});

test("reports cross-engine match coverage and unmatched browser text", () => {
  const summary = report.summarizeInspection(makeSnapshot(), 3);
  assert.deepEqual(summary.matching, {
    browserTextObjects: 3,
    matchedTextObjects: 1,
    reportedMatchedTextObjects: 1,
    unmatchedBrowserTextObjects: 2,
    reportedUnmatchedObjects: 2,
    inconsistentCounts: false,
    percent: 33.3
  });
});

test("labels image-only pages as possible scans, not confirmed scans", () => {
  const snapshot = makeSnapshot();
  snapshot.objects = [{ page_id: "page-2", kind: "image", source_refs: [] }];
  snapshot.metadata.reconciliation = { matched_text_objects: 0, unmatched_secondary_objects: 0 };
  const summary = report.summarizeInspection(snapshot, 0);
  assert.equal(summary.pages[0].contentType, "no_detected_content");
  assert.equal(summary.pages[1].contentType, "possible_scan");
  assert.equal(report.CONTENT_LABELS.possible_scan, "صور فقط — قد تكون صفحات ممسوحة");
  assert.equal(summary.matching.percent, null);
});

test("uses local operator preflight for smart routing without claiming editability", () => {
  const snapshot = makeSnapshot();
  snapshot.objects = [{ page_id: "page-1", kind: "text", source_refs: [{ engine: "pdfjs" }] }];
  snapshot.pages[0].metadata = { local_analysis: { image_ops: 2, vector_ops: 1 } };
  snapshot.pages[1].metadata = { local_analysis: { image_ops: 0, vector_ops: 0 } };
  snapshot.metadata = { analysis_mode: "local_only", reconciliation: { matched_text_objects: 1, unmatched_secondary_objects: 0 } };
  const summary = report.summarizeInspection(snapshot, 1);
  assert.equal(summary.pages[0].contentType, "mixed");
  assert.equal(summary.pages[1].contentType, "no_detected_content");
  assert.equal(summary.pages[0].counts.image, 2);
  assert.equal(summary.pages[0].counts.path, 1);
  assert.equal(summary.matching.percent, null);
  assert.equal(summary.matching.unmatchedBrowserTextObjects, 1);
});

test("handles unrecognized object kinds and malformed optional counts safely", () => {
  const snapshot = makeSnapshot();
  snapshot.objects.push({ page_id: "page-1", kind: "future_object", source_refs: [] });
  snapshot.metadata.reconciliation.matched_text_objects = -5;
  snapshot.metadata.reconciliation.unmatched_secondary_objects = "invalid";
  const summary = report.summarizeInspection(snapshot, "invalid");
  assert.equal(summary.counts.unknown, 1);
  assert.equal(summary.matching.matchedTextObjects, 1);
  assert.equal(summary.matching.browserTextObjects, 1);
});

test("rejects a missing or malformed snapshot", () => {
  assert.throws(() => report.summarizeInspection(null, 0), /snapshot is required/i);
  assert.throws(() => report.summarizeInspection({ pages: [] }, 0), /snapshot is required/i);
});

test("does not mislabel vector-only pages or image-plus-vector pages as blank scans", () => {
  const snapshot = makeSnapshot();
  snapshot.objects = [
    { page_id: "page-1", kind: "path", source_refs: [] },
    { page_id: "page-2", kind: "image", source_refs: [] },
    { page_id: "page-2", kind: "path", source_refs: [] }
  ];
  snapshot.metadata.reconciliation = { matched_text_objects: 0, unmatched_secondary_objects: 0 };
  const summary = report.summarizeInspection(snapshot, 0);
  assert.equal(summary.pages[0].contentType, "graphics_only");
  assert.equal(summary.pages[1].contentType, "graphics_only");
});


test("caps inconsistent server match counts and exposes an integrity warning", () => {
  const snapshot = makeSnapshot();
  snapshot.metadata.reconciliation = {
    matched_text_objects: 9,
    unmatched_secondary_objects: 1
  };
  const summary = report.summarizeInspection(snapshot, 3);
  assert.equal(summary.matching.matchedTextObjects, 3);
  assert.equal(summary.matching.reportedMatchedTextObjects, 9);
  assert.equal(summary.matching.percent, 100);
  assert.equal(summary.matching.inconsistentCounts, true);
  assert.equal(summary.matching.unmatchedBrowserTextObjects, 0);
});

test("flags internally inconsistent reconciliation totals even when percentage is bounded", () => {
  const snapshot = makeSnapshot();
  snapshot.metadata.reconciliation = {
    matched_text_objects: 1,
    unmatched_secondary_objects: 5
  };
  const summary = report.summarizeInspection(snapshot, 3);
  assert.equal(summary.matching.percent, 33.3);
  assert.equal(summary.matching.inconsistentCounts, true);
});
