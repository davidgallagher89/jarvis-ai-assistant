(function () {
  "use strict";

  const POLL_MS = 4000;
  let pollTimer = null;
  let lastData = null;
  let selectedCategory = "Tutte";
  let quotaDirty = false;
  const expandedNotes = new Set();
  let defaultExpandedDone = false;

  const GENERAL_AREAS_ORDER = [
    "AI & Tecnologia",
    "Design & Arredamento",
    "Musica & Cultura",
    "Psicologia & Mente",
    "Storia & Curiosità",
    "Sport & Tattica",
    "Economia & Lavoro",
    "Scienza & Natura",
    "Architettura & Ingegneria",
    "Cucina & Enogastronomia",
    "Geopolitica & Mondo",
    "Sicurezza & Privacy",
    "Filosofia Pratica",
    "Cinema & Fotografia",
    "Biografie & Inventori",
    "Astronomia & Universo",
  ];

  function unlockedAreasForPct(pct) {
    const p = Math.max(5, Math.min(100, Number(pct) || 40));
    const genCount = p >= 85 ? 16 : (p >= 60 ? 12 : (p >= 30 ? 8 : 4));
    return ["Programmazione", ...GENERAL_AREAS_ORDER.slice(0, genCount)];
  }

  function updateQuotaPreview(pct) {
    const p = Math.max(5, Math.min(100, Number(pct) || 40));
    const base = (lastData && lastData.budget && lastData.budget.base_daily_rpd) || 500;
    const calls = Math.min(base - 8, Math.max(8, Math.round(base * (p / 100))));
    const devCalls = Math.max(4, Math.round(calls * 0.25));
    const genCalls = Math.max(2, calls - devCalls - 2);
    const estCards = Math.max(1, Math.floor((calls - 2) / 2));
    const areas = unlockedAreasForPct(p);

    $("quota-slider").value = String(p);
    $("quota-slider-label").textContent = `${p}%`;
    $("quota-preview-text").textContent =
      `~${calls} chiamate Lite (${devCalls} Dev + ${genCalls} Varietà + 2 REM/Briefing) • ~${estCards} schede/notte • ${areas.length} aree sbloccate`;
    $("unlocked-count").textContent = String(areas.length);
    $("unlocked-areas-list").innerHTML = areas
      .map((a, idx) => `<span class="area-pill ${idx === 0 ? "dev" : ""}">${esc(a)}</span>`)
      .join("");

    document.querySelectorAll("#quota-presets .preset-btn").forEach((btn) => {
      btn.classList.toggle("selected", Number(btn.getAttribute("data-pct")) === p);
    });
  }

  const $ = (id) => document.getElementById(id);

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function safeUrl(url) {
    const s = String(url || "").trim();
    return /^https?:\/\//i.test(s) ? s : "#";
  }

  function showToast(msg, isError) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.toggle("error", Boolean(isError));
    el.classList.remove("hidden");
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => el.classList.add("hidden"), 5500);
  }

  function showAuthGate() {
    $("dashboard").classList.add("hidden");
    $("auth-gate").classList.remove("hidden");
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function showDashboard() {
    $("auth-gate").classList.add("hidden");
    $("dashboard").classList.remove("hidden");
    if (!pollTimer) {
      pollTimer = setInterval(() => fetchStatus(), POLL_MS);
    }
  }

  function fmtNum(n) {
    const val = Number(n || 0);
    return Number.isFinite(val) ? val.toLocaleString("it-IT") : "0";
  }

  function renderLiveQuotas(quotas, budget) {
    if (!quotas || !quotas.primary) return;
    $("quota-reset-badge").textContent = `Reset ${quotas.reset_at_human} (tra ${quotas.reset_in_text})`;
    $("quota-last-call-badge").textContent = `Ultima chiamata: ${quotas.last_call_human || "—"}`;
    $("sum-total-calls").textContent = fmtNum(quotas.total_calls_today);
    $("sum-chat-calls").textContent = fmtNum(quotas.total_chat_calls_today);
    $("sum-study-calls").textContent = fmtNum(quotas.total_study_calls_today);
    $("sum-total-tokens").textContent = fmtNum(quotas.total_tokens_today);

    const p = quotas.primary;
    const cards = [p.flash_lite, p.flash_smart, p.tts].filter(Boolean);
    $("primary-quota-grid").innerHTML = cards
      .map((c) => {
        const isLite = c.model === p.flash_lite.model;
        const barHtml = isLite
          ? `<div class="quota-bar segmented" title="Blu: Chat/Voce tua • Viola: Studio Autonomo">
               <div class="quota-fill-chat" style="width:${c.chat_pct_of_limit || 0}%"></div>
               <div class="quota-fill-study" style="width:${c.study_pct_of_limit || 0}%"></div>
             </div>`
          : `<div class="quota-bar">
               <div class="quota-fill status-${esc(c.status)}" style="width:${c.pct_used || 0}%"></div>
             </div>`;
        const splitLine = isLite
          ? `<div class="mq-split">
               <span class="dot-legend chat">Chat/Voce tua: <strong>${c.used_chat}</strong>${c.used_voice_stt ? ` (${c.used_voice_stt} audio)` : ""}</span>
               <span class="dot-legend study">Studio: <strong>${c.used_study}/${c.study_limit}</strong> (Dev ${budget.programming_used || 0}/${budget.programming_limit || 50} • Var ${budget.general_used || 0}/${budget.general_limit || 148})</span>
             </div>`
          : `<div class="mq-split"><span>${esc(c.note)}</span></div>`;
        return `
          <article class="mq-card status-${esc(c.status)}">
            <div class="mq-head">
              <div>
                <div class="mq-title">${esc(c.label)}</div>
                <div class="mq-role">${esc(c.role)}</div>
              </div>
              <span class="tier-pill tier-${esc(c.tier_type)}">${esc(c.tier_label)}</span>
            </div>
            <div class="mq-numbers">
              <div class="mq-metric">
                <span class="mq-metric-lbl">USATE OGGI</span>
                <strong class="mq-used">${fmtNum(c.used)} <small>/ ${c.limit != null ? fmtNum(c.limit) : "∞"}</small></strong>
              </div>
              <div class="mq-metric right">
                <span class="mq-metric-lbl">RIMASTE</span>
                <strong class="mq-rem status-${esc(c.status)}">${c.remaining != null ? fmtNum(c.remaining) : "—"}</strong>
              </div>
            </div>
            ${barHtml}
            ${splitLine}
            <div class="mq-foot">
              <span>Stato: <strong>${esc(c.status_label)}</strong></span>
              <span>Ultima: ${esc(c.last_at_human || "—")}</span>
            </div>
          </article>
        `;
      })
      .join("");

    const others = quotas.other_models || [];
    $("other-models-tbody").innerHTML = others
      .map((m) => {
        const limTxt = m.limit === null || m.limit === undefined ? "A consumo" : `${fmtNum(m.limit)}/g`;
        const remTxt = m.remaining === null || m.remaining === undefined ? "A consumo" : fmtNum(m.remaining);
        return `
          <tr>
            <td><strong>${esc(m.label)}</strong><div class="tbl-sub">${esc(m.role)}</div></td>
            <td><span class="tier-pill tier-${esc(m.tier_type)}">${esc(m.tier_label)}</span></td>
            <td><strong>${fmtNum(m.used)}</strong> <span class="muted">(${limTxt})</span></td>
            <td><strong class="mq-rem-inline status-${esc(m.status)}">${remTxt}</strong></td>
            <td>${fmtNum(m.tokens_total)}</td>
            <td><span class="status-text status-${esc(m.status)}">${esc(m.status_label)}</span></td>
          </tr>
        `;
      })
      .join("");
  }

  function triggerLabel(t) {
    const map = {
      programming: "Canale Programmazione (10%)",
      conversation: "Dalle vostre chat",
      boinc: "Dai progetti BOINC",
      memory: "Dalle memorie",
      curiosity_chain: "Catena di studio",
      manual: "Tema suggerito da David",
    };
    return map[t] || "Scelta autonoma";
  }

  function render(data) {
    lastData = data;
    $("last-updated").textContent = data.timestamp || "—";
    $("schedule-text").textContent = data.schedule || "03:00 Studio + Sonno REM • 06:45 Briefing";

    const pill = $("status-pill");
    if (data.running_now) {
      pill.className = "pill pill-studying";
      pill.textContent = "Sta studiando ora...";
    } else if (data.enabled) {
      pill.className = "pill pill-active";
      pill.textContent = "Studio Autonomo Attivo";
    } else {
      pill.className = "pill pill-paused";
      pill.textContent = "Studio Notturno in Pausa";
    }

    const btnToggle = $("btn-toggle-enabled");
    btnToggle.textContent = data.enabled ? "Metti in Pausa" : "Riattiva Studio";
    btnToggle.classList.toggle("resume-mode", !data.enabled);
    btnToggle.dataset.action = data.enabled ? "pause" : "resume";

    $("btn-study-now").disabled = Boolean(data.running_now);
    $("btn-study-dev").disabled = Boolean(data.running_now);
    $("btn-briefing-now").disabled = Boolean(data.running_now);
    $("btn-rem-now").disabled = Boolean(data.running_now);

    const budget = data.budget || {};
    const quotas = data.api_quotas || null;
    const liteQ = quotas && quotas.primary && quotas.primary.flash_lite;

    $("kpi-notes").textContent = String(data.total_notes || 0);
    $("kpi-last-status").textContent = data.last_run_status || "Pronto";
    if (liteQ) {
      $("kpi-budget").textContent = `${liteQ.remaining} rimaste`;
      $("kpi-budget-foot").textContent =
        `Usate oggi: ${liteQ.used}/${liteQ.limit} (Chat/Voce: ${liteQ.used_chat} • Studio: ${liteQ.used_study}/${liteQ.study_limit}) • Reset ${quotas.reset_at_human}`;
    } else {
      $("kpi-budget").textContent = `${budget.used_today || 0} / ${budget.daily_limit || 200}`;
      $("kpi-budget-foot").textContent =
        `Dev: ${budget.programming_used || 0}/${budget.programming_limit || 50} • Varietà: ${budget.general_used || 0}/${budget.general_limit || 148} • Solo ${data.model || "flash-lite"}`;
    }
    $("kpi-last-run").textContent = data.last_run_at || "In attesa";
    $("kpi-error-foot").textContent = budget.quota_paused
      ? "Freno automatico 429 attivo fino al reset Google (09:00)"
      : (data.last_error ? `Ultimo avviso: ${data.last_error}` : "Zero errori registrati");

    renderLiveQuotas(quotas, budget);

    const curPct = budget.quota_pct || 40;
    $("quota-active-badge").textContent = budget.tonight_only
      ? `${curPct}% solo stanotte (default ${budget.default_quota_pct || 40}%)`
      : `${curPct}% attivo`;
    if (!quotaDirty) {
      $("quota-tonight-only").checked = Boolean(budget.tonight_only);
      updateQuotaPreview(curPct);
    }

    // Category filter chips
    const cats = data.categories || [];
    const chipsHtml = [
      `<button type="button" class="cat-chip ${selectedCategory === "Tutte" ? "active" : ""}" data-cat="Tutte">Tutte (${data.total_notes || 0})</button>`,
      ...cats.map(
        (c) => `<button type="button" class="cat-chip ${selectedCategory.toLowerCase() === c.name.toLowerCase() ? "active" : ""}" data-cat="${esc(c.name)}">${esc(c.name)} (${c.count})</button>`
      ),
    ].join("");
    $("category-chips").innerHTML = chipsHtml;

    // Briefing
    const br = data.latest_briefing;
    if (br) {
      $("briefing-date-badge").textContent = br.created_human || br.date_str;
      $("briefing-box").innerHTML = `
        <div class="briefing-headline">${esc(br.headline)}</div>
        <div class="briefing-body">${esc(br.content_text)}</div>
        ${br.study_highlight ? `<div class="briefing-highlight"><strong>Pillola dello studio notturno:</strong> ${esc(br.study_highlight)}</div>` : ""}
      `;
    } else {
      $("briefing-date-badge").textContent = "In attesa";
      $("briefing-box").innerHTML = `<div class="empty-state">Nessun briefing ancora pronto. Clicca "Genera Briefing" per provarlo subito oppure attendi le 06:45!</div>`;
    }

    // REM
    const rem = data.latest_rem;
    if (rem) {
      const insHtml = (rem.insights || []).length
        ? `<ul class="rem-list">${rem.insights.map((i) => `<li>${esc(i)}</li>`).join("")}</ul>`
        : "";
      const clnHtml = (rem.cleanup_suggestions || []).length
        ? `<p class="muted" style="margin-top:8px;"><strong>Suggerimenti memoria:</strong> ${esc(rem.cleanup_suggestions.join(" • "))}</p>`
        : "";
      $("rem-meta").textContent = `Ultimo consolidamento: ${rem.created_human} (${rem.conversations_scanned} messaggi analizzati)`;
      $("rem-box").innerHTML = `
        <p style="margin:0;">${esc(rem.summary)}</p>
        ${insHtml}
        ${clnHtml}
        ${rem.log_health_note ? `<div class="rem-health">Salute tecnica: ${esc(rem.log_health_note)}</div>` : ""}
      `;
    }

    // Notes
    const notes = data.notes || [];
    if (!defaultExpandedDone && notes.length > 0) {
      expandedNotes.add(notes[0].id);
      defaultExpandedDone = true;
    }

    if (!notes.length) {
      $("notes-list").innerHTML = `<div class="empty-state">Nessuna scheda trovata. Clicca "Studia ora (autonomo)" per vedere J.A.R.V.I.S. scegliere e studiare il suo primo argomento in diretta!</div>`;
    } else {
      $("notes-list").innerHTML = notes
        .map((n) => {
          const isOpen = expandedNotes.has(n.id);
          const kpHtml = (n.key_points || []).length
            ? `<ul class="kp-list">${n.key_points.map((k) => `<li>${esc(k)}</li>`).join("")}</ul>`
            : "";
          const srcHtml = (n.sources || []).length
            ? `<div class="sources-row">${n.sources.map((s) => `<a class="source-link" href="${safeUrl(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.domain || "Fonte")}: ${esc(s.title || s.url)}</a>`).join("")}</div>`
            : `<span class="muted">Fonti interne consolidate</span>`;
          return `
            <article class="note-card">
              <div class="note-top">
                <div>
                  <div class="note-tags">
                    <span class="cat-tag">${esc(n.category)}</span>
                    <span class="trigger-tag">${esc(triggerLabel(n.source_trigger))}</span>
                    <span class="muted">${esc(n.created_human)}</span>
                  </div>
                  <h3 class="note-title">${esc(n.topic)}</h3>
                  <div class="note-why">Perché l'ho scelto: ${esc(n.why_chosen)}</div>
                </div>
                <div class="actions">
                  <button type="button" class="btn-expand" data-toggle-note="${n.id}">${isOpen ? "Chiudi scheda ▴" : "Apri appunti ▾"}</button>
                  <button type="button" class="btn-danger-mini" data-delete-note="${n.id}">Elimina</button>
                </div>
              </div>
              <p class="note-summary">${esc(n.summary)}</p>
              <div class="note-drawer ${isOpen ? "" : "hidden"}">
                ${kpHtml ? `<div><div class="drawer-label">Punti chiave imparati</div>${kpHtml}</div>` : ""}
                ${n.practical_takeaway ? `<div class="takeaway-box"><strong>Utilità pratica:</strong> ${esc(n.practical_takeaway)}</div>` : ""}
                ${n.follow_up_topic ? `<div class="muted"><strong>Prossimo filone naturale:</strong> ${esc(n.follow_up_topic)}</div>` : ""}
                <div>
                  <div class="drawer-label">Fonti web lette da J.A.R.V.I.S.</div>
                  ${srcHtml}
                </div>
              </div>
            </article>
          `;
        })
        .join("");
    }
  }

  async function fetchStatus() {
    const q = ($("search-input") ? $("search-input").value.trim() : "");
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (selectedCategory && selectedCategory !== "Tutte") params.set("cat", selectedCategory);
    const qs = params.toString() ? `?${params.toString()}` : "";
    try {
      const resp = await fetch(`/api/study/status${qs}`, { credentials: "same-origin", cache: "no-store" });
      if (resp.status === 401) {
        showAuthGate();
        return;
      }
      const data = await resp.json();
      if (!resp.ok) {
        showToast(data.error || "Errore caricamento Diario di Studio.", true);
        return;
      }
      showDashboard();
      render(data);
    } catch (_err) {
      showToast("Connessione persa con il Mac mini...", true);
    }
  }

  async function sendAction(payload) {
    try {
      const resp = await fetch("/api/study/action", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (resp.status === 401) {
        showAuthGate();
        return;
      }
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        showToast(data.error || data.message || "Operazione non riuscita.", true);
      } else {
        showToast(data.message || "Operazione avviata!", false);
        setTimeout(fetchStatus, 1800);
      }
    } catch (_err) {
      showToast("Errore invio comando al Mac mini.", true);
    }
  }

  $("btn-study-now").addEventListener("click", () => {
    const topic = $("optional-topic").value.trim();
    $("optional-topic").value = "";
    sendAction({ action: "study_now", topic, track: "auto" });
  });

  $("btn-study-dev").addEventListener("click", () => {
    const topic = $("optional-topic").value.trim();
    $("optional-topic").value = "";
    sendAction({ action: "study_now", topic, track: "programming" });
  });

  $("category-chips").addEventListener("click", (evt) => {
    const btn = evt.target.closest("[data-cat]");
    if (!btn) return;
    selectedCategory = btn.getAttribute("data-cat") || "Tutte";
    fetchStatus();
  });

  $("quota-slider").addEventListener("input", (evt) => {
    quotaDirty = true;
    updateQuotaPreview(evt.target.value);
  });

  $("quota-tonight-only").addEventListener("change", () => {
    quotaDirty = true;
  });

  $("quota-presets").addEventListener("click", (evt) => {
    const btn = evt.target.closest("[data-pct]");
    if (!btn) return;
    const pct = Number(btn.getAttribute("data-pct"));
    quotaDirty = true;
    if (pct >= 80) {
      $("quota-tonight-only").checked = true;
    }
    updateQuotaPreview(pct);
  });

  $("btn-apply-quota").addEventListener("click", async () => {
    const pct = Number($("quota-slider").value || 40);
    const tonightOnly = Boolean($("quota-tonight-only").checked);
    quotaDirty = false;
    await sendAction({ action: "set_quota", pct, tonight_only: tonightOnly });
  });

  $("btn-briefing-now").addEventListener("click", () => sendAction({ action: "briefing_now" }));
  $("btn-rem-now").addEventListener("click", () => sendAction({ action: "rem_now" }));
  $("btn-toggle-enabled").addEventListener("click", () => {
    const act = $("btn-toggle-enabled").dataset.action || "pause";
    sendAction({ action: act });
  });

  let searchDebounce = null;
  $("search-input").addEventListener("input", () => {
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(fetchStatus, 280);
  });

  $("notes-list").addEventListener("click", (evt) => {
    const toggleBtn = evt.target.closest("[data-toggle-note]");
    if (toggleBtn) {
      const id = Number(toggleBtn.getAttribute("data-toggle-note"));
      if (expandedNotes.has(id)) expandedNotes.delete(id);
      else expandedNotes.add(id);
      if (lastData) render(lastData);
      return;
    }
    const delBtn = evt.target.closest("[data-delete-note]");
    if (delBtn) {
      const id = Number(delBtn.getAttribute("data-delete-note"));
      if (confirm("Vuoi eliminare questa scheda di studio?")) {
        sendAction({ action: "delete", id });
      }
    }
  });

  $("login-form").addEventListener("submit", async (evt) => {
    evt.preventDefault();
    const errEl = $("login-error");
    errEl.classList.add("hidden");
    const submitBtn = $("login-submit");
    submitBtn.disabled = true;
    try {
      const resp = await fetch("/api/login", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: $("login-email").value.trim(),
          password: $("login-password").value,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        errEl.textContent = data.error || "Credenziali non valide.";
        errEl.classList.remove("hidden");
        return;
      }
      $("login-password").value = "";
      await fetchStatus();
    } catch (_err) {
      errEl.textContent = "Errore di connessione al server J.A.R.V.I.S.";
      errEl.classList.remove("hidden");
    } finally {
      submitBtn.disabled = false;
    }
  });

  if ($("btn-refresh-quota")) {
    $("btn-refresh-quota").addEventListener("click", () => fetchStatus());
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) fetchStatus();
  });
  window.addEventListener("focus", () => fetchStatus());

  fetchStatus();
})();
