(function () {
  "use strict";

  const POLL_MS = 8000;
  let pollTimer = null;
  let lastData = null;
  const expandedTasks = new Set();
  let initializedDefaultExpand = false;

  const $ = (id) => document.getElementById(id);

  function fmtBytes(bytes) {
    const n = Number(bytes) || 0;
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(2)} MB`;
    return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  }

  function fmtDuration(sec) {
    const total = Math.max(0, Math.floor(Number(sec) || 0));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m`;
    return `${m}m ${String(s).padStart(2, "0")}s`;
  }

  function escapeHtml(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function showToast(msg, isError) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.toggle("error", Boolean(isError));
    el.classList.remove("hidden");
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => el.classList.add("hidden"), 4500);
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
      pollTimer = setInterval(fetchStatus, POLL_MS);
    }
  }

  function categoryClass(cat) {
    const low = String(cat || "").toLowerCase();
    if (low.includes("medicina") || low.includes("oncologia") || low.includes("biologia")) return "medicina";
    if (low.includes("astro") || low.includes("spazio")) return "astro";
    if (low.includes("matematica")) return "math";
    return "";
  }

  function renderStatus(data) {
    lastData = data;
    $("last-updated").textContent = data.timestamp || "—";

    const pill = $("status-pill");
    const state = data.overall_state || "offline";
    pill.className = `pill pill-${state}`;
    pill.textContent = data.overall_label || "Sconosciuto";

    if (!data.installed) {
      $("host-meta").textContent = data.message || "BOINC non installato su questo host.";
      $("tasks-list").innerHTML = `<div class="empty-state">${escapeHtml(data.message || "BOINC non trovato.")}</div>`;
      return;
    }

    const host = data.host || {};
    const sys = data.system || {};
    const sum = data.summary || {};
    const xfer = data.transfer || {};
    const lim = data.limits || {};
    const tasks = data.tasks || [];
    const projects = data.projects || [];

    const cpuName = (host.cpu_model || "Intel Core 2 Duo").replace(/\s*\[.*\]/, "");
    $("host-meta").textContent = `${host.domain_name || "Mac mini"} • ${cpuName} • ${host.os_name || "Mac OS X"} ${host.os_version || ""}`.trim();

    // Pause / Resume button
    const btnToggle = $("btn-toggle-run");
    const isPaused = (data.cc_status && (data.cc_status.cpu_mode || "").toLowerCase() === "never");
    btnToggle.textContent = isPaused ? "Riprendi Calcolo" : "Metti in Pausa";
    btnToggle.classList.toggle("resume-mode", isPaused);
    btnToggle.dataset.action = isPaused ? "resume" : "pause";

    // KPI 1: Active task progress
    const active = tasks.find((t) => t.is_active) || tasks[0] || null;
    if (active) {
      $("kpi-progress").textContent = `${active.progress_pct.toFixed(2)}%`;
      $("kpi-progress-bar").style.width = `${Math.max(1.5, Math.min(100, active.progress_pct))}%`;
      $("kpi-progress-foot").textContent = `${active.project_name} • Rimanente: ~${fmtDuration(active.remaining_sec)}`;
    } else {
      $("kpi-progress").textContent = "In attesa";
      $("kpi-progress-bar").style.width = "0%";
      $("kpi-progress-foot").textContent = "Nessun pacchetto attivo in questo momento";
    }

    // KPI 2: CPU worked & credits
    $("kpi-cpu-worked").textContent = fmtDuration(sum.active_cpu_sec || 0);
    $("kpi-work-foot").textContent =
      `Completati: ${sum.jobs_succeeded || 0} • In coda: ${sum.queued_count || 0} • Crediti: ${Number(sum.total_credits || 0).toLocaleString("it-IT")}`;

    // KPI 3: Transfer
    $("kpi-downloaded").textContent = fmtBytes(xfer.total_down_bytes || 0);
    $("kpi-xfer-foot").textContent =
      `Inviati: ${fmtBytes(xfer.total_up_bytes || 0)} • Oggi: ↓ ${fmtBytes(xfer.today_down_bytes || 0)} / ↑ ${fmtBytes(xfer.today_up_bytes || 0)}`;

    // KPI 4: Resources & Power Switch state
    const activeCores = (lim.max_ncpus_pct || 50) >= 90 ? 2 : 1;
    const isFullPower = (lim.profile_mode === "night") || (activeCores === 2 && (lim.cpu_usage_limit || 50) >= 90);
    $("btn-power-half").classList.toggle("active", !isFullPower);
    $("btn-power-full").classList.toggle("active", isFullPower);
    const profTag = lim.profile_label || `${activeCores} core @ ${Math.round(lim.cpu_usage_limit || 50)}%`;
    $("kpi-cpu-ram").textContent = `${Number(sys.boinc_cpu_pct || 0).toFixed(1)}% CPU`;
    $("kpi-sys-foot").textContent =
      `RAM BOINC: ${Number(sys.boinc_ram_mb || 0).toFixed(0)} MB • ${profTag} • J.A.R.V.I.S. OK`;

    // Tasks list
    $("tasks-count-badge").textContent = `${tasks.length} ${tasks.length === 1 ? "pacchetto" : "pacchetti"}`;
    if (!initializedDefaultExpand && tasks.length > 0) {
      const firstActive = tasks.find((t) => t.is_active) || tasks[0];
      if (firstActive && firstActive.name) {
        expandedTasks.add(firstActive.name);
      }
      initializedDefaultExpand = true;
    }

    if (!tasks.length) {
      $("tasks-list").innerHTML = `<div class="empty-state">Nessun pacchetto in coda al momento. BOINC ne scaricherà altri automaticamente.</div>`;
    } else {
      $("tasks-list").innerHTML = tasks
        .map((t) => {
          const study = t.study || {};
          const isOpen = expandedTasks.has(t.name);
          const stateBadge = t.is_active
            ? (t.active_state === "EXECUTING" ? "IN ESECUZIONE" : "ATTIVO (THROTTLE)")
            : (t.state === "downloading" ? "DOWNLOAD..." : (t.scheduler_state === "preempted" ? "IN PAUSA (TURNO)" : "IN CODA"));
          const barWidth = t.is_active ? Math.max(1.5, Math.min(100, t.progress_pct)) : t.progress_pct;
          const filesHtml = (study.live_files || []).length
            ? `<div class="file-chips">${study.live_files.map((f) => `<span class="file-chip">${escapeHtml(f)}</span>`).join("")}</div>`
            : "";
          const catCls = categoryClass(study.category);
          return `
            <div class="task-item ${t.is_active ? "active" : ""}" data-task-name="${escapeHtml(t.name)}">
              <div class="task-top">
                <div class="task-header-left">
                  <div class="task-title-line">
                    ${study.category ? `<span class="cat-tag ${catCls}">${escapeHtml(study.category)}</span>` : ""}
                    <span class="task-proj">${escapeHtml(t.project_name)}</span>
                    <span class="task-name">${escapeHtml(t.name)}</span>
                  </div>
                  ${study.study_title ? `<div class="task-study-title">${escapeHtml(study.study_title)}</div>` : ""}
                </div>
                <div class="task-right">
                  <span class="badge">${escapeHtml(stateBadge)} • ${t.progress_pct.toFixed(2)}%</span>
                  <button type="button" class="btn-expand" data-toggle-task="${escapeHtml(t.name)}">${isOpen ? "Chiudi dettagli ▴" : "Dettagli studio ▾"}</button>
                </div>
              </div>
              <div class="progress-track">
                <div class="progress-fill" style="width:${barWidth}%"></div>
              </div>
              <div class="task-meta">
                <span>CPU lavorata: <strong>${fmtDuration(t.cpu_sec)}</strong></span>
                <span>Ultimo checkpoint: <strong>${fmtDuration(t.checkpoint_sec)}</strong></span>
                <span>Rimanente stimato: <strong>~${fmtDuration(t.remaining_sec)}</strong></span>
                ${t.working_set_mb > 0 ? `<span>RAM: <strong>${t.working_set_mb.toFixed(0)} MB</strong></span>` : ""}
                <span>Scadenza: <strong>${escapeHtml(t.deadline || "—")}</strong></span>
              </div>
              <div class="task-drawer ${isOpen ? "" : "hidden"}">
                <div class="drawer-block full">
                  <div class="drawer-label">Di cosa si sta occupando questo lavoro</div>
                  <p class="drawer-text">${escapeHtml(study.task_focus || "Calcolo scientifico distribuito assegnato dal server del progetto.")}</p>
                  ${filesHtml}
                </div>
                <div class="drawer-block">
                  <div class="drawer-label">Cos'è il progetto &amp; chi aiuta</div>
                  ${study.organization ? `<div class="drawer-org">${escapeHtml(study.organization)}</div>` : ""}
                  <p class="drawer-text">${escapeHtml(study.project_mission || "Progetto di ricerca scientifica pubblica.")}</p>
                </div>
                <div class="drawer-block">
                  <div class="drawer-label">Impatto reale &amp; telemetria</div>
                  <p class="drawer-text">${escapeHtml(study.real_world_impact || "Contribuisce con potenza di calcolo alla ricerca.")}</p>
                  <p class="drawer-text muted">Slot: ${t.slot >= 0 ? `#${t.slot}` : "in coda"} • PID: ${t.pid || "—"} • Ricevuto: ${escapeHtml(t.received || "—")}</p>
                </div>
              </div>
            </div>
          `;
        })
        .join("");
    }

    // Projects list
    const am = data.account_manager;
    $("acct-mgr-label").textContent = am ? `Gestore account attivo: ${am.name}` : "Progetti collegati direttamente";
    if (!projects.length) {
      $("projects-list").innerHTML = `<div class="empty-state">Nessun progetto collegato.</div>`;
    } else {
      $("projects-list").innerHTML = projects
        .map((p) => {
          const tag = p.attached_via_acct_mgr ? "via Science United" : "collegamento diretto";
          const catCls = categoryClass(p.category);
          return `
            <div class="project-item">
              <div>
                <div class="task-title-line">
                  ${p.category ? `<span class="cat-tag ${catCls}">${escapeHtml(p.category)}</span>` : ""}
                  <span class="project-title">${escapeHtml(p.name)}</span>
                </div>
                <div class="project-url">${escapeHtml(tag)} • ${escapeHtml(p.organization || p.url)}</div>
                ${p.mission ? `<div class="project-mission">${escapeHtml(p.mission)}</div>` : ""}
              </div>
              <div class="project-stats">
                <div><strong>${Number(p.host_total_credit || 0).toLocaleString("it-IT")}</strong> crediti</div>
                <div>OK: ${p.jobs_succeeded || 0} • Err: ${p.jobs_failed || 0}</div>
              </div>
            </div>
          `;
        })
        .join("");
    }

    // Specs & protections
    const suspText = (lim.suspend_cpu_usage || 0) > 0 ? ` • Pausa se altro > ${Math.round(lim.suspend_cpu_usage)}%` : " • Nessuna pausa (Turbo)";
    $("spec-cpu").textContent = `${lim.profile_label || `${activeCores} core @ ${Math.round(lim.cpu_usage_limit || 50)}%`}${suspText}`;
    $("spec-ram-disk").textContent = `RAM max ${Math.round(lim.ram_max_busy_pct || 25)}% / ${Math.round(lim.ram_max_idle_pct || 35)}% • Disco max ${lim.disk_max_gb || 10} GB • GPU spenta`;
    $("spec-checkpoint").textContent = `Ogni ${Math.round(lim.disk_interval_sec || 60)}s (riprende al riavvio)`;
    const sched = (sys.power_schedule || []).length
      ? (sys.power_schedule || []).join(" • ")
      : `Acceso 24/7 • ${lim.profile_schedule || "00:00–07:00 Turbo 2 core @ 100% • 07:00–00:00 Giorno 1 core @ 50%"}`;
    $("spec-power").textContent = sched;
    const workers = (sys.worker_procs || []).map((w) => `${w.name} (${w.cpu_pct}% CPU, ${w.ram_mb} MB)`).join(", ") || "Nessuno in esecuzione";
    $("spec-workers").textContent = workers;
    $("spec-load").textContent = sys.load_avg || "—";

    // Logs
    const logsBox = $("logs-box");
    const wasAtBottom = logsBox.scrollHeight - logsBox.scrollTop - logsBox.clientHeight < 30;
    logsBox.textContent = (data.logs || []).join("\n") || "(nessun log disponibile)";
    if (wasAtBottom) {
      logsBox.scrollTop = logsBox.scrollHeight;
    }
  }

  async function fetchStatus() {
    try {
      const resp = await fetch("/api/science/status", { credentials: "same-origin", cache: "no-store" });
      if (resp.status === 401) {
        showAuthGate();
        return;
      }
      const data = await resp.json();
      if (!resp.ok) {
        showToast(data.error || "Errore nel caricamento stato BOINC.", true);
        return;
      }
      showDashboard();
      renderStatus(data);
    } catch (err) {
      showToast("Connessione momentaneamente persa con il Mac mini...", true);
    }
  }

  async function sendControl(action) {
    const btns = [$("btn-toggle-run"), $("btn-sync"), $("btn-refresh"), $("btn-power-half"), $("btn-power-full")];
    btns.forEach((b) => { if (b) b.disabled = true; });
    try {
      const resp = await fetch("/api/science/control", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action }),
      });
      if (resp.status === 401) {
        showAuthGate();
        return;
      }
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        showToast(data.error || data.message || "Operazione non riuscita.", true);
      } else {
        showToast(data.message || "Comando inviato.", false);
        setTimeout(fetchStatus, 1200);
      }
    } catch (_err) {
      showToast("Impossibile inviare il comando al Mac mini.", true);
    } finally {
      btns.forEach((b) => (b.disabled = false));
    }
  }

  $("btn-refresh").addEventListener("click", () => fetchStatus());
  $("btn-toggle-run").addEventListener("click", () => {
    const action = $("btn-toggle-run").dataset.action || "pause";
    sendControl(action);
  });
  $("btn-sync").addEventListener("click", () => sendControl("sync"));
  $("btn-power-half").addEventListener("click", () => sendControl("day"));
  $("btn-power-full").addEventListener("click", () => sendControl("turbo"));

  $("tasks-list").addEventListener("click", (evt) => {
    const btn = evt.target.closest("[data-toggle-task]");
    if (!btn) return;
    const taskName = btn.getAttribute("data-toggle-task");
    if (!taskName) return;
    if (expandedTasks.has(taskName)) {
      expandedTasks.delete(taskName);
    } else {
      expandedTasks.add(taskName);
    }
    if (lastData) {
      renderStatus(lastData);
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

  fetchStatus();
})();
