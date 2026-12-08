(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  // Keep the canonical save flow from index.html; do not override window.saveFile here.

  const main = $("main");
  if (!main) return;
  const dock = document.createElement("nav");
  dock.className = "pdf-viewer-dock";
  dock.setAttribute("aria-label", "التنقل في صفحات ملف PDF");
  dock.innerHTML = `
    <button type="button" class="dock-btn" data-action="prev" aria-label="الصفحة السابقة" title="الصفحة السابقة">‹</button>
    <label class="dock-page"><span>صفحة</span><input type="number" min="1" value="1" aria-label="رقم الصفحة"><span class="dock-total">/ 1</span></label>
    <button type="button" class="dock-btn" data-action="next" aria-label="الصفحة التالية" title="الصفحة التالية">›</button>
    <span class="dock-sep"></span>
    <button type="button" class="dock-btn" data-action="minus" aria-label="تصغير" title="تصغير">−</button>
    <span class="dock-zoom">100%</span>
    <button type="button" class="dock-btn" data-action="plus" aria-label="تكبير" title="تكبير">+</button>
    <select class="dock-fit" aria-label="وضع عرض الصفحة" title="خيارات ملاءمة العرض"><option value="width">ملاءمة العرض</option><option value="page">ملاءمة الصفحة</option><option value="actual">الحجم الفعلي</option><option value="custom">تكبير مخصص</option></select><input class="dock-custom" type="number" min="40" max="300" step="10" value="100" aria-label="نسبة التكبير المخصصة" hidden>`;
  document.body.append(dock);
  const pageInput = dock.querySelector("input");
  const total = dock.querySelector(".dock-total");
  const zoomLabel = dock.querySelector(".dock-zoom");
  const fitMode = dock.querySelector(".dock-fit");
  const customZoom = dock.querySelector(".dock-custom");
  let activePage = 1, observer = null, cardsObserver = null;

  function cards() { return [...main.querySelectorAll(".card")]; }
  function goToPage(value) {
    const list = cards();
    const n = Math.max(1, Math.min(list.length || 1, Number(value) || 1));
    const card = list[n - 1];
    if (card) {
      activePage = n;
      card.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
      update();
    }
  }
  function update() {
    const list = cards();
    total.textContent = "/ " + (list.length || 1);
    pageInput.max = String(Math.max(1, list.length));
    pageInput.value = String(Math.min(activePage, Math.max(1, list.length)));
    pageInput.disabled = !list.length;
    dock.querySelector('[data-action="prev"]').disabled = !list.length || activePage <= 1;
    dock.querySelector('[data-action="next"]').disabled = !list.length || activePage >= list.length;
    const zoom = $("zv");
    if (zoom) zoomLabel.textContent = zoom.textContent;
    dock.classList.toggle("has-document", list.length > 0);
  }
  function watchCards() {
    if (observer) observer.disconnect();
    if (cardsObserver) cardsObserver.disconnect();
    const list = cards();
    update();
    if (!("IntersectionObserver" in window) || !list.length) return;
    observer = new IntersectionObserver(entries => {
      const visible = entries.filter(entry => entry.isIntersecting)
        .sort((a,b) => b.intersectionRatio - a.intersectionRatio)[0];
      if (visible) {
        const n = list.indexOf(visible.target) + 1;
        if (n > 0) { activePage = n; update(); }
      }
    }, { root: null, threshold: [0.15, 0.35, 0.6] });
    list.forEach(card => observer.observe(card));
  }
  dock.addEventListener("click", event => {
    const button = event.target.closest("button[data-action]");
    if (!button) return;
    const action = button.dataset.action;
    if (action === "prev") goToPage(activePage - 1);
    if (action === "next") goToPage(activePage + 1);
    if (action === "minus") $("zo")?.click();
    if (action === "plus") $("zi")?.click();
    if (action === "fit") $("zv")?.click();
  });
  pageInput.addEventListener("change", () => goToPage(pageInput.value));
  pageInput.addEventListener("keydown", event => {
    if (event.key === "Enter") { goToPage(pageInput.value); pageInput.blur(); }
  });
  fitMode.addEventListener("change", () => {
    const viewer = window.AlfalqiViewer;
    if (!viewer) { toast("خيارات العرض غير جاهزة بعد."); return; }
    customZoom.hidden = fitMode.value !== "custom";
    if (fitMode.value === "width") viewer.fitWidth();
    else if (fitMode.value === "page") viewer.fitPage();
    else if (fitMode.value === "actual") viewer.actualSize();
    else { customZoom.value = String(viewer.getZoomPercent()); customZoom.focus(); customZoom.select(); }
  });
  customZoom.addEventListener("change", () => {
    const value = Math.max(40, Math.min(300, Number(customZoom.value) || 100));
    customZoom.value = String(value);
    window.AlfalqiViewer?.setZoomPercent(value);
  });
  customZoom.addEventListener("keydown", event => {
    if (event.key === "Enter") { customZoom.dispatchEvent(new Event("change")); customZoom.blur(); }
  });
  if ("MutationObserver" in window) {
    cardsObserver = new MutationObserver(records => {
      const pageStructureChanged = records.some(record =>
        [...record.addedNodes, ...record.removedNodes].some(node =>
          node.nodeType === 1 && (node.matches(".card") || node.querySelector(".card"))
        )
      );
      if (!pageStructureChanged) return;
      activePage = Math.min(activePage, Math.max(1, cards().length));
      watchCards();
    });
    // PDF page cards can be inserted below a wrapper by the renderer.
    // Observe descendants so the navigation dock becomes available reliably.
    cardsObserver.observe(main, { childList: true, subtree: true });
  }
  window.addEventListener("resize", update, { passive: true });
  watchCards();
  update();
})();