import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { execFileSync } from "node:child_process";

const root = process.cwd();
const html = fs.readFileSync(path.join(root, "index.html"), "utf8");

const failures = [];
let inlineScripts = 0;

const inspectionReportPath = path.join(root, "engine-inspection-report.js");
try {
  const inspectionReport = fs.readFileSync(inspectionReportPath, "utf8");
  new vm.Script(inspectionReport, { filename: "engine-inspection-report.js" });
  for (const feature of ["summarizeInspection", "matchedTextObjects", "unmatchedBrowserTextObjects", "possible_scan"]) {
    if (!inspectionReport.includes(feature)) failures.push("Cross-engine inspection report logic is incomplete: " + feature);
  }
} catch (error) {
  failures.push("Cross-engine inspection report module is missing or invalid: " + error.message);
}
const hybridToolbarPath = path.join(root, "experience-toolbar.js");
try {
  const hybridToolbar = fs.readFileSync(hybridToolbarPath, "utf8");
  new vm.Script(hybridToolbar, { filename: "experience-toolbar.js" });
  for (const feature of ['hybrid-tabs', 'hybrid-panel-', 'aria-selected', 'ArrowLeft', 'ArrowRight', 'Alt+Shift+', '"ملف"', '"تحرير"', '"عرض"', '"الصفحات"', '"التعليقات"', '"تحويل وتصدير"', '"أدوات ذكية"']) {
    if (!hybridToolbar.includes(feature)) failures.push("Hybrid toolbar navigation is missing: " + feature);
  }
  if (!html.includes('src="./experience-toolbar.js"')) failures.push("Hybrid toolbar script is not loaded by the application.");
} catch (error) {
  failures.push("Hybrid toolbar script is missing or invalid: " + error.message);
}


// Validate the optional browser-local PaddleOCR adapter without enabling it by default.
const paddleOcrPath = path.join(root, "paddleocr-browser.js");
try {
  const paddleOcr = fs.readFileSync(paddleOcrPath, "utf8");
  new vm.Script(paddleOcr, { filename: "paddleocr-browser.js" });
  for (const feature of ["ppu-paddle-ocr@6.7.1/web/index.js", "V5_ARABIC_MOBILE_MODEL", "V5_EN_MOBILE_MODEL", "V6_TINY_MODEL", "window.GotPdfPaddleOCR"]) {
    if (!paddleOcr.includes(feature)) failures.push("Browser PaddleOCR adapter is missing: " + feature);
  }
  if (!html.includes('src="./paddleocr-browser.js"')) failures.push("Browser PaddleOCR adapter is not loaded.");
  if (!html.includes('type="importmap"') || !html.includes("onnxruntime-web@1.29.0") || !html.includes("ppu-ocv@4.0.1")) failures.push("Browser PaddleOCR import map is incomplete.");
  for (const feature of ['id="oce"', 'aria-label="محرك OCR"', 'value="auto"', 'value="tesseract"', 'value="paddle"', 'PaddleOCR المحلي (تجريبي)']) {
    if (!html.includes(feature)) failures.push("Optional OCR engine selector is missing: " + feature);
  }
  if (!html.includes('requestedEngine==="paddle"') || !html.includes('window.__ALFALQI_LAST_OCR_ENGINE_ERROR')) failures.push("PaddleOCR opt-in/fallback handling is incomplete.");
} catch (error) {
  failures.push("Browser PaddleOCR adapter is missing or invalid: " + error.message);
}

// Validate viewer navigation and thumbnail reordering contracts.
try {
  const viewerPath = path.join(root, "viewer-upgrade.js");
  const viewerScript = fs.readFileSync(viewerPath, "utf8");
  new vm.Script(viewerScript, { filename: "viewer-upgrade.js" });
  for (const feature of ["dock-fit", "dock-custom", "fitMode", "customZoom", "AlfalqiViewer"]) {
    if (!viewerScript.includes(feature)) failures.push("Viewer navigation is missing: " + feature);
  }
  for (const feature of ["window.AlfalqiViewer", "fitPage", "setViewerZoom", "getZoomPercent", "thumb-reorder", "dragstart", "dataset.pageKey"]) {
    if (!html.includes(feature)) failures.push("Viewer fit/thumbnail reorder support is missing: " + feature);
  }
} catch (error) {
  failures.push("Viewer navigation script is missing or invalid: " + error.message);
}

