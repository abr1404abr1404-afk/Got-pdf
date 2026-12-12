(() => {
  "use strict";

  const API = () => String(window.ALFALQI_API_BASE || "").trim().replace(/\/$/, "");
  const $ = (id) => document.getElementById(id);

  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function openPanel() {
    let modal = $("renderToolsModal");
    if (!modal) {
      modal = el("section", undefined, "render-tools-modal");
      modal.id = "renderToolsModal";
      modal.setAttribute("role", "dialog");
      modal.setAttribute("aria-modal", "true");
      modal.setAttribute("aria-labelledby", "renderToolsTitle");
      const card = el("div", undefined, "render-tools-card");
      const header = el("div", undefined, "render-tools-header");
      const title = el("h2", "خادم Render وأدوات تحرير PDF", "");
      title.id = "renderToolsTitle";
      header.append(title);
      const close = el("button", "إغلاق", "render-tools-close");
      close.type = "button";
      close.addEventListener("click", () => modal.classList.remove("on"));
      header.append(close);
      const intro = el("p", "لوحة اتصال مباشرة بخادم الفلقي. فحص الحالة لا يرفع ملفك ولا يرسل محتوى المستند.", "render-tools-intro");
      const status = el("div", "لم يتم فحص الخادم بعد.", "render-tools-status");
      status.id = "renderToolsStatus";
      status.setAttribute("role", "status");
      status.setAttribute("aria-live", "polite");
      const details = el("div", undefined, "render-tools-details");
      details.id = "renderToolsDetails";
      const actions = el("div", undefined, "render-tools-actions");
      const check = el("button", "فحص اتصال Render", "primary");
      check.type = "button";
      check.addEventListener("click", checkHealth);
      const editor = el("a", "فتح محرر الملف الحالي", "render-tools-link");
      editor.href = "./edit-pdf-text.html";
      editor.addEventListener("click", (event) => {
        const openCurrent = window.openAlFaqiNativeEditorForCurrentDocument;
        if (typeof openCurrent !== "function") return;
        event.preventDefault();
        modal.classList.remove("on");
        openCurrent();
      });
      const docs = el("a", "واجهة API والتوثيق", "render-tools-link");
      docs.href = (API() || "https://got-pdf.onrender.com") + "/docs";
      docs.target = "_blank";
      docs.rel = "noopener";
      actions.append(check, editor, docs);
      const note = el("p", "ملاحظة: Render Free قد يبطئ أو يوقف الخدمة مؤقتًا عند الخمول. فشل OCR أو انتهاء المهلة لا يعني أن ملفك تالف؛ جرّب المعالجة المحلية أو أعد المحاولة لاحقًا.", "render-tools-note");
      card.append(header, intro, status, details, actions, note);
      modal.append(card);
      modal.addEventListener("click", (event) => {
        if (event.target === modal) modal.classList.remove("on");
      });
      document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") modal.classList.remove("on");
      });
      document.body.append(modal);
    }
    modal.classList.add("on");
    if (!$("renderToolsStatus").dataset.checked) checkHealth();
  }

  async function checkHealth() {
    const status = $("renderToolsStatus");
    const details = $("renderToolsDetails");
    const button = $("renderToolsModal")?.querySelector("button.primary");
    const base = API();
    details.replaceChildren();
    if (!base) {
      status.textContent = "عنوان Render غير مضبوط في config.js.";
      status.dataset.state = "warning";
      return;
    }
    if (button) button.disabled = true;
    status.textContent = "جارٍ الاتصال بخادم Render… قد يستغرق إيقاظ الخدمة المجانية بعض الوقت.";
    status.dataset.state = "pending";
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 35000);
    try {
      const response = await fetch(base + "/api/health", {
        method: "GET",
        headers: { Accept: "application/json" },
        cache: "no-store",
        signal: controller.signal
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || data.ok !== true) {
        throw new Error(data.detail || ("استجاب الخادم برمز " + response.status));
      }
      status.textContent = "متصل — " + String(data.service || "خادم الفلقي") + " · وضع التشغيل: " + String(data.mode || "غير محدد");
      status.dataset.state = "success";
      status.dataset.checked = "1";
      const imageOcr = data.capabilities?.["ocr.image"] || {};
      const imageEngines = imageOcr.engines || {};
      const languages = Array.isArray(data.tesseract_languages)
        ? data.tesseract_languages
        : Array.isArray(imageOcr.languages) ? imageOcr.languages : [];
      const tesseractAvailable = imageEngines.tesseract === true || languages.length > 0;
      const paddleStatus = data.paddleocr_verified === true
        ? "اجتاز التحقق المعلن"
        : data.paddleocr_enabled
          ? "مفعّل لكن الجودة غير معتمدة"
          : data.paddleocr_configured
            ? "مهيأ ولم يُتحقق منه"
            : "غير مفعّل";
      const fields = [
        ["محرك OCR الأساسي", tesseractAvailable ? "Tesseract متاح" : "غير متاح حسب فحص الخادم"],
        ["لغات OCR", languages.length ? languages.join("، ") : "لم يعلن الخادم اللغات"],
        ["PaddleOCR", paddleStatus],
        ["OCR عربي", data.arabic_ocr_ready ? "متاح حسب قائمة اللغات" : "غير متاح حسب قائمة اللغات"],
        ["تحويل PDF إلى Word", data.pdf_to_docx_available ? "متاح حسب التثبيت" : "غير متاح"],
        ["PDF قابل للبحث", data.searchable_pdf_available ? "متاح" : "غير معلن"],
        ["الحجب الآمن", data.secure_redaction_available ? "متاح" : "غير معلن"],
        ["تعديل صور PDF", data.pdf_image_edit_available ? "متاح" : "غير معلن"],
        ["الحد الأقصى للرفع", Number.isFinite(data.max_upload_mb) ? data.max_upload_mb + " MB" : "غير محدد"],
        ["الحد الأقصى لصفحات PDF", Number.isFinite(data.max_pdf_pages) ? String(data.max_pdf_pages) : "غير محدد"],
        ["تحويل Office إلى PDF", data.office_conversion_available ? "مهيأ؛ الاتصال الفعلي غير مؤكد" : "غير مهيأ"]
      ];
      fields.forEach(([label, value]) => {
        const row = el("div", undefined, "render-tools-row");
        row.append(el("strong", label), el("span", value));
        details.append(row);
      });
      if (data.paddleocr_verified === false) {
        details.append(el("p", "لم يتم تفعيل PaddleOCR تلقائيًا لأن التحقق من جودة المحرك على الخدمة الحية غير مكتمل. سيظل المحرك الأساسي كما هو حتى يجتاز اختبارات الدقة.", "render-tools-note"));
      }
    } catch (error) {
      status.textContent = error.name === "AbortError"
        ? "انتهت مهلة الاتصال. قد تكون خدمة Render نائمة أو بطيئة؛ أعد الفحص بعد قليل."
        : "تعذّر الاتصال: " + (error.message || "خطأ شبكة");
      status.dataset.state = "error";
      status.dataset.checked = "";
    } finally {
      clearTimeout(timeout);
      if (button) button.disabled = false;
    }
  }

  function init() {
    if (!$("renderToolsStyles")) {
      const style = el("style");
      style.id = "renderToolsStyles";
      style.textContent = `
        .render-tools-launch{margin:6px;padding:10px 14px;border-radius:10px;background:var(--acc,#0f766e);color:#fff}
        .render-tools-diagnostics{margin:6px;padding:10px 14px;border:1px solid var(--line,#cbd5e1);border-radius:10px;background:var(--bg,#eef2f7);color:var(--ink,#172033)}
        .render-tools-modal{position:fixed;inset:0;z-index:1000;display:none;align-items:center;justify-content:center;padding:16px;background:#07111dcc}
        .render-tools-modal.on{display:flex}
        .render-tools-card{width:min(100%,560px);max-height:88vh;overflow:auto;padding:18px;border:1px solid var(--line,#cbd5e1);border-radius:18px;background:var(--panel,#fff);color:var(--ink,#172033);box-shadow:0 20px 60px #0005}
        .render-tools-header,.render-tools-actions,.render-tools-row{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
        .render-tools-header h2{margin:0;font-size:1.15rem}
        .render-tools-close,.render-tools-actions button,.render-tools-link{border:1px solid var(--line,#cbd5e1);border-radius:9px;padding:9px 12px;background:var(--bg,#eef2f7);color:var(--ink,#172033);font:inherit;text-decoration:none;cursor:pointer}
        .render-tools-actions .primary{background:var(--acc,#0f766e);color:#fff;border-color:var(--acc,#0f766e)}
        .render-tools-actions button:disabled{opacity:.55}
        .render-tools-intro,.render-tools-note{line-height:1.8;color:var(--mut,#667085);font-size:.9rem}
        .render-tools-status{padding:12px;border-radius:10px;background:var(--bg,#eef2f7);line-height:1.7}
        .render-tools-status[data-state="success"]{border-inline-start:4px solid #16a34a}
        .render-tools-status[data-state="error"],.render-tools-status[data-state="warning"]{border-inline-start:4px solid #d97706}
        .render-tools-details{display:grid;gap:7px;margin-top:12px}
        .render-tools-row{padding:9px 10px;border:1px solid var(--line,#cbd5e1);border-radius:9px;font-size:.9rem}
        .render-tools-row span{color:var(--mut,#667085)}
        @media(max-width:560px){.render-tools-actions>*{width:100%;text-align:center}}
      `;
      document.head.append(style);
    }
    if ($("renderToolsButton")) return;
    const panel = document.getElementById("hybrid-panel-smart");
    if (!panel) return;

    // Editing is the primary action: open the already-loaded local PDF directly.
    // Keep service diagnostics available as a separate, optional action.
    const button = el("button", "تحرير الملف الحالي", "render-tools-launch");
    button.id = "renderToolsButton";
    button.type = "button";
    button.addEventListener("click", () => {
      const openCurrent = window.openAlFaqiNativeEditorForCurrentDocument;
      if (typeof openCurrent !== "function") {
        const status = $("renderToolsStatus");
        if (status) status.textContent = "تعذر الوصول إلى الملف المفتوح. أعد فتح المستند ثم حاول مجددًا.";
        return;
      }
      openCurrent();
    });

    const diagnostics = el("button", "حالة الخادم (اختياري)", "render-tools-diagnostics");
    diagnostics.id = "renderToolsDiagnosticsButton";
    diagnostics.type = "button";
    diagnostics.addEventListener("click", openPanel);
    panel.append(button, diagnostics);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => setTimeout(init, 0), { once: true });
  } else {
    setTimeout(init, 0);
  }
  document.addEventListener("DOMContentLoaded", () => {
    const observer = new MutationObserver(() => {
      if (!$("renderToolsButton")) init();
      if ($("renderToolsButton")) observer.disconnect();
    });
    observer.observe(document.body, { childList: true, subtree: true });
  }, { once: true });
})();
