(() => {
  "use strict";

  const STORAGE_KEY = "jarvis_collapsed_panels_v1";
  const INTERACTIVE_SELECTOR =
    "button, a, input, select, textarea, label, summary, [role='button']";

  function loadState() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      const parsed = raw ? JSON.parse(raw) : {};
      return parsed && typeof parsed === "object" ? parsed : {};
    } catch (_) {
      return {};
    }
  }

  function saveState(state) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch (_) {
      // Ignore storage quota or private-mode restrictions
    }
  }

  let state = loadState();
  const registry = new Map();

  function createToggleButton(collapsed) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "j-collapse-btn";
    btn.setAttribute("aria-expanded", collapsed ? "false" : "true");
    btn.title = collapsed ? "Apri sezione" : "Riduci sezione";
    btn.innerHTML =
      `<span class="j-collapse-label">${collapsed ? "Apri" : "Chiudi"}</span>` +
      `<span class="j-chevron" aria-hidden="true">▾</span>`;
    return btn;
  }

  function updateToggleButton(btn, collapsed) {
    if (!btn) return;
    btn.setAttribute("aria-expanded", collapsed ? "false" : "true");
    btn.title = collapsed ? "Apri sezione" : "Riduci sezione";
    const lbl = btn.querySelector(".j-collapse-label");
    if (lbl) lbl.textContent = collapsed ? "Apri" : "Chiudi";
  }

  function findOrCreateBar(el) {
    const explicitSelector = el.getAttribute("data-collapsible-header");
    if (explicitSelector) {
      const direct = Array.from(el.children).find((child) =>
        child.matches(explicitSelector)
      );
      if (direct) return direct;
    }

    const slimTitle = el.getAttribute("data-collapsible-title");
    if (slimTitle) {
      const existingSlim = Array.from(el.children).find((child) =>
        child.classList.contains("j-collapse-slim")
      );
      if (existingSlim) return existingSlim;
      const bar = document.createElement("div");
      bar.className = "j-collapse-slim";
      const titleSpan = document.createElement("span");
      titleSpan.className = "j-collapse-slim-title";
      titleSpan.textContent = slimTitle;
      bar.appendChild(titleSpan);
      el.insertBefore(bar, el.firstChild);
      return bar;
    }

    const first = el.firstElementChild;
    if (first && (first.matches(".panel-head") || first.matches(".card-header-row"))) {
      return first;
    }

    if (first && /^H[1-6]$/.test(first.tagName)) {
      const bar = document.createElement("div");
      bar.className = "j-collapse-heading";
      el.insertBefore(bar, first);
      bar.appendChild(first);
      return bar;
    }

    const fallbackBar = document.createElement("div");
    fallbackBar.className = "j-collapse-slim";
    const titleSpan = document.createElement("span");
    titleSpan.className = "j-collapse-slim-title";
    titleSpan.textContent = "Sezione";
    fallbackBar.appendChild(titleSpan);
    el.insertBefore(fallbackBar, el.firstChild);
    return fallbackBar;
  }

  function setPanelCollapsed(id, collapsed, persist = true) {
    const entry = registry.get(id);
    if (!entry) return;
    const isCollapsed = Boolean(collapsed);
    entry.el.classList.toggle("j-collapsed", isCollapsed);
    updateToggleButton(entry.btn, isCollapsed);
    if (persist) {
      state[id] = isCollapsed;
      saveState(state);
    }
  }

  function initPanel(el) {
    const id = el.getAttribute("data-collapsible-id");
    if (!id || el.dataset.jCollapsibleBound === "1") return;
    el.dataset.jCollapsibleBound = "1";

    const bar = findOrCreateBar(el);
    bar.classList.add("j-collapse-bar");

    const defaultCollapsed = el.getAttribute("data-collapsible-default") === "closed";
    const initialCollapsed =
      Object.prototype.hasOwnProperty.call(state, id) ? Boolean(state[id]) : defaultCollapsed;

    let btn = bar.querySelector(":scope > .j-collapse-btn");
    if (!btn) {
      btn = createToggleButton(initialCollapsed);
      bar.appendChild(btn);
    }

    registry.set(id, { el, bar, btn });
    setPanelCollapsed(id, initialCollapsed, false);

    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const nowCollapsed = !el.classList.contains("j-collapsed");
      setPanelCollapsed(id, nowCollapsed, true);
    });

    bar.addEventListener("click", (ev) => {
      const target = ev.target;
      if (target && target.closest(INTERACTIVE_SELECTOR)) return;
      const nowCollapsed = !el.classList.contains("j-collapsed");
      setPanelCollapsed(id, nowCollapsed, true);
    });
  }

  function initDetails(detailsEl) {
    const id = detailsEl.getAttribute("data-collapsible-details");
    if (!id || detailsEl.dataset.jDetailsBound === "1") return;
    detailsEl.dataset.jDetailsBound = "1";

    if (Object.prototype.hasOwnProperty.call(state, id)) {
      detailsEl.open = !state[id];
    }

    detailsEl.addEventListener("toggle", () => {
      state[id] = !detailsEl.open;
      saveState(state);
    });
  }

  function setAll(collapsed) {
    const isCollapsed = Boolean(collapsed);
    for (const id of registry.keys()) {
      setPanelCollapsed(id, isCollapsed, true);
    }
    document.querySelectorAll("details[data-collapsible-details], details.card").forEach((d) => {
      d.open = !isCollapsed;
      const did = d.getAttribute("data-collapsible-details");
      if (did) state[did] = isCollapsed;
    });
    saveState(state);
  }

  function bindGlobalControls() {
    document.querySelectorAll("[data-collapse-controls]").forEach((host) => {
      if (host.dataset.jControlsBound === "1") return;
      host.dataset.jControlsBound = "1";
      host.classList.add("j-collapse-controls");

      const closeBtn = document.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "j-collapse-all-btn";
      closeBtn.title = "Chiudi tutte le finestre a tendina di questa pagina";
      closeBtn.textContent = "▸ Chiudi tutte";
      closeBtn.addEventListener("click", () => setAll(true));

      const openBtn = document.createElement("button");
      openBtn.type = "button";
      openBtn.className = "j-collapse-all-btn";
      openBtn.title = "Apri tutte le finestre a tendina di questa pagina";
      openBtn.textContent = "▾ Apri tutte";
      openBtn.addEventListener("click", () => setAll(false));

      host.appendChild(closeBtn);
      host.appendChild(openBtn);
    });
  }

  function initAll() {
    document.querySelectorAll("[data-collapsible-id]").forEach(initPanel);
    document.querySelectorAll("details[data-collapsible-details]").forEach(initDetails);
    bindGlobalControls();
  }

  window.JarvisCollapsible = {
    refresh: initAll,
    collapseAll: () => setAll(true),
    expandAll: () => setAll(false),
    toggle: (id) => {
      const entry = registry.get(id);
      if (!entry) return;
      setPanelCollapsed(id, !entry.el.classList.contains("j-collapsed"), true);
    },
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initAll);
  } else {
    initAll();
  }
})();
