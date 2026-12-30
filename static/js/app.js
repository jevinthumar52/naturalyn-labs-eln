/* Naturalyn Labs ELN — Main SPA Controller */
(function (ns) {
  const appEl = document.getElementById("app");
  const VIS_OPTIONS = ["UV 254 nm", "UV 365 nm", "Ninhydrin", "KMnO4", "Iodine", "CAM"];
  const PROC_SYMBOLS = ["°C", "µL", "µmol", "→", "⇌", "±", "≥", "≤", "α", "β", "δ", "¹H", "¹³C", "N₂", "Ar"];

  const state = {
    user: null,
    sysInfo: {
      app_name: "NATURALYN LABS ELN",
      brand_name: "NATURALYN LABS",
      tagline: "Innovating Nature's Molecules",
      primary_url: window.location.origin,
      is_host_client: true,
    },
    view: "dashboard", // dashboard | project | experiment
    projects: [],
    currentProject: null,
    experiments: [],
    currentBundle: null,
    allUsers: [],
    pollTimer: null,
    autosaveTimer: null,
    tlcDrawer: null,
    stoichTable: null,
    dirty: false,
    isSaving: false,
    pendingResave: false,
    activeVisSelected: null,
    activeExpId: null,
    activeReadOnly: true,
  };

  function clearPolling() {
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
    if (state.autosaveTimer) {
      clearInterval(state.autosaveTimer);
      state.autosaveTimer = null;
    }
  }

  function setAutosaveUi(mode, label) {
    const pill = document.getElementById("autosave-pill");
    if (!pill) return;
    pill.className = `autosave-pill ${mode}`;
    const textEl = pill.querySelector(".autosave-text");
    if (textEl) textEl.textContent = label;
  }

  function markDirty() {
    if (state.activeReadOnly) return;
    state.dirty = true;
    if (!state.isSaving) {
      setAutosaveUi("unsaved", "Unsaved · autosaves in 1s");
    } else {
      state.pendingResave = true;
    }
  }

  function collectEditorPayload() {
    const qEl = document.getElementById("ed-output-qty");
    const uEl = document.getElementById("ed-output-unit");
    if (!qEl || !uEl || !state.stoichTable || !state.tlcDrawer) return null;
    const qRaw = qEl.value;
    const qUnit = uEl.value;
    let qtyG = null;
    if (qRaw !== "" && !isNaN(Number(qRaw))) {
      const qv = Number(qRaw);
      qtyG = qUnit === "mg" ? qv / 1000 : qUnit === "kg" ? qv * 1000 : qv;
    }
    const mwRaw = document.getElementById("ed-output-mw").value;
    return {
      title: document.getElementById("ed-title").value.trim(),
      status: document.getElementById("ed-status").value,
      procedure: document.getElementById("ed-procedure").value,
      observation: document.getElementById("ed-observation").value,
      workup: document.getElementById("ed-workup").value,
      purification: document.getElementById("ed-purification").value,
      output_name: document.getElementById("ed-output-name").value.trim(),
      output_mw: mwRaw !== "" ? Number(mwRaw) : null,
      output_qty_g: qtyG,
      output_qty_unit: qUnit,
      nmr_1h: document.getElementById("ed-nmr1h").value,
      nmr_13c: document.getElementById("ed-nmr13c").value,
      lcms: document.getElementById("ed-lcms").value,
      mp_bp: document.getElementById("ed-mpbp").value.trim(),
      ir_notes: document.getElementById("ed-ir").value.trim(),
      conclusion: document.getElementById("ed-conclusion").value,
      era_level: state.activeEraLevel || "LOW",
      era_notes: document.getElementById("ed-era-notes") ? document.getElementById("ed-era-notes").value.trim() : "",
      reagents: state.stoichTable.getRows(),
      tlc: {
        solvent_system: document.getElementById("tlc-solvent").value.trim(),
        visualization: state.activeVisSelected ? [...state.activeVisSelected].join(", ") : "",
        spots: state.tlcDrawer.getSpots(),
        notes: document.getElementById("tlc-notes").value,
        canvas_data_url: state.tlcDrawer.toPngDataUrl(),
      },
    };
  }

  function updateInventoryBanner(inv) {
    const box = document.getElementById("inventory-ledger-box");
    if (!box || !inv) return;
    box.className = `ledger-banner ${inv.remaining_qty_g < 0 ? "ledger-warn" : ""}`;
    box.innerHTML = `
      <span><b>Live Material Ledger:</b></span>
      <span>Isolated: <b class="mono">${ns.fmtNum(inv.isolated_qty_g, 4)} g</b></span>
      <span>|</span>
      <span>Used: <b class="mono">${ns.fmtNum(inv.used_qty_g, 4)} g</b>
        ${inv.usages && inv.usages.length
          ? ` (${inv.usages.map((u) => `<a href="#" class="mono" data-jump-exp="${u.target_exp_id}">${ns.esc(u.target_exp_code)}</a>: ${ns.fmtNum(u.used_qty_g, 4)} g`).join(", ")})`
          : ""}
      </span>
      <span>|</span>
      <span>Remaining: <b class="mono">${ns.fmtNum(inv.remaining_qty_g, 4)} g</b></span>
    `;
    box.querySelectorAll("[data-jump-exp]").forEach((a) => {
      a.onclick = (e) => {
        e.preventDefault();
        confirmLeaveIfDirty(() => loadExperiment(Number(a.dataset.jumpExp)));
      };
    });
  }

  async function saveActiveExperiment({ isAutosave = false } = {}) {
    if (state.view !== "experiment" || state.activeReadOnly || !state.activeExpId) return true;
    const payload = collectEditorPayload();
    if (!payload) return true;
    if (state.isSaving) {
      state.pendingResave = true;
      return false;
    }

    const expId = state.activeExpId;
    state.isSaving = true;
    state.dirty = false;
    state.pendingResave = false;
    setAutosaveUi("saving", isAutosave ? "Autosaving…" : "Saving…");

    const manualBtn = document.getElementById("save-exp-btn");
    if (!isAutosave && manualBtn) {
      manualBtn.disabled = true;
      manualBtn.textContent = "Saving…";
    }

    try {
      const url = isAutosave ? `/api/experiments/${expId}?autosave=1` : `/api/experiments/${expId}`;
      const updated = await ns.api(url, { method: "PUT", body: payload });
      state.currentBundle = updated;

      // Only touch live readouts in place so focus & scroll never jump
      const timeStr = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
      if (state.pendingResave || state.dirty) {
        setAutosaveUi("unsaved", "Unsaved · autosaving…");
      } else {
        setAutosaveUi("saved", `Autosaved · ${timeStr}`);
      }
      const lastSavedEl = document.getElementById("ed-last-saved");
      if (lastSavedEl && updated.experiment) {
        lastSavedEl.textContent = `Last saved: ${ns.fmtDateTime(updated.experiment.updated_at)}`;
      }
      const yieldEl = document.getElementById("ed-yield-display");
      if (yieldEl && updated.experiment) {
        yieldEl.textContent = updated.experiment.output_yield_pct !== null
          ? `${ns.fmtNum(updated.experiment.output_yield_pct, 1)}%`
          : "—";
      }
      if (updated.inventory) updateInventoryBanner(updated.inventory);

      if (!isAutosave) {
        ns.toast(`Saved ${updated.experiment.exp_code}`, "success", 2200);
      }
      return true;
    } catch (err) {
      state.dirty = true;
      setAutosaveUi("error", "Save failed · retrying");
      if (!isAutosave) ns.toast(err.message, "error");
      return false;
    } finally {
      state.isSaving = false;
      if (!isAutosave && manualBtn && !state.activeReadOnly) {
        manualBtn.disabled = false;
        manualBtn.textContent = "Save Now";
      }
      if (state.pendingResave) {
        state.dirty = true;
      }
    }
  }

  window.addEventListener("beforeunload", (e) => {
    if ((state.dirty || state.isSaving) && state.view === "experiment" && !state.activeReadOnly) {
      e.preventDefault();
      e.returnValue = "";
    }
  });

  async function init() {
    try {
      state.sysInfo = await ns.api("/api/system/info");
    } catch {
      /* ignore */
    }
    const authStatus = await ns.api("/api/auth/status");
    if (authStatus.needs_setup) {
      renderSetupView();
      return;
    }
    try {
      const me = await ns.api("/api/auth/me");
      state.user = me.user;
      await loadDashboard();
    } catch {
      renderLoginView(authStatus.users || []);
    }
  }

  function topbarHtml() {
    const u = state.user;
    return `
      <div class="topbar-shell">
        <header class="topbar">
          <div class="brand" id="nav-home">
            <div class="brand-mark-wrap">
              <img class="brand-mark-img" src="/static/img/naturalyn-mark.png" alt="NATURALYN LABS" />
            </div>
            <div class="brand-text">
              <span class="brand-name">${ns.esc(state.sysInfo.brand_name || "NATURALYN LABS")}</span>
              <span class="brand-sub">Electronic Lab Notebook</span>
            </div>
          </div>
          <div class="topbar-right">
            <button type="button" class="wifi-pill" id="copy-wifi-url" title="Click to copy office Wi-Fi URL for team laptops">
              Wi-Fi: ${ns.esc(state.sysInfo.primary_url)}
            </button>
            <button type="button" class="btn btn-ghost btn-sm" id="nav-full-backup" title="Download full SQLite + attachments backup">
              Full Backup
            </button>
            ${u && u.role === "Admin" ? `<button type="button" class="btn btn-ghost btn-sm" id="nav-admin-users">Users</button>` : ""}
            ${u ? `
              <span class="user-chip">
                ${ns.esc(u.full_name)} <span class="role-tag">${ns.esc(u.role)}</span>
              </span>
              <button type="button" class="btn btn-ghost btn-sm" id="nav-logout">Sign Out</button>
            ` : ""}
          </div>
        </header>
      </div>
    `;
  }

  function brandFooterHtml() {
    return `<div class="app-brand-footer"><b>${ns.esc(state.sysInfo.brand_name || "NATURALYN LABS")}</b> &nbsp;&middot;&nbsp; ${ns.esc(state.sysInfo.tagline || "Innovating Nature's Molecules")}</div>`;
  }

  function bindTopbar() {
    const home = document.getElementById("nav-home");
    if (home) home.onclick = () => confirmLeaveIfDirty(() => loadDashboard());
    const wifi = document.getElementById("copy-wifi-url");
    if (wifi) wifi.onclick = () => ns.copyText(state.sysInfo.primary_url);
    const fb = document.getElementById("nav-full-backup");
    if (fb) fb.onclick = () => {
      ns.toast("Preparing full WAL-safe backup zip...", "info", 2500);
      ns.downloadUrl("/api/backups/full");
    };
    const au = document.getElementById("nav-admin-users");
    if (au) au.onclick = () => openUsersModal();
    const lo = document.getElementById("nav-logout");
    if (lo) lo.onclick = () => confirmLeaveIfDirty(async () => {
      clearPolling();
      await ns.api("/api/auth/logout", { method: "POST" });
      state.user = null;
      const st = await ns.api("/api/auth/status");
      renderLoginView(st.users || []);
    });
  }

  async function confirmLeaveIfDirty(fn) {
    if (state.view === "experiment" && !state.activeReadOnly && (state.dirty || state.isSaving)) {
      const ok = await saveActiveExperiment({ isAutosave: true });
      if (!ok && !confirm("Latest autosave has not completed yet. Leave without waiting?")) return;
    }
    state.dirty = false;
    fn();
  }

  /* ================= SETUP & LOGIN ================= */

  function renderSetupView() {
    clearPolling();
    appEl.innerHTML = `
      <div class="auth-wrap">
        <div class="auth-card">
          <div class="auth-head">
            <img class="auth-logo-img" src="/static/img/naturalyn-logo.png" alt="NaturaLyn Labs — Innovating Nature's Molecules" />
            <h1>First-Time Lab Setup</h1>
            <p>Create the initial <b>Admin</b> account to launch your Electronic Lab Notebook.</p>
          </div>
          <form id="setup-form">
            <div class="field">
              <label>Full Name</label>
              <input type="text" id="su-name" required placeholder="e.g. Dr. Priya Sharma" />
            </div>
            <div class="field-row">
              <div class="field">
                <label>Initials</label>
                <input type="text" id="su-init" required maxlength="10" placeholder="e.g. PS" style="text-transform:uppercase;" />
              </div>
              <div class="field">
                <label>PIN (4–6 digits)</label>
                <input type="password" id="su-pin" required pattern="\\d{4,6}" inputmode="numeric" placeholder="1234" />
              </div>
            </div>
            <button type="submit" class="btn btn-primary" style="width:100%;margin-top:8px;">Create Admin &amp; Enter Lab</button>
          </form>
        </div>
        <div class="auth-footer-wifi">Office Wi-Fi Access: ${ns.esc(state.sysInfo.primary_url)}</div>
      </div>
    `;
    document.getElementById("setup-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const res = await ns.api("/api/auth/setup", {
          method: "POST",
          body: {
            full_name: document.getElementById("su-name").value.trim(),
            initials: document.getElementById("su-init").value.trim().toUpperCase(),
            pin: document.getElementById("su-pin").value.trim(),
          },
        });
        state.user = res.user;
        ns.toast("Admin account created!", "success");
        await loadDashboard();
      } catch (err) {
        ns.toast(err.message, "error");
      }
    };
  }

  function renderLoginView(users = []) {
    clearPolling();
    appEl.innerHTML = `
      <div class="auth-wrap">
        <div class="auth-card">
          <div class="auth-head">
            <img class="auth-logo-img" src="/static/img/naturalyn-logo.png" alt="NaturaLyn Labs — Innovating Nature's Molecules" />
            <h1>Electronic Lab Notebook</h1>
            <p>Sign in with your Name or Initials and 4–6 digit PIN.</p>
          </div>
          ${users.length ? `
            <div class="field">
              <label>Quick Select</label>
              <div class="user-picker">
                ${users.map((u) => `<button type="button" class="user-pill" data-init="${ns.esc(u.initials)}">${ns.esc(u.full_name)} (${ns.esc(u.initials)})</button>`).join("")}
              </div>
            </div>
          ` : ""}
          <form id="login-form">
            <div class="field">
              <label>Full Name or Initials</label>
              <input type="text" id="lg-ident" required placeholder="e.g. PS or Dr. Priya Sharma" autocomplete="username" />
            </div>
            <div class="field">
              <label>PIN (4–6 digits)</label>
              <input type="password" id="lg-pin" required pattern="\\d{4,6}" inputmode="numeric" placeholder="••••" autocomplete="current-password" />
            </div>
            <button type="submit" class="btn btn-primary" style="width:100%;margin-top:8px;">Sign In</button>
          </form>
        </div>
        <div class="auth-footer-wifi">Office Wi-Fi Access: ${ns.esc(state.sysInfo.primary_url)}</div>
      </div>
    `;
    appEl.querySelectorAll(".user-pill").forEach((pill) => {
      pill.onclick = () => {
        appEl.querySelectorAll(".user-pill").forEach((p) => p.classList.remove("active"));
        pill.classList.add("active");
        document.getElementById("lg-ident").value = pill.dataset.init;
        document.getElementById("lg-pin").focus();
      };
    });
    document.getElementById("login-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const res = await ns.api("/api/auth/login", {
          method: "POST",
          body: {
            identifier: document.getElementById("lg-ident").value.trim(),
            pin: document.getElementById("lg-pin").value.trim(),
          },
        });
        state.user = res.user;
        await loadDashboard();
      } catch (err) {
        ns.toast(err.message, "error");
      }
    };
  }

  /* ================= ADMIN USERS MODAL ================= */

  async function openUsersModal() {
    const data = await ns.api("/api/auth/users");
    const users = data.users || [];
    ns.openModal({
      title: "Manage Lab Users (Admin)",
      wide: true,
      bodyHtml: `
        <form id="new-user-form" style="background:var(--surface-alt);border:1px solid var(--border);border-radius:6px;padding:12px;margin-bottom:14px;">
          <b style="display:block;margin-bottom:8px;">Add New Chemist / Admin</b>
          <div class="field-row">
            <input type="text" id="nu-name" placeholder="Full Name" required />
            <input type="text" id="nu-init" placeholder="Initials (e.g. RK)" maxlength="10" required style="text-transform:uppercase;" />
            <input type="password" id="nu-pin" placeholder="PIN (4-6 digits)" pattern="\\d{4,6}" required />
            <select id="nu-role">
              <option value="Chemist">Chemist</option>
              <option value="Admin">Admin</option>
            </select>
          </div>
          <button type="submit" class="btn btn-primary btn-sm mt-1">+ Add User</button>
        </form>
        <table class="data-table">
          <thead>
            <tr><th>Name</th><th>Initials</th><th>Role</th><th>Exps</th><th>Status</th><th>Actions</th></tr>
          </thead>
          <tbody>
            ${users.map((u) => `
              <tr>
                <td><b>${ns.esc(u.full_name)}</b></td>
                <td class="mono">${ns.esc(u.initials)}</td>
                <td>${ns.esc(u.role)}</td>
                <td class="mono">${u.experiment_count || 0}</td>
                <td><span class="badge ${u.is_active ? "badge-active" : "badge-archived"}">${u.is_active ? "Active" : "Inactive"}</span></td>
                <td>
                  <button type="button" class="btn btn-xs" data-reset-pin="${u.id}">Reset PIN</button>
                  <button type="button" class="btn btn-xs" data-toggle-role="${u.id}" data-role="${u.role}">${u.role === "Admin" ? "Make Chemist" : "Make Admin"}</button>
                  <button type="button" class="btn btn-xs" data-toggle-active="${u.id}" data-active="${u.is_active}">${u.is_active ? "Deactivate" : "Reactivate"}</button>
                </td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      `,
      onMount: (root) => {
        root.querySelector("#new-user-form").onsubmit = async (e) => {
          e.preventDefault();
          try {
            await ns.api("/api/auth/users", {
              method: "POST",
              body: {
                full_name: root.querySelector("#nu-name").value.trim(),
                initials: root.querySelector("#nu-init").value.trim().toUpperCase(),
                pin: root.querySelector("#nu-pin").value.trim(),
                role: root.querySelector("#nu-role").value,
              },
            });
            ns.toast("User account created.", "success");
            openUsersModal();
          } catch (err) {
            ns.toast(err.message, "error");
          }
        };
        root.querySelectorAll("[data-reset-pin]").forEach((btn) => {
          btn.onclick = async () => {
            const pin = prompt("Enter new 4-6 digit PIN:");
            if (!pin) return;
            try {
              await ns.api(`/api/auth/users/${btn.dataset.resetPin}`, { method: "PATCH", body: { pin: pin.trim() } });
              ns.toast("PIN updated.", "success");
            } catch (err) { ns.toast(err.message, "error"); }
          };
        });
        root.querySelectorAll("[data-toggle-role]").forEach((btn) => {
          btn.onclick = async () => {
            const nextRole = btn.dataset.role === "Admin" ? "Chemist" : "Admin";
            try {
              await ns.api(`/api/auth/users/${btn.dataset.toggleRole}`, { method: "PATCH", body: { role: nextRole } });
              ns.toast(`Role changed to ${nextRole}.`, "success");
              openUsersModal();
            } catch (err) { ns.toast(err.message, "error"); }
          };
        });
        root.querySelectorAll("[data-toggle-active]").forEach((btn) => {
          btn.onclick = async () => {
            const nextActive = btn.dataset.active !== "1";
            try {
              await ns.api(`/api/auth/users/${btn.dataset.toggleActive}`, { method: "PATCH", body: { is_active: nextActive } });
              ns.toast(nextActive ? "User reactivated." : "User deactivated.", "success");
              openUsersModal();
            } catch (err) { ns.toast(err.message, "error"); }
          };
        });
      },
    });
  }

  /* ================= PROJECT DASHBOARD ================= */

  async function loadDashboard() {
    clearPolling();
    state.view = "dashboard";
    state.currentProject = null;
    state.currentBundle = null;
    const data = await ns.api("/api/projects");
    state.projects = data.projects || [];
    const isAdmin = state.user.role === "Admin";

    appEl.innerHTML = `
      ${topbarHtml()}
      <main class="container">
        <div class="page-header">
          <div>
            <h1 class="page-title">Project Lab Notebooks (LNBs)</h1>
            <p class="page-sub">Select a project notebook or back up individual client deliverables.</p>
          </div>
          <div class="header-actions">
            ${isAdmin
              ? `<button type="button" class="btn btn-primary" id="new-proj-btn">+ New Project LNB</button>`
              : `<span class="muted small">Ask an Admin to create or archive project LNBs.</span>`}
          </div>
        </div>
        ${state.projects.length ? `
          <div class="card-grid">
            ${state.projects.map((p) => `
              <div class="proj-card ${p.status === "Archived" ? "archived" : ""}">
                <div class="proj-card-head">
                  <span class="proj-code">${ns.esc(p.code_prefix)}</span>
                  <span class="badge ${p.status === "Active" ? "badge-active" : "badge-archived"}">${ns.esc(p.status)}</span>
                </div>
                <div>
                  <h3 class="proj-name">${ns.esc(p.name)}</h3>
                  <div class="proj-client">Client: ${ns.esc(p.client_name || "Internal")}</div>
                </div>
                <div class="proj-desc">${ns.esc(p.description || "No description provided.")}</div>
                <div class="proj-meta">
                  <span><b>${p.experiment_count || 0}</b> experiments</span>
                  <span><b>${p.approved_count || 0}</b> QC approved</span>
                </div>
                <div class="proj-actions">
                  <button type="button" class="btn btn-primary btn-sm" data-open-proj="${p.id}">Open LNB</button>
                  <button type="button" class="btn btn-sm" data-backup-proj="${p.id}">Backup This LNB</button>
                  ${isAdmin ? `
                    <button type="button" class="btn btn-sm" data-toggle-proj="${p.id}" data-status="${ns.esc(p.status)}">
                      ${p.status === "Active" ? "Archive" : "Restore"}
                    </button>
                  ` : ""}
                </div>
              </div>
            `).join("")}
          </div>
        ` : `
          <div class="empty-state">
            <h3>No Project LNBs Yet</h3>
            <p>${isAdmin ? "Click <b>+ New Project LNB</b> to create your first client notebook." : "An Admin needs to create a Project LNB first."}</p>
          </div>
        `}
      </main>
      ${brandFooterHtml()}
    `;
    bindTopbar();

    const npBtn = document.getElementById("new-proj-btn");
    if (npBtn) npBtn.onclick = () => openNewProjectModal();

    appEl.querySelectorAll("[data-open-proj]").forEach((b) => {
      b.onclick = () => loadProject(Number(b.dataset.openProj));
    });
    appEl.querySelectorAll("[data-backup-proj]").forEach((b) => {
      b.onclick = () => {
        ns.toast("Building project LNB backup zip...", "info", 2400);
        ns.downloadUrl(`/api/projects/${b.dataset.backupProj}/backup`);
      };
    });
    appEl.querySelectorAll("[data-toggle-proj]").forEach((b) => {
      b.onclick = async () => {
        const nextStatus = b.dataset.status === "Active" ? "Archived" : "Active";
        try {
          await ns.api(`/api/projects/${b.dataset.toggleProj}`, { method: "PATCH", body: { status: nextStatus } });
          ns.toast(`Project set to ${nextStatus}.`, "success");
          loadDashboard();
        } catch (err) {
          ns.toast(err.message, "error");
        }
      };
    });
  }

  function openNewProjectModal() {
    ns.openModal({
      title: "Create New Project LNB",
      bodyHtml: `
        <form id="proj-form">
          <div class="field-row">
            <div class="field">
              <label>Project Name *</label>
              <input type="text" id="pf-name" required placeholder="e.g. Chiral Intermediate Series" />
            </div>
            <div class="field">
              <label>Project Code Prefix *</label>
              <input type="text" id="pf-code" required maxlength="10" placeholder="e.g. CHI" style="text-transform:uppercase;font-family:var(--mono);" />
            </div>
          </div>
          <div class="field">
            <label>Client Name</label>
            <input type="text" id="pf-client" placeholder="e.g. Acme Pharma Pvt Ltd" />
          </div>
          <div class="field">
            <label>Description</label>
            <textarea id="pf-desc" rows="3" placeholder="Brief scope, target series, or deliverables..."></textarea>
          </div>
        </form>
      `,
      footHtml: `
        <button type="button" class="btn" id="pf-cancel">Cancel</button>
        <button type="button" class="btn btn-primary" id="pf-save">Create Project LNB</button>
      `,
      onMount: (root, close) => {
        root.querySelector("#pf-cancel").onclick = close;
        root.querySelector("#pf-save").onclick = async () => {
          try {
            await ns.api("/api/projects", {
              method: "POST",
              body: {
                name: root.querySelector("#pf-name").value.trim(),
                code_prefix: root.querySelector("#pf-code").value.trim().toUpperCase(),
                client_name: root.querySelector("#pf-client").value.trim(),
                description: root.querySelector("#pf-desc").value.trim(),
              },
            });
            close();
            ns.toast("Project LNB created.", "success");
            loadDashboard();
          } catch (err) {
            ns.toast(err.message, "error");
          }
        };
      },
    });
  }

  /* ================= PROJECT EXPERIMENT LIST ================= */

  async function loadProject(projectId, filterQ = "", filterType = "") {
    clearPolling();
    state.view = "project";
    const [projRes, expRes] = await Promise.all([
      ns.api(`/api/projects/${projectId}`),
      ns.api(`/api/projects/${projectId}/experiments?q=${encodeURIComponent(filterQ)}&exp_type=${encodeURIComponent(filterType)}`),
    ]);
    state.currentProject = projRes.project;
    state.experiments = expRes.experiments || [];
    const p = state.currentProject;

    appEl.innerHTML = `
      ${topbarHtml()}
      <main class="container">
        <div class="page-header">
          <div>
            <button type="button" class="btn btn-sm" id="back-dash-btn" style="margin-bottom:8px;">&larr; All Projects</button>
            <h1 class="page-title">
              <span class="proj-code" style="font-size:15px;vertical-align:middle;margin-right:6px;">${ns.esc(p.code_prefix)}</span>
              ${ns.esc(p.name)}
              <span class="badge ${p.status === "Active" ? "badge-active" : "badge-archived"}" style="vertical-align:middle;margin-left:6px;">${ns.esc(p.status)}</span>
            </h1>
            <p class="page-sub">Client: ${ns.esc(p.client_name || "Internal")} ${p.description ? ` — ${ns.esc(p.description)}` : ""}</p>
          </div>
          <div class="header-actions">
            <button type="button" class="btn btn-sm" id="proj-backup-btn">Backup This LNB</button>
            <button type="button" class="btn btn-primary" id="new-exp-btn" ${p.status !== "Active" ? "disabled" : ""}>+ New Experiment</button>
          </div>
        </div>

        <div class="toolbar">
          <input type="text" id="exp-search" placeholder="Search code, title, product, or scientist..." value="${ns.esc(filterQ)}" />
          <select id="exp-type-filter" style="max-width:170px;">
            <option value="" ${filterType === "" ? "selected" : ""}>All Types</option>
            <option value="T" ${filterType === "T" ? "selected" : ""}>Target (T)</option>
            <option value="INT" ${filterType === "INT" ? "selected" : ""}>Intermediate (INT)</option>
          </select>
          <span class="muted small" style="margin-left:auto;"><b>${state.experiments.length}</b> shown</span>
        </div>

        ${state.experiments.length ? `
          <div class="exp-list">
            ${state.experiments.map((e) => `
              <div class="exp-row type-${ns.esc(e.exp_type)}" data-exp-id="${e.id}">
                <div>
                  <div class="exp-row-code">${ns.esc(e.exp_code)}</div>
                  <div class="exp-row-title">${ns.esc(e.title || e.output_name || "Untitled Experiment")}</div>
                  <div class="exp-row-badges">
                    <span class="badge-author">Created by: ${ns.esc(e.author_name)} | Date: ${ns.fmtDate(e.created_at)}</span>
                    <span class="badge badge-navy">${ns.esc(e.status)}</span>
                    <span class="badge ${e.era_level === "HIGH" ? "badge-era-high" : "badge-era-low"}">ERA: ${ns.esc(e.era_level || "LOW")}</span>
                    <span class="badge ${ns.qcBadgeClass(e.qc_status)}">QC: ${ns.esc(e.qc_status)}</span>
                    ${e.author_id !== state.user.id ? `<span class="badge badge-archived">Read-Only</span>` : ""}
                  </div>
                </div>
                <div class="exp-row-stats">
                  <div class="stat-box">
                    <div class="muted" style="font-size:11px;">Output</div>
                    <div class="stat-val">${e.output_qty_g !== null ? ns.fmtNum(e.output_qty_g, 3) + " g" : "—"}</div>
                  </div>
                  <div class="stat-box">
                    <div class="muted" style="font-size:11px;">Yield</div>
                    <div class="stat-val" style="color:var(--teal);">${e.output_yield_pct !== null ? ns.fmtNum(e.output_yield_pct, 1) + "%" : "—"}</div>
                  </div>
                  <div class="stat-box">
                    <div class="muted" style="font-size:11px;">Remaining</div>
                    <div class="stat-val" style="color:${e.remaining_qty_g < 0 ? "#b91c1c" : "var(--navy)"};">
                      ${e.output_qty_g !== null ? ns.fmtNum(e.remaining_qty_g, 3) + " g" : "—"}
                    </div>
                  </div>
                </div>
              </div>
            `).join("")}
          </div>
        ` : `
          <div class="empty-state">
            <h3>No Experiments Found</h3>
            <p>Click <b>+ New Experiment</b> to generate the next atomic page number.</p>
          </div>
        `}
      </main>
      ${brandFooterHtml()}
    `;
    bindTopbar();

    document.getElementById("back-dash-btn").onclick = () => loadDashboard();
    document.getElementById("proj-backup-btn").onclick = () => {
      ns.toast("Building project LNB backup zip...", "info", 2400);
      ns.downloadUrl(`/api/projects/${p.id}/backup`);
    };
    document.getElementById("new-exp-btn").onclick = () => openNewExperimentModal(p);

    const searchInp = document.getElementById("exp-search");
    const typeSel = document.getElementById("exp-type-filter");
    let timer = null;
    searchInp.oninput = () => {
      clearTimeout(timer);
      timer = setTimeout(() => loadProject(p.id, searchInp.value, typeSel.value), 250);
    };
    typeSel.onchange = () => loadProject(p.id, searchInp.value, typeSel.value);

    appEl.querySelectorAll(".exp-row[data-exp-id]").forEach((row) => {
      row.onclick = () => loadExperiment(Number(row.dataset.expId));
    });
  }

  async function openNewExperimentModal(project) {
    let nextPageStr = "001";
    try {
      const np = await ns.api(`/api/projects/${project.id}/next-page`);
      if (np && np.next_page_str) nextPageStr = np.next_page_str;
    } catch {
      nextPageStr = "XXX";
    }
    ns.openModal({
      title: `New Experiment in ${project.code_prefix}`,
      bodyHtml: `
        <div class="field-row">
          <div class="field">
            <label>Type</label>
            <select id="ne-type">
              <option value="T">T — Target</option>
              <option value="INT">INT — Intermediate</option>
            </select>
          </div>
          <div class="field">
            <label>Target No. (4 digits)</label>
            <input type="text" id="ne-target" value="0001" maxlength="4" pattern="\\d{1,4}" class="mono" />
          </div>
          <div class="field">
            <label>Step Code (e.g. A1, B2)</label>
            <input type="text" id="ne-step" value="A1" maxlength="8" style="text-transform:uppercase;" class="mono" />
          </div>
        </div>
        <div class="field">
          <label>Experiment Title (optional)</label>
          <input type="text" id="ne-title" placeholder="e.g. Amide coupling of Acid 1 with Amine 2" />
        </div>
        <div class="field">
          <label>Next Experiment ID (auto-incremented page in ${ns.esc(project.code_prefix)})</label>
          <div class="id-preview" id="ne-preview">${ns.esc(project.code_prefix)}-T-0001-A1-${ns.esc(nextPageStr)}</div>
        </div>
      `,
      footHtml: `
        <button type="button" class="btn" id="ne-cancel">Cancel</button>
        <button type="button" class="btn btn-primary" id="ne-create">Create Experiment</button>
      `,
      onMount: (root, close) => {
        const updatePreview = () => {
          const t = root.querySelector("#ne-type").value;
          const rawNum = root.querySelector("#ne-target").value.replace(/\D/g, "") || "1";
          const tgt = rawNum.padStart(4, "0").slice(-4);
          const step = (root.querySelector("#ne-step").value.trim().toUpperCase() || "A1").replace(/[^A-Z0-9]/g, "");
          root.querySelector("#ne-preview").textContent = `${project.code_prefix}-${t}-${tgt}-${step}-${nextPageStr}`;
        };
        root.querySelector("#ne-type").onchange = updatePreview;
        root.querySelector("#ne-target").oninput = updatePreview;
        root.querySelector("#ne-step").oninput = updatePreview;
        root.querySelector("#ne-cancel").onclick = close;
        root.querySelector("#ne-create").onclick = async () => {
          try {
            const bundle = await ns.api("/api/experiments", {
              method: "POST",
              body: {
                project_id: project.id,
                exp_type: root.querySelector("#ne-type").value,
                target_no: root.querySelector("#ne-target").value.trim(),
                step_code: root.querySelector("#ne-step").value.trim().toUpperCase(),
                title: root.querySelector("#ne-title").value.trim(),
              },
            });
            close();
            ns.toast(`Created ${bundle.experiment.exp_code}`, "success");
            await loadExperiment(bundle.experiment.id);
          } catch (err) {
            ns.toast(err.message, "error");
          }
        };
      },
    });
  }

  /* ================= EXPERIMENT EDITOR ================= */

  async function loadExperiment(expId) {
    clearPolling();
    state.view = "experiment";
    const [bundle, usersRes] = await Promise.all([
      ns.api(`/api/experiments/${expId}`),
      ns.api("/api/auth/users"),
    ]);
    state.allUsers = usersRes.users || [];
    renderExperimentEditor(bundle);
  }

  function renderExperimentEditor(bundle) {
    clearPolling();
    state.view = "experiment";
    state.currentBundle = bundle;
    state.dirty = false;
    const exp = bundle.experiment;
    const tlc = bundle.tlc || { solvent_system: "", visualization: "", spots: [], notes: "" };
    const atts = bundle.attachments || [];
    const inv = bundle.inventory || { isolated_qty_g: 0, used_qty_g: 0, remaining_qty_g: 0, usages: [] };
    const audit = bundle.audit_log || [];
    const isOwner = Boolean(bundle.is_owner ?? (exp.author_id === state.user.id));
    const readOnly = !isOwner;
    const dis = readOnly ? "disabled" : "";
    const isAdmin = state.user.role === "Admin";

    const visSelected = new Set((tlc.visualization || "").split(",").map((s) => s.trim()).filter(Boolean));
    state.activeVisSelected = visSelected;
    state.activeExpId = exp.id;
    state.activeReadOnly = readOnly;
    state.activeEraLevel = (exp.era_level || "LOW").toUpperCase() === "HIGH" ? "HIGH" : "LOW";
    state.eraManualOverride = false;
    state.isSaving = false;
    state.pendingResave = false;
    const unit = exp.output_qty_unit || "g";
    const displayOutputQty = exp.output_qty_g !== null && exp.output_qty_g !== undefined
      ? (unit === "mg" ? Number(exp.output_qty_g) * 1000 : unit === "kg" ? Number(exp.output_qty_g) / 1000 : Number(exp.output_qty_g))
      : "";

    const schemeUrl = exp.scheme_img_path ? `/api/experiments/${exp.id}/scheme-file/image?v=${exp.scheme_img_mtime || Date.now()}` : null;
    const tlcPhotoUrl = tlc.photo_path ? `/api/experiments/${exp.id}/tlc-photo?v=${Date.now()}` : null;

    appEl.innerHTML = `
      ${topbarHtml()}
      <main class="container">
        <div class="editor-topbar">
          <div class="editor-id-block">
            <div class="flex-gap">
              <button type="button" class="btn btn-sm" id="back-proj-btn">&larr; ${ns.esc(exp.project_code)}</button>
              <span class="editor-exp-code">${ns.esc(exp.exp_code)}</span>
              <button type="button" class="era-toggle-btn ${state.activeEraLevel === "HIGH" ? "high" : "low"}" id="era-header-btn" title="Click to toggle ERA Risk Level (LOW / HIGH)" ${dis}>
                ${state.activeEraLevel === "HIGH" ? "&#9888; ERA: HIGH" : "ERA: LOW"}
              </button>
              <span class="badge ${ns.qcBadgeClass(exp.qc_status)}">QC: ${ns.esc(exp.qc_status)}</span>
            </div>
            <div class="flex-gap">
              <span class="badge-author">Created by: ${ns.esc(exp.author_name)} | Date: ${ns.fmtDate(exp.created_at)}</span>
              ${!readOnly ? `
                <span class="autosave-pill saved" id="autosave-pill" title="Experiments automatically save every 1 second">
                  <span class="autosave-dot"></span>
                  <span class="autosave-text">Autosave ON &middot; 1s</span>
                </span>
              ` : ""}
              <span class="muted small" id="ed-last-saved">Last saved: ${ns.fmtDateTime(exp.updated_at)}</span>
            </div>
          </div>
          <div class="header-actions">
            <select id="ed-status" ${dis} style="width:136px;">
              ${["In Progress", "Completed", "On Hold", "Failed"].map((s) => `<option value="${s}" ${exp.status === s ? "selected" : ""}>${s}</option>`).join("")}
            </select>
            <button type="button" class="btn btn-navy btn-sm" id="export-pdf-btn">Export Client PDF</button>
            <button type="button" class="btn btn-primary btn-sm" id="save-exp-btn" ${dis}>Save Now</button>
            <button type="button" class="btn btn-danger btn-sm" id="delete-exp-btn" ${dis}>Delete</button>
          </div>
        </div>

        ${readOnly ? `
          <div class="readonly-banner">
            <span>Read-Only: Created by ${ns.esc(exp.author_name)}.</span>
            <span class="small">Editing, saving, and deleting are disabled. You may still reference its isolated output as a starting material in your own experiment.</span>
          </div>
        ` : ""}

        <nav class="editor-nav">
          <a href="#sec-scheme">1. Reaction Scheme</a>
          <a href="#sec-stoich">2. Stoichiometry</a>
          <a href="#sec-proc">3. Procedure</a>
          <a href="#sec-tlc">4. TLC Plate</a>
          <a href="#sec-output">5. Workup &amp; Output</a>
          <a href="#sec-analytical">6. Analytical &amp; Attachments</a>
          <a href="#sec-qc">7. Admin QC &amp; Audit</a>
        </nav>

        <div class="field" style="margin-bottom:14px;">
          <input type="text" id="ed-title" value="${ns.esc(exp.title)}" placeholder="Experiment Title (e.g., Suzuki coupling of Aryl Bromide with Boronic Acid)" ${dis} style="font-size:15px;font-weight:600;padding:10px 12px;" />
        </div>

        <!-- 1. REACTION SCHEME -->
        <section class="section-card" id="sec-scheme">
          <div class="section-head">
            <h2><span class="section-num">1</span> Reaction Scheme (Editable ChemDraw Workflow)</h2>
            <span class="muted small" id="scheme-watch-status">${exp.scheme_cdxml_path ? "Watching for ChemDraw saves" : "Paste image (Ctrl+V) from ChemDraw or drag & drop"}</span>
          </div>
          <div class="section-body">
            <div class="scheme-grid">
              <div class="dropzone" id="scheme-img-zone" tabindex="0">
                ${schemeUrl
                  ? `<img id="scheme-preview-img" src="${schemeUrl}" alt="Reaction Scheme" />`
                  : `<div style="font-size:14.5px;font-weight:800;color:var(--forest);">Copy in ChemDraw (Ctrl+C), then Paste here</div>
                     <div class="small">Supports native ChemDraw EMF/CDX/CDXML paste, PNG/SVG paste, or drag &amp; drop</div>`}
                ${!readOnly ? `
                  <div class="flex-gap mt-1" style="justify-content:center;">
                    <button type="button" class="btn btn-primary btn-sm" id="paste-chemdraw-btn">Paste from ChemDraw</button>
                    <label class="btn btn-sm" style="cursor:pointer;">
                      Choose Image <input type="file" id="scheme-img-input" accept="image/png,image/jpeg,image/svg+xml,image/webp,image/bmp" hidden />
                    </label>
                  </div>
                ` : ""}
              </div>
              <div class="cdxml-panel">
                <b>Editable ChemDraw Source (.cdxml / .cdx)</b>
                <div class="cdxml-file-name" id="cdxml-name-box">${ns.esc(exp.scheme_cdxml_name || "No .cdxml / .cdx file attached")}</div>
                <div class="flex-gap">
                  <button type="button" class="btn btn-primary btn-sm" id="open-chemdraw-btn" ${exp.scheme_cdxml_path ? "" : "disabled"}>Edit in ChemDraw</button>
                  ${exp.scheme_cdxml_path ? `<a class="btn btn-sm" href="/api/experiments/${exp.id}/scheme-file/cdxml" download>Download</a>` : ""}
                </div>
                ${!readOnly ? `
                  <div class="dropzone" id="cdxml-dropzone" style="min-height:84px;padding:10px;">
                    <div class="small">Drop <b>.cdxml</b> or <b>.cdx</b> here</div>
                    <label class="btn btn-xs" style="cursor:pointer;">
                      Upload File <input type="file" id="cdxml-file-input" accept=".cdxml,.cdx" hidden />
                    </label>
                  </div>
                ` : ""}
                <div class="muted" style="font-size:11.5px;">
                  ${state.sysInfo.is_host_client
                    ? "Host PC detected: clicking <b>Edit in ChemDraw</b> opens the file directly in your installed ChemDraw app."
                    : "Client laptop detected: download the .cdxml/.cdx to edit locally, then re-upload or paste the updated image."}
                </div>
              </div>
            </div>
          </div>
        </section>

        <!-- 2. STOICHIOMETRY TABLE -->
        <section class="section-card" id="sec-stoich">
          <div class="section-head">
            <h2><span class="section-num">2</span> Stoichiometry &amp; Calculation Table</h2>
            ${!readOnly ? `<button type="button" class="btn btn-primary btn-sm" id="add-reagent-btn">+ Add Reagent</button>` : ""}
          </div>
          <div class="section-body">
            <div class="table-wrap">
              <table class="stoich-table">
                <thead>
                  <tr>
                    <th style="width:36px;text-align:center;" title="Limiting Reagent (1.00 eq)">LR</th>
                    <th>Chemical Name</th>
                    <th>Role</th>
                    <th>Qty</th>
                    <th>Unit</th>
                    <th>Density (opt.)</th>
                    <th>MW</th>
                    <th>mmol</th>
                    <th>eq / V</th>
                    <th>Source</th>
                    <th style="width:34px;"></th>
                  </tr>
                </thead>
                <tbody id="stoich-tbody"></tbody>
              </table>
            </div>
            <div class="muted small mt-1">
              <b>Starting Material (LR):</b> Qty &amp; MW &rarr; mmol (eq = 1). &nbsp;|&nbsp;
              <b>Reagents:</b> choose mode (<code>Std MW</code>, <code>Soln M</code> e.g. n-BuLi 1.6M, <code>Purity % w/w</code> e.g. NaH 60%, <code>Cat % w/w</code> e.g. Pd/C). &nbsp;|&nbsp;
              <b>Solvent:</b> enter <b>V</b> (20 = 20 mL per 1 g SM).
            </div>
            <div class="era-bar ${state.activeEraLevel === "HIGH" ? "high" : ""}" id="era-bar">
              <button type="button" class="era-toggle-btn ${state.activeEraLevel === "HIGH" ? "high" : "low"}" id="era-bar-btn" ${dis}>
                ${state.activeEraLevel === "HIGH" ? "&#9888; ERA: HIGH" : "ERA: LOW"}
              </button>
              <input type="text" id="ed-era-notes" value="${ns.esc(exp.era_notes || "")}" placeholder="ERA Safety Notes / Controls (auto-flags Pd/C, LiAlH4, n-BuLi, NaH, Grignards, azides, etc.)" ${dis} style="flex:1;min-width:220px;" />
              <span class="small" id="era-hazard-hint" style="font-weight:700;color:#991b1b;"></span>
            </div>
          </div>
        </section>

        <!-- 3. PROCEDURE -->
        <section class="section-card" id="sec-proc">
          <div class="section-head">
            <h2><span class="section-num">3</span> Experimental Procedure</h2>
          </div>
          <div class="section-body">
            ${!readOnly ? `
              <div class="sym-bar">
                ${PROC_SYMBOLS.map((sym) => `<button type="button" class="sym-btn" data-sym="${sym}">${sym}</button>`).join("")}
              </div>
            ` : ""}
            <textarea id="ed-procedure" rows="6" placeholder="Detail charge order, atmosphere (N₂/Ar), temperature, stirring time, and monitoring steps..." ${dis}>${ns.esc(exp.procedure)}</textarea>
          </div>
        </section>

        <!-- 4. INTERACTIVE TLC PLATE DRAWER -->
        <section class="section-card" id="sec-tlc">
          <div class="section-head">
            <h2><span class="section-num">4</span> TLC Plate <span class="muted small" style="font-weight:600;">(2.5 : 1)</span></h2>
            <div class="flex-gap">
              <div class="chip-group" id="tlc-lane-toggle">
                <button type="button" class="chip" id="tlc-lanes-3" ${dis}>SM · Co · RM</button>
                <button type="button" class="chip" id="tlc-lanes-4" ${dis}>SM1 · SM2 · Co · RM</button>
              </div>
              ${!readOnly ? `<button type="button" class="btn btn-sm" id="tlc-clear-btn">Clear</button>` : ""}
            </div>
          </div>
          <div class="section-body">
            <div class="tlc-grid">
              <div class="tlc-canvas-box">
                <canvas id="tlc-canvas"></canvas>
                <div id="tlc-spot-editor"></div>
              </div>
              <div class="tlc-side-grid">
                <div>
                  <div class="field-row" style="grid-template-columns:1fr;">
                    <div class="field" style="margin-bottom:8px;">
                      <label>Solvent System</label>
                      <input type="text" id="tlc-solvent" value="${ns.esc(tlc.solvent_system)}" placeholder="e.g. 20% EtOAc / Hexane" ${dis} />
                    </div>
                  </div>
                  <div class="field" style="margin-bottom:8px;">
                    <label>Visualization</label>
                    <div class="chip-group" id="tlc-vis-chips">
                      ${VIS_OPTIONS.map((v) => `<button type="button" class="chip ${visSelected.has(v) ? "active" : ""}" data-vis="${ns.esc(v)}" ${dis}>${ns.esc(v)}</button>`).join("")}
                    </div>
                  </div>
                  <div class="field" style="margin-bottom:8px;">
                    <label>Live R<sub>f</sub> Table <span class="muted" style="font-weight:500;">(Co mirrors SM + RM automatically)</span></label>
                    <table class="rf-table">
                      <thead><tr><th>Lane</th><th>R<sub>f</sub></th><th>Intensity</th><th>Note</th></tr></thead>
                      <tbody id="tlc-rf-tbody"></tbody>
                    </table>
                  </div>
                  <div class="field" style="margin-bottom:0;">
                    <label>TLC Notes</label>
                    <textarea id="tlc-notes" rows="2" placeholder="Reaction completion note..." ${dis}>${ns.esc(tlc.notes)}</textarea>
                  </div>
                </div>
                <div class="dropzone tlc-photo-box" id="tlc-photo-zone">
                  ${tlcPhotoUrl
                    ? `<img id="tlc-photo-img" src="${tlcPhotoUrl}" alt="TLC Plate Photo" />`
                    : `<div class="small"><b>TLC Plate Photo</b> (optional)<br/>Drag &amp; drop or upload</div>`}
                  ${!readOnly ? `
                    <label class="btn btn-xs" style="cursor:pointer;">
                      Upload Photo <input type="file" id="tlc-photo-input" accept="image/png,image/jpeg,image/webp,image/bmp" hidden />
                    </label>
                  ` : ""}
                </div>
              </div>
            </div>
          </div>
        </section>

        <!-- 5. OBSERVATION, WORKUP, PURIFICATION & OUTPUT -->
        <section class="section-card" id="sec-output">
          <div class="section-head">
            <h2><span class="section-num">5</span> Observation, Workup, Purification &amp; Output</h2>
          </div>
          <div class="section-body">
            <div class="field">
              <label>Reaction Observation</label>
              <textarea id="ed-observation" rows="3" placeholder="Color changes, precipitation, exotherm, gas evolution..." ${dis}>${ns.esc(exp.observation)}</textarea>
            </div>
            <div class="field-row">
              <div class="field">
                <label>Workup</label>
                <textarea id="ed-workup" rows="3" placeholder="Quench, extraction solvent, washes, drying agent..." ${dis}>${ns.esc(exp.workup)}</textarea>
              </div>
              <div class="field">
                <label>Purification</label>
                <textarea id="ed-purification" rows="3" placeholder="Column chromatography gradient, recrystallization, trituration..." ${dis}>${ns.esc(exp.purification)}</textarea>
              </div>
            </div>
            <div class="output-summary">
              <div class="field" style="margin:0;">
                <label>Output Product Name</label>
                <input type="text" id="ed-output-name" value="${ns.esc(exp.output_name)}" placeholder="e.g. Intermediate A1" ${dis} />
              </div>
              <div class="field" style="margin:0;">
                <label>Output MW (g/mol)</label>
                <input type="number" step="any" id="ed-output-mw" value="${exp.output_mw !== null ? exp.output_mw : ""}" placeholder="0.00" class="mono" ${dis} />
              </div>
              <div class="field" style="margin:0;">
                <label>Isolated Quantity</label>
                <div style="display:flex;gap:6px;">
                  <input type="number" step="any" id="ed-output-qty" value="${displayOutputQty}" placeholder="0.00" class="mono" ${dis} />
                  <select id="ed-output-unit" style="width:68px;" ${dis}>
                    <option value="g" ${unit === "g" ? "selected" : ""}>g</option>
                    <option value="mg" ${unit === "mg" ? "selected" : ""}>mg</option>
                    <option value="kg" ${unit === "kg" ? "selected" : ""}>kg</option>
                  </select>
                </div>
              </div>
              <div class="yield-display">
                <span class="muted" style="font-size:11px;font-weight:600;">% YIELD</span>
                <span class="val" id="ed-yield-display">${exp.output_yield_pct !== null ? ns.fmtNum(exp.output_yield_pct, 1) + "%" : "—"}</span>
              </div>
            </div>
            <div class="ledger-banner ${inv.remaining_qty_g < 0 ? "ledger-warn" : ""}" id="inventory-ledger-box">
              <span><b>Live Material Ledger:</b></span>
              <span>Isolated: <b class="mono">${ns.fmtNum(inv.isolated_qty_g, 4)} g</b></span>
              <span>|</span>
              <span>Used: <b class="mono">${ns.fmtNum(inv.used_qty_g, 4)} g</b>
                ${inv.usages.length
                  ? ` (${inv.usages.map((u) => `<a href="#" class="mono" data-jump-exp="${u.target_exp_id}">${ns.esc(u.target_exp_code)}</a>: ${ns.fmtNum(u.used_qty_g, 4)} g`).join(", ")})`
                  : ""}
              </span>
              <span>|</span>
              <span>Remaining: <b class="mono">${ns.fmtNum(inv.remaining_qty_g, 4)} g</b></span>
            </div>
          </div>
        </section>

        <!-- 6. ANALYTICAL DATA & ATTACHMENTS -->
        <section class="section-card" id="sec-analytical">
          <div class="section-head">
            <h2><span class="section-num">6</span> Analytical Data &amp; Clickable Attachments</h2>
          </div>
          <div class="section-body">
            <div class="field-row">
              <div class="field"><label><sup>1</sup>H NMR</label><textarea id="ed-nmr1h" rows="2" placeholder="CDCl₃, 400 MHz: δ ..." ${dis}>${ns.esc(exp.nmr_1h)}</textarea></div>
              <div class="field"><label><sup>13</sup>C NMR</label><textarea id="ed-nmr13c" rows="2" placeholder="CDCl₃, 100 MHz: δ ..." ${dis}>${ns.esc(exp.nmr_13c)}</textarea></div>
            </div>
            <div class="field-row">
              <div class="field"><label>LCMS / HRMS</label><textarea id="ed-lcms" rows="2" placeholder="ESI+ m/z [M+H]+ ... , purity ..." ${dis}>${ns.esc(exp.lcms)}</textarea></div>
              <div class="field"><label>Melting Point / BP</label><input type="text" id="ed-mpbp" value="${ns.esc(exp.mp_bp)}" placeholder="e.g. 142–144 °C" ${dis} /></div>
              <div class="field"><label>IR Notes</label><input type="text" id="ed-ir" value="${ns.esc(exp.ir_notes)}" placeholder="e.g. 1685 cm⁻¹ (C=O)" ${dis} /></div>
            </div>
            <div class="field">
              <label>Conclusion</label>
              <textarea id="ed-conclusion" rows="2" placeholder="Confirmed target structure, purity, and next-step recommendation..." ${dis}>${ns.esc(exp.conclusion)}</textarea>
            </div>

            <hr style="border:none;border-top:1px solid var(--border);margin:14px 0;" />
            <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
              <b>Attachments (NMR/LCMS PDFs, Spectrum Images, Literature)</b>
              ${!readOnly ? `
                <label class="btn btn-primary btn-sm" style="cursor:pointer;">
                  + Upload Files <input type="file" id="att-file-input" multiple hidden />
                </label>
              ` : ""}
            </div>
            ${!readOnly ? `
              <div class="dropzone mt-1" id="att-dropzone" style="min-height:80px;padding:10px;">
                <div class="small">Drag &amp; drop one or more PDF / image files here</div>
              </div>
            ` : ""}
            <div class="att-list" id="att-list"></div>
          </div>
        </section>

        <!-- 7. ADMIN QC REVIEW PANEL & AUDIT LOG -->
        <section class="section-card" id="sec-qc">
          <div class="section-head">
            <h2><span class="section-num">7</span> Admin QC Review &amp; Ownership Audit Trail</h2>
            <span class="badge ${ns.qcBadgeClass(exp.qc_status)}">${ns.esc(exp.qc_status)}</span>
          </div>
          <div class="section-body">
            <div class="qc-badge-box ${ns.qcBadgeClass(exp.qc_status)}">
              ${exp.qc_reviewer_name && exp.qc_status !== "Pending Review"
                ? `${ns.esc(exp.qc_status)} by ${ns.esc(exp.qc_reviewer_name)} on ${ns.fmtDate(exp.qc_reviewed_at)}`
                : `Status: ${ns.esc(exp.qc_status)}${exp.qc_reviewer_name ? ` (last noted by ${ns.esc(exp.qc_reviewer_name)})` : ""}`}
              ${exp.qc_comment ? `<div style="font-weight:400;margin-top:4px;">Comment: ${ns.esc(exp.qc_comment)}</div>` : ""}
            </div>
            <div class="qc-grid">
              <div>
                <b class="small" style="display:block;margin-bottom:6px;">QC Reviewer Sign-Off ${isAdmin ? "(Editable by Admin)" : "(Admin Only)"}</b>
                <div class="field">
                  <label>QC Status</label>
                  <select id="qc-status-sel" ${isAdmin ? "" : "disabled"}>
                    ${["Pending Review", "Approved", "Needs Revision"].map((s) => `<option value="${s}" ${exp.qc_status === s ? "selected" : ""}>${s}</option>`).join("")}
                  </select>
                </div>
                <div class="field">
                  <label>QC Comment</label>
                  <textarea id="qc-comment-inp" rows="2" placeholder="Reviewer verification comment..." ${isAdmin ? "" : "disabled"}>${ns.esc(exp.qc_comment)}</textarea>
                </div>
                ${isAdmin ? `<button type="button" class="btn btn-primary btn-sm" id="qc-save-btn">Save QC Sign-Off</button>` : ""}
              </div>
              <div>
                <b class="small" style="display:block;margin-bottom:6px;">Reassign Experiment Ownership ${isAdmin ? "(Logged in Audit Trail)" : "(Admin Only)"}</b>
                <div class="field">
                  <label>New Owner (Chemist)</label>
                  <select id="reassign-user-sel" ${isAdmin ? "" : "disabled"}>
                    ${state.allUsers.filter((u) => u.is_active).map((u) => `<option value="${u.id}" ${u.id === exp.author_id ? "selected" : ""}>${ns.esc(u.full_name)} (${ns.esc(u.initials)}) — ${ns.esc(u.role)}</option>`).join("")}
                  </select>
                </div>
                <div class="field">
                  <label>Reason for Reassignment *</label>
                  <input type="text" id="reassign-reason" placeholder="e.g. Chemist on leave, handover to colleague" ${isAdmin ? "" : "disabled"} />
                </div>
                ${isAdmin ? `<button type="button" class="btn btn-navy btn-sm" id="reassign-btn">Reassign Ownership</button>` : ""}
              </div>
            </div>
            <hr style="border:none;border-top:1px solid var(--border);margin:14px 0;" />
            <b class="small">Audit Log (${audit.length} entries)</b>
            <ul class="audit-list mt-1">
              ${audit.map((a) => `
                <li>
                  <span><b>${ns.esc(a.action)}</b> — ${ns.esc(a.details)} <span class="muted">(${ns.esc(a.actor_name || "System")})</span></span>
                  <span class="ts">${ns.fmtDateTime(a.timestamp)}</span>
                </li>
              `).join("")}
            </ul>
          </div>
        </section>
      </main>
      ${brandFooterHtml()}
    `;
    bindTopbar();

    // Navigation & top actions
    document.getElementById("back-proj-btn").onclick = () => confirmLeaveIfDirty(() => loadProject(exp.project_id));
    document.getElementById("export-pdf-btn").onclick = async () => {
      if (!readOnly && (state.dirty || state.isSaving)) {
        await saveActiveExperiment({ isAutosave: true });
      }
      ns.toast("Generating client PDF & merging appendices...", "info", 3200);
      ns.downloadUrl(`/api/experiments/${exp.id}/export-pdf`);
    };

    // Ledger jump links
    appEl.querySelectorAll("[data-jump-exp]").forEach((a) => {
      a.onclick = (e) => {
        e.preventDefault();
        confirmLeaveIfDirty(() => loadExperiment(Number(a.dataset.jumpExp)));
      };
    });

    // Live % Yield helper
    const updateYieldDisplay = () => {
      const mw = Number(document.getElementById("ed-output-mw").value);
      const qVal = Number(document.getElementById("ed-output-qty").value);
      const qUnit = document.getElementById("ed-output-unit").value;
      const qtyG = qUnit === "mg" ? qVal / 1000 : qUnit === "kg" ? qVal * 1000 : qVal;
      const limMmol = state.stoichTable ? state.stoichTable.getLimitingMmol() : null;
      const el = document.getElementById("ed-yield-display");
      if (limMmol && limMmol > 0 && mw > 0 && qtyG >= 0 && document.getElementById("ed-output-qty").value !== "") {
        const theoG = (limMmol * mw) / 1000;
        const pct = theoG > 0 ? (qtyG / theoG) * 100 : null;
        el.textContent = pct !== null ? `${ns.fmtNum(pct, 1)}%` : "—";
      } else {
        el.textContent = "—";
      }
    };

    // Detect whether 2 starting materials are present in stoichiometry
    let userLockedLaneMode = false;
    const countStartingMaterials = () =>
      (state.stoichTable ? state.stoichTable.getRows() : bundle.reagents || []).filter((r) =>
        (r.role || "").toLowerCase().includes("sm") || (r.role || "").toLowerCase().includes("substrate")
      ).length;
    const syncLaneToggleChips = () => {
      const two = state.tlcDrawer ? state.tlcDrawer.isTwoStartingMaterials() : countStartingMaterials() >= 2;
      const b3 = document.getElementById("tlc-lanes-3");
      const b4 = document.getElementById("tlc-lanes-4");
      if (b3) b3.classList.toggle("active", !two);
      if (b4) b4.classList.toggle("active", two);
    };

    const syncEraUi = () => {
      const isHigh = state.activeEraLevel === "HIGH";
      const label = isHigh ? "&#9888; ERA: HIGH" : "ERA: LOW";
      for (const id of ["era-header-btn", "era-bar-btn"]) {
        const b = document.getElementById(id);
        if (b) {
          b.className = `era-toggle-btn ${isHigh ? "high" : "low"}`;
          b.innerHTML = label;
        }
      }
      const bar = document.getElementById("era-bar");
      if (bar) bar.classList.toggle("high", isHigh);
    };

    const toggleEra = () => {
      if (readOnly) return;
      state.eraManualOverride = true;
      state.activeEraLevel = state.activeEraLevel === "HIGH" ? "LOW" : "HIGH";
      syncEraUi();
      markDirty();
    };
    const eraHeaderBtn = document.getElementById("era-header-btn");
    if (eraHeaderBtn) eraHeaderBtn.onclick = toggleEra;
    const eraBarBtn = document.getElementById("era-bar-btn");
    if (eraBarBtn) eraBarBtn.onclick = toggleEra;
    const eraNotesInp = document.getElementById("ed-era-notes");
    if (eraNotesInp) eraNotesInp.addEventListener("input", markDirty);

    const checkEraHazards = () => {
      if (!state.stoichTable) return;
      const hits = ns.detectEraHazards ? ns.detectEraHazards(state.stoichTable.getRows()) : [];
      const hint = document.getElementById("era-hazard-hint");
      if (hint) {
        hint.textContent = hits.length ? `Hazardous: ${hits.join(", ")}` : "";
      }
      if (!readOnly && hits.length && !state.eraManualOverride && state.activeEraLevel !== "HIGH") {
        state.activeEraLevel = "HIGH";
        syncEraUi();
        ns.toast(`ERA auto-set to HIGH (detected: ${hits.join(", ")})`, "warn", 3500);
      }
    };

    // Mount Stoichiometry Table
    state.stoichTable = ns.StoichTable({
      tbody: document.getElementById("stoich-tbody"),
      projectId: exp.project_id,
      expId: exp.id,
      reagents: bundle.reagents || [],
      readOnly,
      onChange: () => {
        markDirty();
        updateYieldDisplay();
        checkEraHazards();
        if (state.tlcDrawer && !readOnly && !userLockedLaneMode) {
          const shouldTwo = countStartingMaterials() >= 2;
          if (shouldTwo !== state.tlcDrawer.isTwoStartingMaterials()) {
            state.tlcDrawer.setTwoStartingMaterials(shouldTwo, true);
            syncLaneToggleChips();
          }
        }
      },
    });
    checkEraHazards();
    const addReagentBtn = document.getElementById("add-reagent-btn");
    if (addReagentBtn) addReagentBtn.onclick = () => state.stoichTable.addRow();

    const autoTwoSM = countStartingMaterials() >= 2;

    // Mount TLC Canvas Drawer (2.5H × 1W with auto Co mirroring)
    state.tlcDrawer = ns.TLCDrawer({
      canvas: document.getElementById("tlc-canvas"),
      rfTableBody: document.getElementById("tlc-rf-tbody"),
      spotEditorEl: document.getElementById("tlc-spot-editor"),
      readOnly,
      spots: tlc.spots || [],
      twoStartingMaterials: autoTwoSM,
      onChange: () => { markDirty(); },
    });
    syncLaneToggleChips();

    const b3 = document.getElementById("tlc-lanes-3");
    const b4 = document.getElementById("tlc-lanes-4");
    if (b3 && !readOnly) {
      b3.onclick = () => {
        userLockedLaneMode = true;
        state.tlcDrawer.setTwoStartingMaterials(false);
        syncLaneToggleChips();
      };
    }
    if (b4 && !readOnly) {
      b4.onclick = () => {
        userLockedLaneMode = true;
        state.tlcDrawer.setTwoStartingMaterials(true);
        syncLaneToggleChips();
      };
    }

    // Automatically switch between SM/Co/RM and SM1/SM2/Co/RM when stoichiometry SM rows change
    const origStoichChange = state.stoichTable;
    void origStoichChange;

    const clearTlcBtn = document.getElementById("tlc-clear-btn");
    if (clearTlcBtn) clearTlcBtn.onclick = () => state.tlcDrawer.clearAll();

    // Visualization chips
    appEl.querySelectorAll("#tlc-vis-chips .chip").forEach((chip) => {
      chip.onclick = () => {
        if (readOnly) return;
        const v = chip.dataset.vis;
        if (visSelected.has(v)) visSelected.delete(v); else visSelected.add(v);
        chip.classList.toggle("active");
        markDirty();
      };
    });

    // Procedure symbol buttons
    appEl.querySelectorAll(".sym-btn").forEach((btn) => {
      btn.onclick = () => {
        const ta = document.getElementById("ed-procedure");
        const start = ta.selectionStart || 0;
        const end = ta.selectionEnd || 0;
        const sym = btn.dataset.sym;
        ta.value = ta.value.slice(0, start) + sym + ta.value.slice(end);
        ta.focus();
        ta.selectionStart = ta.selectionEnd = start + sym.length;
        markDirty();
      };
    });

    // Output live yield events
    ["ed-output-mw", "ed-output-qty", "ed-output-unit"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener("input", () => { markDirty(); updateYieldDisplay(); });
      if (el) el.addEventListener("change", () => { markDirty(); updateYieldDisplay(); });
    });

    // Mark dirty on normal text/select fields
    ["ed-title", "ed-status", "ed-procedure", "tlc-solvent", "tlc-notes", "ed-observation", "ed-workup", "ed-purification", "ed-output-name", "ed-nmr1h", "ed-nmr13c", "ed-lcms", "ed-mpbp", "ed-ir", "ed-conclusion"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener("input", markDirty);
      if (el && el.tagName === "SELECT") el.addEventListener("change", markDirty);
    });

    // Reaction Scheme image upload & Ctrl+V paste
    const applySchemePreview = (mtime) => {
      exp.scheme_img_mtime = mtime;
      const dz = document.getElementById("scheme-img-zone");
      if (!dz) return;
      let img = document.getElementById("scheme-preview-img");
      if (!img) {
        // Clear placeholder prompt text cleanly while preserving buttons
        dz.querySelectorAll(":scope > div:not(.flex-gap)").forEach((el) => el.remove());
        img = document.createElement("img");
        img.id = "scheme-preview-img";
        img.alt = "Reaction Scheme";
        dz.prepend(img);
      }
      img.src = `/api/experiments/${exp.id}/scheme-file/image?v=${mtime}`;
    };

    const applyCdxmlInfo = (res) => {
      if (!res.scheme_cdxml_path) return;
      exp.scheme_cdxml_path = res.scheme_cdxml_path;
      exp.scheme_cdxml_mtime = res.scheme_cdxml_mtime;
      exp.scheme_cdxml_name = res.scheme_cdxml_name;
      const nameBox = document.getElementById("cdxml-name-box");
      if (nameBox) nameBox.textContent = res.scheme_cdxml_name;
      const openBtn = document.getElementById("open-chemdraw-btn");
      if (openBtn) openBtn.disabled = false;
      const btnRow = openBtn?.parentElement;
      if (btnRow && !btnRow.querySelector("a[download]")) {
        const dl = document.createElement("a");
        dl.className = "btn btn-sm";
        dl.href = `/api/experiments/${exp.id}/scheme-file/cdxml`;
        dl.setAttribute("download", "");
        dl.textContent = "Download";
        btnRow.appendChild(dl);
      }
    };

    const pasteFromHostClipboard = async () => {
      const btn = document.getElementById("paste-chemdraw-btn");
      if (btn) { btn.disabled = true; btn.textContent = "Pasting…"; }
      try {
        const res = await ns.api(`/api/experiments/${exp.id}/paste-clipboard`, { method: "POST" });
        const parts = [];
        if (res.scheme_img_path) {
          exp.scheme_img_path = res.scheme_img_path;
          applySchemePreview(res.scheme_img_mtime);
          parts.push(res.source_format || "image");
        }
        if (res.scheme_cdxml_path) {
          applyCdxmlInfo(res);
          parts.push(`editable ${res.scheme_cdxml_name.split(".").pop().toUpperCase()}`);
        }
        ns.toast(`Pasted from ChemDraw (${parts.join(" + ")})!`, "success", 2800);
      } catch (err) {
        ns.toast(err.message, "warn", 4600);
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = "Paste from ChemDraw"; }
      }
    };

    const uploadSchemeImg = async (file) => {
      const fd = new FormData();
      fd.append("file", file, file.name || "scheme.png");
      try {
        const res = await ns.api(`/api/experiments/${exp.id}/scheme-image`, { method: "POST", body: fd });
        exp.scheme_img_path = res.scheme_img_path;
        applySchemePreview(res.scheme_img_mtime);
        ns.toast("Reaction scheme image updated.", "success", 2200);
      } catch (err) {
        ns.toast(err.message, "error");
      }
    };

    const uploadCdxml = async (file) => {
      const fd = new FormData();
      fd.append("file", file, file.name);
      try {
        const res = await ns.api(`/api/experiments/${exp.id}/scheme-cdxml`, { method: "POST", body: fd });
        applyCdxmlInfo(res);
        ns.toast(`Attached ${res.scheme_cdxml_name}`, "success");
      } catch (err) {
        ns.toast(err.message, "error");
      }
    };

    if (!readOnly) {
      const imgZone = document.getElementById("scheme-img-zone");
      const imgInp = document.getElementById("scheme-img-input");
      if (imgInp) imgInp.onchange = () => { if (imgInp.files[0]) uploadSchemeImg(imgInp.files[0]); };

      const pasteBtn = document.getElementById("paste-chemdraw-btn");
      if (pasteBtn) {
        pasteBtn.onclick = async () => {
          // On host PC, go straight to native Windows clipboard reader (captures EMF + CDXML/CDX!)
          if (state.sysInfo.is_host_client) {
            await pasteFromHostClipboard();
            return;
          }
          // On Wi-Fi client laptops, try browser Clipboard API
          try {
            if (navigator.clipboard && navigator.clipboard.read) {
              const items = await navigator.clipboard.read();
              for (const item of items) {
                const imgType = item.types.find((t) => t.startsWith("image/"));
                if (imgType) {
                  const blob = await item.getType(imgType);
                  await uploadSchemeImg(new File([blob], "scheme.png", { type: imgType }));
                  return;
                }
              }
            }
            ns.toast("Press Ctrl+V after copying a screenshot (Win+Shift+S) or dropping a PNG/CDXML file.", "info", 4200);
          } catch {
            ns.toast("Browser blocked clipboard read. Click inside the box and press Ctrl+V.", "warn", 4000);
          }
        };
      }

      bindDropzone(imgZone, (files) => {
        const f = files[0];
        if (!f) return;
        const lower = (f.name || "").toLowerCase();
        if (lower.endsWith(".cdxml") || lower.endsWith(".cdx")) uploadCdxml(f);
        else uploadSchemeImg(f);
      });

      // Global Ctrl+V handler (supports browser images, SVGs, AND native ChemDraw EMF/CDX/CDXML!)
      const onPaste = async (e) => {
        if (state.view !== "experiment" || !state.currentBundle || state.currentBundle.experiment.id !== exp.id) return;
        const tag = (document.activeElement?.tagName || "").toUpperCase();
        const isTypingField = tag === "INPUT" || tag === "TEXTAREA" || document.activeElement?.isContentEditable;
        const items = [...((e.clipboardData && e.clipboardData.items) || [])];

        // 1. Check browser-provided image blobs (PNG/JPG/screenshots)
        for (const item of items) {
          if (item.type && item.type.startsWith("image/")) {
            e.preventDefault();
            const file = item.getAsFile();
            if (file) uploadSchemeImg(file);
            return;
          }
        }

        // 2. Check raw <svg> or <CDXML> text pasted outside text fields
        if (!isTypingField) {
          const textItem = items.find((i) => i.type === "text/plain");
          const plain = e.clipboardData ? e.clipboardData.getData("text/plain") : "";
          if (plain && plain.trim().startsWith("<svg") && plain.includes("</svg>")) {
            e.preventDefault();
            const blob = new Blob([plain], { type: "image/svg+xml" });
            uploadSchemeImg(new File([blob], "chemdraw_scheme.svg", { type: "image/svg+xml" }));
            return;
          }
          if (plain && plain.includes("<CDXML")) {
            e.preventDefault();
            const blob = new Blob([plain], { type: "application/xml" });
            uploadCdxml(new File([blob], "chemdraw_scheme.cdxml", { type: "application/xml" }));
            return;
          }
          // 3. ChemDraw on Windows strips image/* in browser -> read native EMF/WMF/DIB/CDX directly!
          if (state.sysInfo.is_host_client && (!textItem || !plain.trim())) {
            e.preventDefault();
            await pasteFromHostClipboard();
          }
        }
      };
      if (state._pasteHandler) document.removeEventListener("paste", state._pasteHandler);
      state._pasteHandler = onPaste;
      document.addEventListener("paste", onPaste);

      const cdZone = document.getElementById("cdxml-dropzone");
      const cdInp = document.getElementById("cdxml-file-input");
      if (cdInp) cdInp.onchange = () => { if (cdInp.files[0]) uploadCdxml(cdInp.files[0]); };
      if (cdZone) bindDropzone(cdZone, (files) => { if (files[0]) uploadCdxml(files[0]); });

      // TLC photo upload
      const tlcPhotoZone = document.getElementById("tlc-photo-zone");
      const tlcPhotoInp = document.getElementById("tlc-photo-input");
      const uploadTlcPhoto = async (file) => {
        const fd = new FormData();
        fd.append("file", file, file.name);
        try {
          const res = await ns.api(`/api/experiments/${exp.id}/tlc-photo`, { method: "POST", body: fd });
          let img = document.getElementById("tlc-photo-img");
          if (!img) {
            img = document.createElement("img");
            img.id = "tlc-photo-img";
            tlcPhotoZone.prepend(img);
          }
          img.src = `/api/experiments/${exp.id}/tlc-photo?v=${res.mtime}`;
          ns.toast("TLC plate photo uploaded.", "success");
        } catch (err) {
          ns.toast(err.message, "error");
        }
      };
      if (tlcPhotoInp) tlcPhotoInp.onchange = () => { if (tlcPhotoInp.files[0]) uploadTlcPhoto(tlcPhotoInp.files[0]); };
      bindDropzone(tlcPhotoZone, (files) => { if (files[0]) uploadTlcPhoto(files[0]); });
    }

    // Open in ChemDraw button
    const openCdBtn = document.getElementById("open-chemdraw-btn");
    if (openCdBtn) {
      openCdBtn.onclick = async () => {
        try {
          const res = await ns.api(`/api/experiments/${exp.id}/open-chemdraw`, { method: "POST" });
          ns.toast(`Opened ${res.opened} in ChemDraw. Save to auto-refresh.`, "success", 3800);
        } catch (err) {
          ns.toast(err.message, "warn", 4600);
        }
      };
    }

    // Poll for ChemDraw file/preview updates every 4 seconds (very low overhead)
    state.pollTimer = setInterval(async () => {
      if (state.view !== "experiment" || !document.getElementById("scheme-watch-status")) {
        clearPolling();
        return;
      }
      try {
        const st = await ns.api(`/api/experiments/${exp.id}/scheme-status`);
        if (st.scheme_img_mtime && st.scheme_img_mtime !== exp.scheme_img_mtime) {
          exp.scheme_img_mtime = st.scheme_img_mtime;
          const img = document.getElementById("scheme-preview-img");
          if (img) img.src = `/api/experiments/${exp.id}/scheme-file/image?v=${st.scheme_img_mtime}`;
          ns.toast("Reaction scheme preview refreshed!", "info", 2000);
        }
        if (st.scheme_cdxml_mtime && st.scheme_cdxml_mtime !== exp.scheme_cdxml_mtime) {
          exp.scheme_cdxml_mtime = st.scheme_cdxml_mtime;
          const statusEl = document.getElementById("scheme-watch-status");
          if (statusEl) statusEl.textContent = `ChemDraw file saved at ${new Date().toLocaleTimeString()}`;
        }
      } catch {
        /* ignore transient network hiccups */
      }
    }, 4000);

    // Attachments rendering & uploads
    const renderAtts = (list) => {
      const box = document.getElementById("att-list");
      if (!box) return;
      if (!list.length) {
        box.innerHTML = `<div class="muted small">No attachments uploaded yet.</div>`;
        return;
      }
      box.innerHTML = list.map((a) => `
        <div class="att-item" data-att-id="${a.id}">
          <span class="att-icon">📎</span>
          <div>
            <div class="att-link" data-open-att="${a.id}">${ns.esc(a.label)}</div>
            <div class="att-sub">${ns.esc(a.filename)}</div>
          </div>
          <label class="att-pdf-toggle">
            <input type="checkbox" data-pdf-toggle="${a.id}" ${a.include_in_pdf ? "checked" : ""} ${dis} />
            Include in Client PDF Export
          </label>
          <a class="btn btn-xs" href="/api/attachments/${a.id}/file" target="_blank" rel="noopener">View</a>
          <button type="button" class="btn btn-xs btn-danger" data-del-att="${a.id}" ${dis}>&times;</button>
        </div>
      `).join("");

      box.querySelectorAll("[data-open-att]").forEach((el) => {
        el.onclick = async () => {
          try {
            const res = await ns.api(`/api/attachments/${el.dataset.openAtt}/open`, { method: "POST" });
            if (res.opened_host) {
              ns.toast(`Opened ${res.filename} in default viewer.`, "success", 2200);
            } else {
              window.open(res.fallback_url, "_blank", "noopener");
            }
          } catch (err) {
            window.open(`/api/attachments/${el.dataset.openAtt}/file`, "_blank", "noopener");
          }
        };
      });
      box.querySelectorAll("[data-pdf-toggle]").forEach((cb) => {
        cb.onchange = async () => {
          try {
            await ns.api(`/api/attachments/${cb.dataset.pdfToggle}`, {
              method: "PATCH",
              body: { include_in_pdf: cb.checked },
            });
            const target = atts.find((x) => String(x.id) === cb.dataset.pdfToggle);
            if (target) target.include_in_pdf = cb.checked;
          } catch (err) {
            cb.checked = !cb.checked;
            ns.toast(err.message, "error");
          }
        };
      });
      box.querySelectorAll("[data-del-att]").forEach((btn) => {
        btn.onclick = async () => {
          if (!confirm("Delete this attachment permanently?")) return;
          try {
            await ns.api(`/api/attachments/${btn.dataset.delAtt}`, { method: "DELETE" });
            const idx = atts.findIndex((x) => String(x.id) === btn.dataset.delAtt);
            if (idx >= 0) atts.splice(idx, 1);
            renderAtts(atts);
            ns.toast("Attachment deleted.", "success");
          } catch (err) {
            ns.toast(err.message, "error");
          }
        };
      });
    };
    renderAtts(atts);

    if (!readOnly) {
      const uploadAttachments = async (files) => {
        for (const f of files) {
          const fd = new FormData();
          fd.append("file", f, f.name);
          fd.append("label", f.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " "));
          fd.append("include_in_pdf", "true");
          try {
            const res = await ns.api(`/api/experiments/${exp.id}/attachments`, { method: "POST", body: fd });
            atts.push(res.attachment);
          } catch (err) {
            ns.toast(`Upload failed for ${f.name}: ${err.message}`, "error");
          }
        }
        renderAtts(atts);
        ns.toast("Attachment(s) uploaded.", "success");
      };
      const attInp = document.getElementById("att-file-input");
      if (attInp) attInp.onchange = () => { if (attInp.files.length) uploadAttachments([...attInp.files]); };
      const attDz = document.getElementById("att-dropzone");
      if (attDz) bindDropzone(attDz, uploadAttachments);
    }

    // 1-second silent background autosave loop (owner only)
    if (!readOnly) {
      state.autosaveTimer = setInterval(() => {
        if (state.view !== "experiment" || state.activeExpId !== exp.id) {
          clearPolling();
          return;
        }
        if (state.dirty && !state.isSaving) {
          saveActiveExperiment({ isAutosave: true });
        }
      }, 1000);
    }

    // Save Experiment (manual immediate flush with audit entry)
    const saveBtn = document.getElementById("save-exp-btn");
    if (saveBtn && !readOnly) {
      saveBtn.onclick = () => saveActiveExperiment({ isAutosave: false });
    }

    // Delete Experiment
    const delBtn = document.getElementById("delete-exp-btn");
    if (delBtn && !readOnly) {
      delBtn.onclick = async () => {
        if (!confirm(`Permanently delete ${exp.exp_code}? This cannot be undone.`)) return;
        clearPolling();
        state.dirty = false;
        try {
          await ns.api(`/api/experiments/${exp.id}`, { method: "DELETE" });
          ns.toast(`Deleted ${exp.exp_code}`, "success");
          loadProject(exp.project_id);
        } catch (err) {
          ns.toast(err.message, "error", 5000);
          // Restore autosave loop if delete failed (e.g., 409 downstream dependency)
          state.autosaveTimer = setInterval(() => {
            if (state.view === "experiment" && state.activeExpId === exp.id && state.dirty && !state.isSaving) {
              saveActiveExperiment({ isAutosave: true });
            }
          }, 1000);
        }
      };
    }

    // Admin QC Review Sign-Off
    const qcSaveBtn = document.getElementById("qc-save-btn");
    if (qcSaveBtn) {
      qcSaveBtn.onclick = async () => {
        try {
          const updated = await ns.api(`/api/experiments/${exp.id}/qc-review`, {
            method: "POST",
            body: {
              qc_status: document.getElementById("qc-status-sel").value,
              qc_comment: document.getElementById("qc-comment-inp").value.trim(),
            },
          });
          ns.toast("QC sign-off recorded.", "success");
          renderExperimentEditor(updated);
        } catch (err) {
          ns.toast(err.message, "error");
        }
      };
    }

    // Admin Ownership Reassignment
    const reassignBtn = document.getElementById("reassign-btn");
    if (reassignBtn) {
      reassignBtn.onclick = async () => {
        const reason = document.getElementById("reassign-reason").value.trim();
        if (reason.length < 3) {
          ns.toast("Please enter a reason (min 3 characters) for the audit log.", "warn");
          return;
        }
        try {
          const updated = await ns.api(`/api/experiments/${exp.id}/reassign`, {
            method: "POST",
            body: {
              new_author_id: Number(document.getElementById("reassign-user-sel").value),
              reason,
            },
          });
          ns.toast("Ownership reassigned and logged.", "success");
          renderExperimentEditor(updated);
        } catch (err) {
          ns.toast(err.message, "error");
        }
      };
    }
  }

  function bindDropzone(el, onFiles) {
    if (!el) return;
    ["dragenter", "dragover"].forEach((ev) => {
      el.addEventListener(ev, (e) => { e.preventDefault(); el.classList.add("dragover"); });
    });
    ["dragleave", "drop"].forEach((ev) => {
      el.addEventListener(ev, (e) => { e.preventDefault(); el.classList.remove("dragover"); });
    });
    el.addEventListener("drop", (e) => {
      const files = [...(e.dataTransfer?.files || [])];
      if (files.length) onFiles(files);
    });
  }

  // Boot app
  // Global smart auto-capitalization: capitalize first letter of typed entries
  // without jumping cursor or breaking chemistry prefixes (n-, t-, o-, m-, p-, s-).
  const NO_AUTO_CAP_IDS = new Set([
    "lg-ident", "exp-search", "src-search",
    "ed-nmr1h", "ed-nmr13c", "ed-lcms", "ed-ir", "ed-mpbp",
  ]);
  const CHEM_PREFIX_RE = /^[a-z]-/;

  function autoCapFirstLetter(el, onlyAtStart) {
    if (!el || el.readOnly || el.disabled) return;
    const tag = el.tagName;
    if (tag !== "TEXTAREA" && !(tag === "INPUT" && (el.type === "text" || !el.type))) return;
    if (el.dataset.noCap === "1" || NO_AUTO_CAP_IDS.has(el.id)) return;
    const val = el.value;
    if (!val) return;
    const match = val.match(/^(\s*)([a-z])/);
    if (!match) return;
    const lead = match[1];
    const ch = match[2];
    const idx = lead.length;
    // Preserve standard chemical locants/prefixes like n-BuLi, t-BuOH, p-TsOH, o-xylene
    if (CHEM_PREFIX_RE.test(val.slice(idx))) return;
    if (onlyAtStart) {
      const pos = el.selectionStart;
      if (pos !== idx + 1) return;
    }
    const start = el.selectionStart;
    const end = el.selectionEnd;
    el.value = val.slice(0, idx) + ch.toUpperCase() + val.slice(idx + 1);
    if (start !== null && end !== null) {
      try { el.setSelectionRange(start, end); } catch { /* ignore */ }
    }
  }

  document.addEventListener("input", (e) => autoCapFirstLetter(e.target, true), true);
  document.addEventListener("blur", (e) => autoCapFirstLetter(e.target, false), true);

  init().catch((err) => {
    appEl.innerHTML = `<div class="container"><div class="empty-state"><h3>Startup Error</h3><p>${ns.esc(err.message)}</p></div></div>`;
  });
})(window.ELN);
