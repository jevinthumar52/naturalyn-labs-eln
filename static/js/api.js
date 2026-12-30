/* Lightweight API helper, escaping, toast & modal utilities */
window.ELN = window.ELN || {};

(function (ns) {
  ns.esc = function (str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  };

  ns.fmtDate = function (iso) {
    if (!iso) return "—";
    try {
      const d = new Date(iso);
      if (isNaN(d.getTime())) return String(iso).slice(0, 10);
      return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "2-digit" });
    } catch {
      return String(iso).slice(0, 10);
    }
  };

  ns.fmtDateTime = function (iso) {
    if (!iso) return "—";
    try {
      const d = new Date(iso);
      if (isNaN(d.getTime())) return String(iso);
      return d.toLocaleString(undefined, {
        year: "numeric", month: "short", day: "2-digit",
        hour: "2-digit", minute: "2-digit",
      });
    } catch {
      return String(iso);
    }
  };

  ns.fmtNum = function (v, decimals = 3) {
    if (v === null || v === undefined || v === "" || isNaN(Number(v))) return "";
    const num = Number(v);
    const fixed = num.toFixed(decimals);
    return fixed.includes(".") ? fixed.replace(/\.?0+$/, "") : fixed;
  };

  ns.toast = function (msg, type = "info", duration = 3600) {
    const root = document.getElementById("toast-root");
    if (!root) return;
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    root.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity 0.25s";
      setTimeout(() => el.remove(), 260);
    }, duration);
  };

  ns.api = async function (url, options = {}) {
    const opts = {
      credentials: "same-origin",
      headers: {},
      ...options,
    };
    if (opts.body && !(opts.body instanceof FormData) && typeof opts.body === "object") {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }
    const resp = await fetch(url, opts);
    let data = null;
    const ct = resp.headers.get("content-type") || "";
    if (ct.includes("application/json")) {
      data = await resp.json();
    } else {
      data = await resp.text();
    }
    if (!resp.ok) {
      const detail = (data && typeof data === "object" && (data.detail || data.message)) || `HTTP ${resp.status}`;
      const err = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
      err.status = resp.status;
      throw err;
    }
    return data;
  };

  ns.openModal = function ({ title, bodyHtml, footHtml = "", wide = false, onMount = null }) {
    const root = document.getElementById("modal-root");
    root.innerHTML = `
      <div class="modal-backdrop" id="active-modal-backdrop">
        <div class="modal ${wide ? "wide" : ""}" role="dialog" aria-modal="true">
          <div class="modal-head">
            <h3>${ns.esc(title)}</h3>
            <button type="button" class="btn btn-sm" id="modal-close-btn" title="Close">&times;</button>
          </div>
          <div class="modal-body" id="modal-body">${bodyHtml}</div>
          ${footHtml ? `<div class="modal-foot" id="modal-foot">${footHtml}</div>` : ""}
        </div>
      </div>
    `;
    const close = () => { root.innerHTML = ""; };
    root.querySelector("#modal-close-btn").onclick = close;
    root.querySelector("#active-modal-backdrop").addEventListener("click", (e) => {
      if (e.target.id === "active-modal-backdrop") close();
    });
    if (onMount) onMount(root, close);
    return close;
  };

  ns.downloadUrl = function (url) {
    const a = document.createElement("a");
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener";
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  ns.qcBadgeClass = function (status) {
    if (status === "Approved") return "badge-approved";
    if (status === "Needs Revision") return "badge-revision";
    return "badge-pending";
  };

  ns.copyText = async function (text) {
    try {
      await navigator.clipboard.writeText(text);
      ns.toast(`Copied: ${text}`, "success", 2200);
    } catch {
      const inp = document.createElement("textarea");
      inp.value = text;
      document.body.appendChild(inp);
      inp.select();
      document.execCommand("copy");
      inp.remove();
      ns.toast(`Copied: ${text}`, "success", 2200);
    }
  };
})(window.ELN);
