(() => {
  "use strict";
  const init = () => {
    const toolbar = document.querySelector("header .hr2");
    if (!toolbar || toolbar.dataset.hybridReady === "1") return;
    toolbar.dataset.hybridReady = "1";

    const groups = [
      { id: "file", label: "ملف", icon: '<path d="M4 4h10l6 6v10H4z"/><path d="M14 4v6h6M8 15h8M8 18h5"/>', shortcut: "Alt+Shift+1", ids: ["ud","rd","dshare","save","smartEditPdf","file","fimg","fcam","camfinish","camclear","cammodewrap","imgfit","info"] },
      { id: "edit", label: "تحرير", icon: '<path d="m4 16-.8 4.8L8 20l11-11-4-4z"/><path d="m13.5 6.5 4 4M4 4h6"/>', shortcut: "Alt+Shift+2", ids: ["txt","edt","img","sig"] },
      { id: "view", label: "عرض", icon: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>', shortcut: "Alt+Shift+3", ids: ["zo","zv","zi","thumbs"] },
      { id: "pages", label: "الصفحات", icon: '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8 8h8M8 12h8M8 16h5"/>', shortcut: "Alt+Shift+4", ids: ["pn","spl","mrg"] },
      { id: "comments", label: "التعليقات", icon: '<path d="M20 11.5a7.5 7.5 0 0 1-7.5 7.5H5l-2 2v-9.5A7.5 7.5 0 0 1 10.5 4H12"/>', shortcut: "Alt+Shift+5", ids: ["ann","bcb"] },
      { id: "export", label: "تحويل وتصدير", icon: '<path d="M12 3v12m0 0 4-4m-4 4-4-4"/><path d="M4 17v3h16v-3"/>', shortcut: "Alt+Shift+6", ids: ["compress","tls"] },
      { id: "smart", label: "أدوات ذكية", icon: '<path d="m12 3 1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="m19 16 .8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z"/>', shortcut: "Alt+Shift+7", ids: ["ocb","ai","pdfSearchBtn","pdfAutoFill"] }
    ];
    const idOf = el => el.id || el.querySelector?.("input[id],select[id]")?.id || "";
    const flat = [];
    [...toolbar.children].forEach(node => {
      if (node.classList.contains("grp")) flat.push(...node.children);
      else flat.push(node);
    });
    const byId = new Map(flat.map(el => [idOf(el), el]).filter(([id]) => id));
    const used = new Set();
    const nav = document.createElement("div");
    nav.className = "hybrid-tabs";
    nav.setAttribute("role", "tablist");
    nav.setAttribute("aria-label", "أقسام أدوات الفلقي");
    const panels = document.createElement("div");
    panels.className = "hybrid-panels";
    const tabButtons = [];

    groups.forEach((group, index) => {
      const tab = document.createElement("button");
      tab.type = "button";
      tab.className = "hybrid-tab";
      tab.id = "hybrid-tab-" + group.id;
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-controls", "hybrid-panel-" + group.id);
      tab.setAttribute("aria-selected", index === 0 ? "true" : "false");
      tab.setAttribute("aria-keyshortcuts", group.shortcut);
      tab.title = group.label + " (" + group.shortcut + ")";
      tab.tabIndex = index === 0 ? 0 : -1;
      tab.innerHTML = '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">' + group.icon + '</svg><span>' + group.label + '</span>';
      nav.append(tab);
      tabButtons.push(tab);

      const panel = document.createElement("div");
      panel.className = "hybrid-panel";
      panel.id = "hybrid-panel-" + group.id;
      panel.setAttribute("role", "tabpanel");
      panel.setAttribute("aria-labelledby", tab.id);
      panel.tabIndex = 0;
      panel.hidden = index !== 0;
      group.ids.forEach(id => {
        const el = byId.get(id);
        if (el && !used.has(el)) {
          panel.append(el);
          used.add(el);
        }
      });
      panels.append(panel);
      tab.addEventListener("click", () => activate(index, true));
    });

    // Keep every existing control reachable, even if a later feature adds a new button.
    const overflow = flat.filter(el => !used.has(el));
    if (overflow.length) {
      const panel = panels.querySelector("#hybrid-panel-smart");
      overflow.forEach(el => panel.append(el));
    }
    toolbar.replaceChildren(nav, panels);

    function activate(index, focusPanel) {
      const safeIndex = Math.max(0, Math.min(groups.length - 1, index));
      tabButtons.forEach((tab, i) => {
        const active = i === safeIndex;
        tab.setAttribute("aria-selected", String(active));
        tab.tabIndex = active ? 0 : -1;
      });
      [...panels.children].forEach((panel, i) => { panel.hidden = i !== safeIndex; });
      if (focusPanel) tabButtons[safeIndex].focus();
      nav.dataset.active = groups[safeIndex].id;
    }
    nav.addEventListener("keydown", event => {
      if (!["ArrowLeft","ArrowRight","Home","End"].includes(event.key)) return;
      event.preventDefault();
      const current = tabButtons.findIndex(tab => tab.getAttribute("aria-selected") === "true");
      const next = event.key === "Home" ? 0 : event.key === "End" ? groups.length - 1 :
        (current + (event.key === "ArrowLeft" ? 1 : -1) + groups.length) % groups.length;
      activate(next, true);
    });

    const isTyping = target => target && (target.isContentEditable || /INPUT|SELECT|TEXTAREA/.test(target.tagName));
    document.addEventListener("keydown", event => {
      if (event.defaultPrevented || isTyping(event.target)) return;
      if (event.altKey && event.shiftKey && /^[1-7]$/.test(event.key)) {
        event.preventDefault();
        activate(Number(event.key) - 1, true);
        return;
      }
      if (!(event.ctrlKey || event.metaKey)) return;
      const key = event.key.toLowerCase();
      if (key === "o" && $("file")) {
        event.preventDefault();
        $("file").click();
      } else if (key === "s" && event.shiftKey && $("dshare") && !$("dshare").disabled) {
        event.preventDefault();
        $("dshare").click();
      } else if (key === "s" && !event.shiftKey && $("save") && !$("save").disabled) {
        event.preventDefault();
        $("save").click();
      }
    });
  };
  const $ = id => document.getElementById(id);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, { once: true });
  else init();
})();