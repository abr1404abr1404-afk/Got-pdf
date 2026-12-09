/* User-facing summary helpers for cross-engine PDF inspection.
 * Pure reporting logic only: no PDF reads, writes, or mutation.
 */
(function (root) {
  "use strict";

  const KNOWN_KINDS = new Set([
    "text", "image", "path", "annotation", "form_field", "widget", "link", "group"
  ]);

  const KIND_LABELS = Object.freeze({
    text: "مقاطع النص",
    image: "الصور",
    path: "العناصر المتجهية",
    annotation: "التعليقات",
    form_field: "حقول النماذج",
    widget: "عناصر النماذج",
    link: "الروابط",
    group: "المجموعات",
    unknown: "عناصر أخرى"
  });

  const CONTENT_LABELS = Object.freeze({
    mixed: "نصوص وصور",
    native_text: "نص قابل للاستخراج",
    possible_scan: "صور فقط — قد تكون صفحات ممسوحة",
    graphics_only: "رسومات أو صور دون نص",
    annotations_only: "تعليقات أو نماذج أو روابط",
    no_detected_content: "لم تُكتشف عناصر"
  });

  function nonNegativeInteger(value, fallback) {
    const number = Number(value);
    return Number.isSafeInteger(number) && number >= 0 ? number : fallback;
  }

  function countMap() {
    return {
      text: 0, image: 0, path: 0, annotation: 0,
      form_field: 0, widget: 0, link: 0, group: 0, unknown: 0
    };
  }

  function summarizeInspection(snapshot, browserTextObjectCount) {
    if (!snapshot || typeof snapshot !== "object" ||
        !Array.isArray(snapshot.pages) || !Array.isArray(snapshot.objects)) {
      throw new TypeError("A reconciled document snapshot is required.");
    }

    const metadata = snapshot.metadata && typeof snapshot.metadata === "object"
      ? snapshot.metadata : {};
    const reconciliation = metadata.reconciliation &&
      typeof metadata.reconciliation === "object" ? metadata.reconciliation : {};
    const counts = countMap();
    const pageCounts = snapshot.pages.map((page, index) => ({
      pageNumber: Number.isInteger(page && page.index) ? page.index + 1 : index + 1,
      pageId: page && typeof page.page_id === "string" ? page.page_id : "",
      width: Number(page && page.width) || 0,
      height: Number(page && page.height) || 0,
      rotation: Number(page && page.rotation) || 0,
      counts: countMap(),
      matchedTextObjects: 0
    }));
    const pageIndexById = new Map(pageCounts.map((page, index) => [page.pageId, index]));
    let matchedTextObjects = 0;
    let totalObjects = 0;

    for (const item of snapshot.objects) {
      if (!item || typeof item !== "object") continue;
      const rawKind = typeof item.kind === "string" ? item.kind : "unknown";
      const kind = KNOWN_KINDS.has(rawKind) ? rawKind : "unknown";
      counts[kind] += 1;
      totalObjects += 1;
      const pageIndex = pageIndexById.get(item.page_id);
      if (pageIndex !== undefined) pageCounts[pageIndex].counts[kind] += 1;
      if (kind === "text" && Array.isArray(item.source_refs) &&
          item.source_refs.some(ref => ref && ref.engine === "pdfjs")) {
        matchedTextObjects += 1;
        if (pageIndex !== undefined) pageCounts[pageIndex].matchedTextObjects += 1;
      }
    }

    const localOnly = metadata.analysis_mode === "local_only" ||
      metadata.analysis_mode === "local_only_upload_declined";
    // Local preflight is not a cross-engine reconciliation. Ignore any stale
    // server reconciliation counts and report every browser text object as unmatched.
    const reportedMatched = localOnly ? 0 : nonNegativeInteger(
      reconciliation.matched_text_objects, matchedTextObjects
    );
    const unmatched = localOnly ? 0 : nonNegativeInteger(
      reconciliation.unmatched_secondary_objects, 0
    );
    const inferredBrowserCount = reportedMatched + unmatched;
    const browserCount = nonNegativeInteger(browserTextObjectCount, inferredBrowserCount);
    // Never let inconsistent server counts produce a misleading percentage
    // above 100%. Preserve the raw count and flag the discrepancy for audit.
    const matched = localOnly ? 0 : Math.min(reportedMatched, browserCount);
    const matchPercent = !localOnly && browserCount > 0
      ? Math.round((matched / browserCount) * 1000) / 10
      : null;

    if (metadata.analysis_mode === "local_only" || metadata.analysis_mode === "local_only_upload_declined") {
      for (let index = 0; index < pageCounts.length; index += 1) {
        const local = snapshot.pages[index] && snapshot.pages[index].metadata &&
          snapshot.pages[index].metadata.local_analysis;
        if (!local) continue;
        // Local PDF.js operator counts are estimates for routing, not editable-object proof.
        pageCounts[index].counts.image = Math.max(pageCounts[index].counts.image,
          nonNegativeInteger(local.image_ops, 0));
        pageCounts[index].counts.path = Math.max(pageCounts[index].counts.path,
          nonNegativeInteger(local.vector_ops, 0));
      }
    }

    for (const page of pageCounts) {
      const text = page.counts.text;
      const images = page.counts.image;
      const paths = page.counts.path;
      const other = page.counts.annotation + page.counts.form_field +
        page.counts.widget + page.counts.link + page.counts.group + page.counts.unknown;
      page.contentType = text > 0 && (images > 0 || paths > 0) ? "mixed"
        : text > 0 ? "native_text"
        : images > 0 && paths === 0 && other === 0 ? "possible_scan"
        : images > 0 || paths > 0 ? "graphics_only"
        : other > 0 ? "annotations_only"
        : "no_detected_content";
    }

    return {
      documentId: typeof snapshot.document_id === "string" ? snapshot.document_id : "",
      sourceSha256: typeof snapshot.source_sha256 === "string" ? snapshot.source_sha256 : "",
      pageCount: pageCounts.length,
      totalObjects,
      counts,
      matching: {
        browserTextObjects: browserCount,
        matchedTextObjects: matched,
        reportedMatchedTextObjects: reportedMatched,
        unmatchedBrowserTextObjects: Math.max(0, browserCount - matched),
        reportedUnmatchedObjects: unmatched,
        inconsistentCounts: reportedMatched > browserCount ||
          reportedMatched + unmatched !== browserCount,
        percent: matchPercent
      },
      pages: pageCounts
    };
  }

  const api = { summarizeInspection, KIND_LABELS, CONTENT_LABELS };
  root.AlFaqiEngineInspectionReport = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