// Confirm that local scripts and stylesheets referenced by the deployed entry point exist.
const resourcePattern = /<(script|link)\b([^>]*?)>/gi;
for (const match of html.matchAll(resourcePattern)) {
  const tag = match[1].toLowerCase();
  const attrs = match[2];
  const rel = (attrs.match(/\brel\s*=\s*["']([^"']+)["']/i) || [])[1] || "";
  const attr = tag === "script" ? "src" :
    rel.toLowerCase().split(/\s+/).includes("stylesheet") ? "href" : null;
  if (!attr) continue;
  const value = (attrs.match(new RegExp("\\b" + attr + "\\s*=\\s*[\"']([^\"']+)[\"']", "i")) || [])[1];
  if (!value || /^(https?:)?\/\//i.test(value) || value.startsWith("data:")) continue;
  const localPath = path.resolve(root, decodeURIComponent(value.split(/[?#]/, 1)[0]));
  if (!localPath.startsWith(root + path.sep) && localPath !== root) {
    failures.push("Blocked local resource path: " + value);
  } else if (!fs.existsSync(localPath)) {
    failures.push("Missing local resource: " + value);
  }
}

// Parse inline scripts without executing browser code.
const scriptPattern = /<script\b([^>]*)>([\s\S]*?)<\/script\s*>/gi;
for (const match of html.matchAll(scriptPattern)) {
  const code = match[2].trim();
  if (!code) continue;
  if (/\btype\s*=\s*["']importmap["']/i.test(match[1])) {
    try { JSON.parse(code); } catch (error) { failures.push("Invalid browser import map: " + error.message); }
    continue;
  }
  inlineScripts += 1;
  try {
    new vm.Script(code, { filename: "index.html:inline-script-" + inlineScripts });
  } catch (error) {
    failures.push("Inline script " + inlineScripts + ": " + error.stack);
  }
}

for (const feature of ['id="smartEditPdf"', 'تعديل ذكي', 'AlFaqiPdfJsAdapter.inspect(doc.bytes,pdfjsLib)', 'AlFaqiEngineInspectionReport.summarizeInspection', 'analysis_mode:"local_only"', 'window.GotPdfLocalOCR.recognizePdfPage', 'doc.engineInspection=result', 'doc.enginePagePlans=', 'doc.engineParagraphPlans=', 'paragraph_routes:report.paragraphPlans', 'تحليل الفقرات ومساراتها الأولية', 'const needsRender=localPages.some', 'showEngineInspectionReport(engineInspectionReports())', 'downloadEngineInspectionReport(currentEngineInspectionReports)', 'تنزيل التقرير JSON', 'local_analysis', 'لن يتم رفع الملف إلى أي خادم']) {
  if (!html.includes(feature)) failures.push("Unified smart PDF edit analysis action is missing: " + feature);
}
for (const retiredChoice of ['id="inspectEngines"', 'id="openNativePdfEditor"', 'id="openOverlayPreview"', 'id="viewEngineReport"']) {
  if (html.includes(retiredChoice)) failures.push("The main toolbar should not expose competing editor choices: " + retiredChoice);
}

for (const id of ["main", "file", "fn", "info", "toast", "fcam", "camfinish", "camclear", "cammode", "cammodewrap", "smartEditPdf"]) {
  if (!html.includes('id="' + id + '"') && !html.includes("id='" + id + "'")) {
    failures.push("Required application element is missing: #" + id);
  }
}

// Regression guards for Arabic poster OCR and RTL PDF text rasterization.
if (!html.includes("const maxLineHeight=Math.max(110,pageHeight*.22)")) {
  failures.push("OCR must retain large poster headline candidates.");
}
if (!html.includes("o.c>=10") || !html.includes('g.direction=rtl(l)?"rtl":"ltr"')) {
  failures.push("OCR confidence retention or explicit RTL canvas measurement is missing.");
}
if (html.includes('text=text.normalize("NFKC")') || !html.includes('text=text.normalize("NFC")')) {
  failures.push("Arabic PDF text extraction must avoid compatibility normalization that can alter glyph sequences.");
}
if (!html.includes('(l.text||"").trim().replace(/\\s+/g," ")')) {
  failures.push("Backend OCR text whitespace normalization is missing.");
}

for (const feature of ["loadOpenCV", "detectScanCorners", "getPerspectiveTransform", "warpPerspective", "scan-crop-overlay", "reviewScannedPages", "rotateScanImage", "scan-review-overlay"]) {
  if (!html.includes(feature)) failures.push("Smart scanner implementation is missing: " + feature);
}

for (const feature of ["openOcrReview", "ocrReviewText", "ocrReviewSave", "ocrReviewDownload", "مراجعة النص"]) {
  if (!html.includes(feature)) failures.push("OCR text review feature is missing: " + feature);
}

for (const feature of ["ocrReviewPrev", "ocrReviewNext", "ocrReviewCounter", "ocrReviewAllCopy", "ocrReviewAllDownload", "allOcrReviewText", "ocrReviewMove"]) {
  if (!html.includes(feature)) failures.push("Multi-page OCR review feature is missing: " + feature);
}

for (const feature of ['id="exportDocx"', 'id="exportXlsx"', '/api/export/docx', '/api/export/xlsx', 'لن يُرسل ملف PDF الأصلي']) {
  if (!html.includes(feature)) failures.push("Word/Excel export actions are missing: " + feature);
}

for (const feature of ['id="pdfSearchBtn"', 'id="pdfSearchInput"', 'runPdfSearch()', 'getTextContent()', 'لا يرسل ملفاتك إلى الخادم']) {
  if (!html.includes(feature)) failures.push("Local PDF text search is missing: " + feature);
}

for (const feature of ['id="secureRedactPdf"', '/api/pdf/workflow/session/', '/redact', 'regions', 'تطبيق الحجب النهائي', 'لن يتغير الملف الأصلي']) {
  if (!html.includes(feature)) failures.push("Permanent PDF redaction UI is missing: " + feature);
}

for (const feature of ["ocrReviewSaveCurrent()", "v:2", "ocr:Array.isArray(p.ocr)", "tables:Array.isArray(p.tables)", "searchablePdf", "/api/pdf/workflow/session/", "/searchable", "ocr_data", "editAssistStyleNotice", "مرشح كتابة يدوية", "مرشح خط زخرفي", "سيتم إرسال نسخة PDF الحالية"]) {
  if (!html.includes(feature)) failures.push("OCR project persistence is missing: " + feature);
}

for (const feature of ["dsUploadResumable", "uploadType=resumable", "Content-Range", "dsSha256", "alfalqiSha256", "dsFindExisting", "dsGetPublicPermission", "X-Upload-Content-Length"]) {
  if (!html.includes(feature)) failures.push("Google Drive reliability feature is missing: " + feature);
}

for (const feature of ["fontWarmupPromise", "document.fonts.load", "الفلقي PDF ١٢٣ ٠٤٥ abc 123"]) {
  if (!html.includes(feature)) failures.push("Offline font warm-up is missing: " + feature);
}

for (const feature of ['rel="manifest"', 'apple-mobile-web-app-capable', 'pwaInstall', 'serviceWorker.register("./sw.js"', 'beforeinstallprompt']) {
  if (!html.includes(feature)) failures.push("PWA install support is missing: " + feature);
}

for (const feature of ['id="pwaInstallHelp"', 'pwaHelpClose', 'تحميل التطبيق', 'role="dialog"', 'إضافة إلى الشاشة الرئيسية']) {
  if (!html.includes(feature)) failures.push("Accessible PWA install instructions are missing: " + feature);
}
const installButtonAt = html.indexOf('id="pwaInstall"');
const toolbarAt = html.indexOf('<div class="hr2">');
if (installButtonAt < 0 || (toolbarAt >= 0 && installButtonAt > toolbarAt)) {
  failures.push("PWA install action must be placed in the primary header, outside the editing toolbar.");
}

for (const feature of ['id="dshare" class="hb share-action"', 'مشاركة PDF', 'aria-label="مشاركة ملف PDF"', 'showToolHint.h=setTimeout(()=>{h.classList.remove("on");h.textContent=""},1800)', 'toast.h=setTimeout(()=>{t.style.display="none";t.textContent=""},2000)']) {
  if (!html.includes(feature)) failures.push("PDF sharing styling or two-second tool hints are missing: " + feature);
}

for (const feature of [
  'id="pdfVersionModal"',
  'id="pdfVersionSnapshot"',
  'id="pdfVersionAutoToggle"',
  'indexedDB.open("alfalqi-pdf-versions",1)',
  'requestPdfHistoryConsent()',
  'restorePdfVersion(id)',
  'downloadPdfVersion(id)',
  'تنزيل نسخة احتياطية',
  'size>limit',
  'keep=rows.slice(0,4)',
  'لن تُرفع هذه النسخ إلى الخادم'
]) {
  if (!html.includes(feature)) failures.push("Local PDF version history is missing: " + feature);
}
for (const feature of [
  'id="pdfVersionCompare"',
  'id="pdfVersionCompareStatus"',
  'id="pdfVersionCompareResult"',
  'compareSelectedPdfVersions()',
  'selectedPdfCompareIds',
  'sharedScale=Math.min(1,Math.sqrt(1500000/',
  'pdfCompareLineDifference(a.lines,b.lines)',
  'pdfCompareThumbnail(a,box)',
  'معاينة منطقة الاختلاف',
  'استعادة النسخة الأولى',
  'استعادة النسخة الثانية',
  'المقارنة المرئية محدودة إلى 30 صفحة'
]) {
  if (!html.includes(feature)) failures.push("Local PDF version comparison is missing or incomplete: " + feature);
}
const compareStart = html.indexOf("async function compareSelectedPdfVersions()");
const compareEnd = html.indexOf('async function downloadPdfVersion', compareStart);
if (compareStart < 0 || compareEnd < 0) {
  failures.push("Local PDF comparison implementation is missing.");
} else {
  const compareCode = html.slice(compareStart, compareEnd);
  if (compareCode.includes("fetch(") || compareCode.includes("XMLHttpRequest")) {
    failures.push("Local PDF version comparison must not upload the saved PDFs.");
  }
  if (!compareCode.includes("pdfjsLib.getDocument") || !compareCode.includes("pdfVersionDB.all()")) {
    failures.push("Local PDF comparison must read saved versions from IndexedDB with PDF.js.");
  }
}
const versionModalAt = html.indexOf('<div id="pdfVersionModal"');
const nextModalAt = html.indexOf('<div id="pdfObjectInspector"', versionModalAt);
if (versionModalAt < 0 || nextModalAt < 0) {
  failures.push("PDF version history dialog is missing or misplaced.");
} else {
  const modalMarkup = html.slice(versionModalAt, nextModalAt);
  const openDivs = (modalMarkup.match(/<div\b/gi) || []).length;
  const closeDivs = (modalMarkup.match(/<\/div\s*>/gi) || []).length;
  if (openDivs !== closeDivs) failures.push("PDF version history dialog has unbalanced div elements.");
}

for (const feature of ['id="ann" type="button" title="يفتح لوحة مستقلة للرموز والعلامات والقلم، ثم اختر الأداة المطلوبة"', 'id="annToolsClose"', 'id="toolHint"', 'role="toolbar" aria-label="لوحة الرموز والعلامات والقلم"', 'body.ann-tools-open #anp{display:flex}', 'const menuHelp=new Map(MENU.map', 'showToolHint(description)', 'id="ack"', 'id="axx"', 'id="aci"', 'id="acif"', 'id="asq"', 'id="asqf"', 'id="pdfAutoFill"', 'id="pdfFillModal"', 'id="aw"', 'id="awv"', 'id="pdfFillImportBtn"', 'id="pdfFillTemplateBtn"', "function annNode", "drawEllipse", "field.setText", "pdfFieldAutocomplete", "JSON.parse(await file.text())"]) {
  if (!html.includes(feature)) failures.push("PDF answer marks, drawing tools, or form autofill are missing: " + feature);
}

// OCR cleanup must survive the full PDF export path; never silently downgrade an image patch to a flat fill.
const pdfBuildStart = html.indexOf("async function buildPdf(list)");
const pdfBuildEnd = html.indexOf("const apiBase=()", pdfBuildStart);
if (pdfBuildStart < 0 || pdfBuildEnd < 0) {
  failures.push("PDF export builder is missing.");
} else {
  const pdfBuildCode = html.slice(pdfBuildStart, pdfBuildEnd);
  const cleanupImageAt = pdfBuildCode.indexOf("out.embedPng(Uint8Array.from(atob(encoded)");
  const cleanupDrawAt = pdfBuildCode.indexOf("cp.drawImage(ie", cleanupImageAt);
  const textDrawCandidates = [pdfBuildCode.indexOf("const im=await textPng(o.t,o)", cleanupDrawAt), pdfBuildCode.indexOf("const im=Array.isArray(o.runs)", cleanupDrawAt)].filter((at) => at >= 0);
  const textDrawAt = textDrawCandidates.length ? Math.min(...textDrawCandidates) : -1;
  if (cleanupImageAt < 0 || cleanupDrawAt < cleanupImageAt) {
    failures.push("Approved OCR cleanup image must be embedded and drawn into the exported PDF.");
  }
  if (pdfBuildCode.indexOf("cp.drawRectangle({x:c.x*w") < 0) {
    failures.push("Solid-color cleanup covers must remain supported in PDF export.");
  }
  if (cleanupDrawAt < 0 || textDrawAt < cleanupDrawAt) {
    failures.push("OCR cleanup cover must be drawn before replacement text in the exported PDF.");
  }
  if (!pdfBuildCode.includes("أُوقف التصدير لتجنب استبدالها بتعبئة لونية")) {
    failures.push("Failed cleanup-image embedding must stop export instead of silently losing image detail.");
  }
}
// Rich text overlays must retain safe per-run styles through editing and PDF export.
for (const feature of [
  "function richRunsHtml(runs)",
  "function richRunsFromEditor(root,base)",
  "function richTextPng(runs,o)",
  "const applyInlineStyle=(property,value)=>{",
  "const saveRichRuns=()=>{o.runs=richRunsFromEditor(t,o)",
  "o.runs=richRunsFromEditor(t,o)",
  "Array.isArray(o.runs)&&o.runs.length?richRunsHtml(o.runs)",
  "Array.isArray(o.runs)&&o.runs.length?await richTextPng(o.runs,o):await textPng(o.t,o)",
  "esc=text.replace(/&/g",
  "css.push(\"font-weight:700\")",
  "const previousRuns=Array.isArray(o.runs)?JSON.parse(JSON.stringify(o.runs)):null",
  "o.runs=previousRuns;if(Array.isArray(previousRuns))t.innerHTML=richRunsHtml(previousRuns)"
]) {
  if (!html.includes(feature)) failures.push("Rich text overlay editing/export contract is missing: " + feature);
}
// Other explicitly server-backed tools still need their configured service URL; OCR itself is local-only.
if (!html.includes('window.ALFALQI_API_BASE||"https://got-pdf.onrender.com"')) {
  failures.push("Server-dependent optional tools must have a working default service URL.");
}
if (!html.includes('if(keep.length&&!editing)document.getElementById("edt").click()')) {
  failures.push("Successful OCR must activate text-line editing automatically.");
}
if (!html.includes("قد تقل دقته في الخطوط الزخرفية")) {
  failures.push("Local OCR must disclose that decorative scripts may be less accurate.");
}
for (const feature of ["previewOcrCleanup", "image/text-cleanup/preview", "cleanupPreviousCover", "التراجع عن إزالة الحبر", "cleanupApplied"]) {
  if (!html.includes(feature)) failures.push("OCR cleanup preview/apply/undo workflow is incomplete: " + feature);
}

for (const feature of ["pdfToDocxLayout", "pdfImageAnalyze", "pdfImageManager", "/api/pdf/unlock", "/api/convert/pdf-to-docx", "/api/pdf/images/list", "/api/pdf/workflow/session/", "/images", "openedPdfBytes"]) {
  if (!html.includes(feature)) failures.push("PDF password, layout conversion, or image editing UI is missing: " + feature);
}

for (const feature of ['scheduleAutosave', 'indexedDB.open(DB_NAME,1)', 'جلسة محفوظة تلقائيًا', 'لن تُرسل الملفات إلى أي خادم', 'MAX_BYTES=80*1024*1024', 'autosaveStatus']) {
  if (!html.includes(feature)) failures.push("Local autosave and recovery is missing: " + feature);
}

for (const feature of ["MAX_PROJECT_FILE_BYTES", "MAX_PROJECT_DECODED_BYTES", "decodeProjectBase64", "data.docs.length>20", "data.pages.length>1000", "PDF-", "p.i<1", "بقي الملف المفتوح كما هو"]) {
  if (!html.includes(feature)) failures.push("AFQ project import protection is missing: " + feature);
}

const manifestPath = path.join(root, "manifest.webmanifest");
try {
  const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
  if (manifest.start_url !== "./" || manifest.scope !== "./" || manifest.display !== "standalone") {
    failures.push("PWA manifest has an unexpected start URL, scope, or display mode.");
  }
  for (const icon of manifest.icons || []) {
    const iconPath = path.resolve(root, icon.src);
    if (!iconPath.startsWith(root + path.sep) || !fs.existsSync(iconPath)) {
      failures.push("PWA manifest icon is missing or outside the project: " + icon.src);
      continue;
    }
    const bytes = fs.readFileSync(iconPath);
    const png = bytes.length >= 24 && bytes.subarray(0, 8).equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]));
    const width = png ? bytes.readUInt32BE(16) : 0;
    const height = png ? bytes.readUInt32BE(20) : 0;
    if (icon.type === "image/png" && (!png || (icon.sizes !== "any" && icon.sizes !== width + "x" + height))) {
      failures.push("PWA icon is not a valid PNG with the declared dimensions: " + icon.src);
    }
  }
} catch (error) {
  failures.push("PWA manifest is missing or invalid JSON: " + error.message);
}

try {
  const sw = fs.readFileSync(path.join(root, "sw.js"), "utf8");
  new vm.Script(sw, { filename: "sw.js" });
  if (!sw.includes("/api") || !sw.includes("alfalqi-pdf-") || !sw.includes("request.method !== \"GET\"")) {
    failures.push("Service worker must exclude API requests and use a versioned cache namespace.");
  }
} catch (error) {
  failures.push("Service worker is missing or has invalid syntax: " + error.message);
}



if (!html.includes('src="./overlay-geometry.js"')) failures.push("Overlay geometry helper is not loaded by the editor.");
for (const feature of ["rotateText(-15)", "rotateBy(15)", "pdfDrawOrigin", "rotate:degrees(placement.rotation)"]) {
  if (!html.includes(feature)) failures.push("Added-object rotation and PDF export integration is missing: " + feature);
}

if (!html.includes("canPlaceOnPage(pg)") ||
    !html.includes("rotatedPageOverlayIndexes(list)") ||
    !html.includes("أعدها إلى وضع 0° قبل إدراج الصور أو التوقيعات") ||
    !html.includes("أعدها إلى وضع 0° قبل إدراج الباركود") ||
    !html.includes("أعدها إلى وضع 0° قبل تشغيل OCR") ||
    !html.includes("أعدها إلى وضع 0° قبل تكرار النص") ||
    !html.includes("تخطّيت OCR الجماعي")) {
  failures.push("Rotated source pages must block unsupported overlays and unsafe PDF export.");
}
if (!html.includes("ann-tools-head")) failures.push("Annotation panel must keep its close control in a dedicated header.");

if (!html.includes("function setAnnotationPanelOpen") || !html.includes('menu.classList.toggle("on",open)')) failures.push("Menu panels must toggle open and closed from their trigger buttons.");
if (!html.includes("return true;") || !html.includes("return false;") || !html.includes("restored!==true")) failures.push("Project recovery must verify successful project import before reporting success.");


// Regression tests: the editor toolbar must stay attached to its text inside the PDF page.
const dockStart = html.indexOf("function dock(el,tb){");
const dockEnd = html.indexOf("\nconst redock=", dockStart);
if (dockStart < 0 || dockEnd < 0) {
  failures.push("Text/image edit toolbar docking function is missing.");
} else {
  const dockCode = html.slice(dockStart, dockEnd);
  const makeDockCase = (wrapSize, elementPos, toolbarSize) => {
    const wrap = { clientWidth: wrapSize.width, clientHeight: wrapSize.height };
    const el = {
      closest: selector => selector === ".wrap" ? wrap : null,
      offsetLeft: elementPos.left, offsetTop: elementPos.top,
      offsetWidth: elementPos.width, offsetHeight: elementPos.height,
      getBoundingClientRect: () => ({left:elementPos.left,top:elementPos.top,width:elementPos.width,height:elementPos.height,right:elementPos.left+elementPos.width,bottom:elementPos.top+elementPos.height})
    };
    const tb = { style: {}, getBoundingClientRect: () => ({left:0,top:0}) };
    Object.defineProperties(tb, {
      offsetWidth: { get() { return Math.min(toolbarSize.width, parseFloat(tb.style.maxWidth) || toolbarSize.width); } },
      offsetHeight: { get() { return Math.min(toolbarSize.height, parseFloat(tb.style.maxHeight) || toolbarSize.height); } }
    });
    const context = { Math, el, tb, window: { visualViewport: null }, innerWidth: 390, innerHeight: 844 };
    vm.runInNewContext(dockCode + "\ndock(el,tb);", context);
    return { left: parseFloat(tb.style.left), top: parseFloat(tb.style.top),
      position: tb.style.position, maxWidth: parseFloat(tb.style.maxWidth),
      maxHeight: parseFloat(tb.style.maxHeight), width: tb.offsetWidth, height: tb.offsetHeight };
  };
  const cases = [
    { name: "normal page", wrap: {width: 600,height: 900}, text: {left: 180,top: 300,width: 220,height: 32}, toolbar: {width: 340,height: 80}, above: true },
    { name: "text near page top", wrap: {width: 600,height: 900}, text: {left: 120,top: 30,width: 180,height: 30}, toolbar: {width: 300,height: 70}, above: false },
    { name: "text near page bottom", wrap: {width: 600,height: 900}, text: {left: 120,top: 850,width: 180,height: 30}, toolbar: {width: 300,height: 70}, above: true },
    { name: "narrow zoomed page", wrap: {width: 220,height: 400}, text: {left: 80,top: 350,width: 100,height: 28}, toolbar: {width: 330,height: 260}, above: true }
  ];
  for (const item of cases) {
    const pos = makeDockCase(item.wrap, item.text, item.toolbar);
    if (pos.position !== "fixed" || !Number.isFinite(pos.left) || !Number.isFinite(pos.top) ||
        pos.left < 7.5 || pos.top < 7.5 ||
        pos.left+pos.width > 382.5 || pos.top+pos.height > 836.5) {
      failures.push("Edit toolbar is hidden outside the mobile viewport for " + item.name + ": " + JSON.stringify(pos));
    }
    if (pos.width > 374.5 || pos.height > 828.5) {
      failures.push("Edit toolbar exceeds the available viewport for " + item.name + ".");
    }
  }
}
// Keep the real PDFium/EditCore text editor reachable from the main UI.
const nativeEditorPath = path.join(root, "edit-pdf-text.html");
try {
  const nativeEditor = fs.readFileSync(nativeEditorPath, "utf8");
  const editorAssets = [
    "pdf-editor-engine.js",
    "vendor/bentopdf-editcore/editcore/app.js",
    "vendor/bentopdf-editcore/editcore/core.js",
    "vendor/bentopdf-editcore/editcore/engine-loader.js",
    "vendor/bentopdf-editcore/editcore/edit-pdf-text.css"
  ];
  for (const asset of editorAssets) {
    if (!fs.existsSync(path.join(root, asset))) failures.push("Native PDF editor asset is missing: " + asset);
  }
  const engineBoundary = fs.readFileSync(path.join(root, "pdf-editor-engine.js"), "utf8");
  try {
    execFileSync(process.execPath, ["--input-type=module", "--check"], { input: engineBoundary, stdio: ["pipe", "pipe", "pipe"] });
  } catch (error) {
    failures.push("Alfalqi PDF editor engine boundary has invalid module syntax: " + (error.stderr?.toString() || error.message));
  }
  const moduleScript = nativeEditor.match(/<script type="module">([\s\S]*?)<\/script>/i);
  if (!moduleScript) {
    failures.push("Alfalqi PDF editor entry module is missing.");
  } else {
    const executableModule = moduleScript[1].replace(/^\s*import\s+[^;]+;\s*$/gm, "");
    try {
      new vm.Script(executableModule, { filename: "edit-pdf-text.html:inline-module" });
    } catch (error) {
      failures.push("Alfalqi PDF editor entry module has invalid syntax: " + error.message);
    }
  }
  for (const feature of [
    'id="pdf-source"', 'id="text-editor-app"', 'id="save"',
    'import { openFile, engineReady, setOnSaved } from "./pdf-editor-engine.js";',
    'await engineReady', 'await openFile(file)', 'editor-local-status',
    'لا يتم رفع المستند', 'محرك التحرير ومصادره',
    'دعم العربية واتجاه RTL'
  ]) {
    if (!nativeEditor.includes(feature)) failures.push("Native PDF text editor entry is incomplete: " + feature);
  }
  if (nativeEditor.includes("\\n.engine-disclosure") || !nativeEditor.includes("\n.engine-disclosure")) {
    failures.push("Native editor disclosure styles must start on a real CSS line, not a literal escaped newline.");
  }
  if (!engineBoundary.includes('from "./vendor/bentopdf-editcore/editcore/app.js"')) {
    failures.push("The Alfalqi editor engine boundary must expose the current isolated engine implementation.");
  }
  if (/workflow-consent|openWorkflowSession|syncWorkflowExport|\/commit-client/.test(nativeEditor)) {
    failures.push("The standalone native editor must not upload PDFs or create backend workflow sessions.");
  }
  if (!html.includes('id="smartEditPdf"') || html.includes('href="./edit-pdf-text.html"')) {
    failures.push("The main toolbar must route editing through the unified smart editor action, not expose a separate engine.");
  }
} catch (error) {
  failures.push("Native PDF text editor entry is missing or invalid: " + error.stack);
}

// Validate the standalone Alfalqi overlay-preview page without executing browser code.
const overlayPagePath = path.join(root, "pdf-overlay-editor.html");
try {
  const overlayPage = fs.readFileSync(overlayPagePath, "utf8");
  const overlayScriptPattern = /<script\b([^>]*)>([\s\S]*?)<\/script\s*>/gi;
  let overlayInlineScripts = 0;
  for (const match of overlayPage.matchAll(overlayScriptPattern)) {
    if (!match[2].trim()) continue;
    overlayInlineScripts += 1;
    new vm.Script(match[2], { filename: "pdf-overlay-editor.html:inline-script-" + overlayInlineScripts });
  }
  for (const feature of [
    'id="upload-consent"', 'if (!$("upload-consent").checked)',
    '/api/pdf/document/inspect', '/api/pdf/document/overlay-preview',
    'origin: "alfalqi_user"', 'writes_pdf_bytes !== false',
    'imported_objects_included !== false', 'selectedFile.size > 10 * 1024 * 1024', 'pdfDocument.numPages > 5', 'النصوص الأصلية المستوردة للقراءة فقط',
    'لم يتغير PDF ولم يُنشأ ملف محفوظ'
  ]) {
    if (!overlayPage.includes(feature)) failures.push("Overlay preview safety/integration contract is missing: " + feature);
  }
  if (/vendor\/bentopdf-editcore|editcore\/app\.js|pdf\/(?:save|export)/i.test(overlayPage)) {
    failures.push("Overlay preview page must not load EditCore or expose a PDF writer.");
  }
  const overlayResourcePattern = /<(script|link)\b([^>]*?)>/gi;
  for (const match of overlayPage.matchAll(overlayResourcePattern)) {
    const tag = match[1].toLowerCase();
    const attrs = match[2];
    const rel = (attrs.match(/\brel\s*=\s*["']([^"']+)["']/i) || [])[1] || "";
    const attr = tag === "script" ? "src" :
      rel.toLowerCase().split(/\s+/).includes("stylesheet") ? "href" : null;
    if (!attr) continue;
    const value = (attrs.match(new RegExp("\\b" + attr + "\\s*=\\s*[\"']([^\"']+)[\"']", "i")) || [])[1];
    if (!value || /^(https?:)?\/\//i.test(value) || value.startsWith("data:")) continue;
    const localPath = path.resolve(root, decodeURIComponent(value.split(/[?#]/, 1)[0]));
    if (!localPath.startsWith(root + path.sep) || !fs.existsSync(localPath)) {
      failures.push("Overlay preview page references a missing or blocked local resource: " + value);
    }
  }
} catch (error) {
  failures.push("Overlay preview page is missing or invalid: " + error.stack);
}

if (failures.length) {
  console.error("Frontend checks failed:");
  for (const failure of failures) console.error("- " + failure);
  process.exit(1);
}

for (const feature of [
  "var pdfObjectWorkflow=null;",
  "async function commitPdfBytesToWorkflow(base,bytes,operation,fileName,adoptOutput=true)",
  'commitPdfBytesToWorkflow(base,bytes,"browser_overlay_export",safeName()+".pdf",false)',
  "page.ov=[];", "page.img=[];", "page.an=[];",
  "HU.length=0;", "HR.length=0;",
  "applyPdfWorkflowHistory(action)",
  "workflow_session=",
  "function hasPendingBrowserOverlayChanges",
  "assertBrowserOverlayCheckpoint()",
  "assertBrowserOverlayCheckpoint(true)",
  "hasPendingBrowserOverlayChanges(false,idx)",
  "اضغط «حفظ» أولًا",
  "documentPages.length!==pdf.numPages",
  "pages=Array.from({length:pdf.numPages}",
  "if(files&&files.length&&pdfObjectWorkflow)",
  "جلسة الملف المشتركة النشطة مرتبطة بملف واحد",
  "const unresolved=ocrPages.filter",
  "أبقينا صورها كما هي دون اختلاق نص"
]) {
  if (!html.includes(feature)) failures.push("Shared PDF workflow integration is incomplete: " + feature);
}

console.log("Frontend checks passed: " + inlineScripts + " inline scripts parsed; local assets resolved.");