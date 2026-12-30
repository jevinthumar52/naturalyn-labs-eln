/* Stoichiometry Table:
   - Standard (MW): Qty <-> MW (+ optional Density) <-> mmol <-> eq
   - Solution (M):  e.g. n-BuLi 1.6 M -> eq <-> mmol <-> mL (no MW/density)
   - Purity (% w/w): e.g. NaH 60% -> eq <-> mmol <-> actual g = pure g / (wt%/100)
   - Cat (% w/w):   e.g. 10% Pd/C at 10 wt% -> g = LR_g * (wt%/100)
   - Solvent (V):   20 V = 20 mL per 1 g LR (no MW/mmol/density)
   + Automatic ERA high-risk hazard detection */
window.ELN = window.ELN || {};

(function (ns) {
  const UNITS = ["g", "mg", "kg", "mL", "µL"];
  const MASS_UNITS = ["g", "mg", "kg"];
  const VOL_UNITS = ["mL", "µL"];
  const ROLES = ["SM / Substrate", "Reagent", "Catalyst", "Base", "Acid", "Solvent", "Other"];
  const CALC_MODES = [
    { id: "mw", label: "Std (MW)" },
    { id: "molarity", label: "Soln (M)" },
    { id: "wt_pct", label: "Purity % w/w" },
    { id: "catalyst_wt", label: "Cat % w/w" },
  ];

  // Shared high-risk hazard patterns mirroring backend stoichiometry.py
  const ERA_HAZARD_PATTERNS = [
    /\b(n|s|t|sec|tert)?-?\s*buli\b|\bbutyllithium\b|\b(me|ph)li\b/i,
    /\blialh4\b|\blah\b|\bnah\b|\bkh\b|\bcah2\b|\bdibal(-h)?\b|\bsodium\s+hydride\b|\blithium\s+aluminium\s+hydride\b/i,
    /\bpd\s*\/\s*c\b|\bpd-c\b|\bpt\s*\/\s*c\b|\bpto2\b|\braney\s*ni\b|\bra-ni\b|\bpalladium\s+on\s+carbon\b/i,
    /\b\w*mg(br|cl|i)\b|\bgrignard\b|\balme3\b|\bet2zn\b|\blda\b|\b(na|k|li)hmds\b/i,
    /\bbh3\b|\bb2h6\b|\bborane\b/i,
    /\bnan3\b|\btmsn3\b|\bazide\b|\bm-?cpba\b|\bh2o2\b|\bperoxide\b|\b(na|k)cn\b|\bcyanide\b|\bdiazomethane\b/i,
    /\bhf\b|\bbr2\b|\bbromine\b|\bsocl2\b|\bpocl3\b|\b(tri)?phosgene\b|\bcocl2\b|\boso4\b|\bcro3\b|\bk2cr2o7\b/i,
  ];

  ns.detectEraHazards = function (reagents) {
    const hits = [];
    const seen = new Set();
    for (const r of reagents || []) {
      const name = String(r.chemical_name || "").trim();
      if (!name) continue;
      if (ERA_HAZARD_PATTERNS.some((re) => re.test(name))) {
        const key = name.toLowerCase();
        if (!seen.has(key)) {
          seen.add(key);
          hits.push(name);
        }
      }
    }
    return hits;
  };

  function isSolventRole(role) {
    return String(role || "").trim().toLowerCase() === "solvent";
  }

  function toGrams(qty, unit, density) {
    if (qty === null || qty === "" || isNaN(Number(qty))) return null;
    const q = Number(qty);
    if (unit === "g") return q;
    if (unit === "mg") return q / 1000;
    if (unit === "kg") return q * 1000;
    if (unit === "mL") return density && Number(density) > 0 ? q * Number(density) : null;
    if (unit === "µL") return density && Number(density) > 0 ? (q / 1000) * Number(density) : null;
    return null;
  }

  function fromGrams(grams, unit, density) {
    if (grams === null || isNaN(Number(grams))) return null;
    const g = Number(grams);
    if (unit === "g") return g;
    if (unit === "mg") return g * 1000;
    if (unit === "kg") return g / 1000;
    if (unit === "mL") return density && Number(density) > 0 ? g / Number(density) : null;
    if (unit === "µL") return density && Number(density) > 0 ? (g / Number(density)) * 1000 : null;
    return null;
  }

  function toMl(qty, unit) {
    if (qty === null || qty === "" || isNaN(Number(qty))) return null;
    const q = Number(qty);
    if (unit === "mL") return q;
    if (unit === "µL") return q / 1000;
    return null;
  }

  function fromMl(ml, unit) {
    if (ml === null || isNaN(Number(ml))) return null;
    return unit === "µL" ? Number(ml) * 1000 : Number(ml);
  }

  function numOrNull(v) {
    if (v === "" || v === null || v === undefined) return null;
    const n = Number(v);
    return isNaN(n) ? null : n;
  }

  function round(v, d = 4) {
    if (v === null || v === undefined || isNaN(v)) return null;
    const p = Math.pow(10, d);
    return Math.round(v * p) / p;
  }

  ns.openSourcePickerModal = function ({ projectId, excludeExpId, currentRow, onPick }) {
    let includeOther = false;
    let query = "";

    const close = ns.openModal({
      title: "Select Material Source",
      wide: true,
      bodyHtml: `
        <div class="field-row" style="margin-bottom:10px;">
          <div class="field" style="margin:0;">
            <label>Option 1: Commercial / External Source</label>
            <div style="display:flex;gap:8px;">
              <input type="text" id="src-comm-text" placeholder="e.g. Sigma-Aldrich, Lot #A123" value="${ns.esc(currentRow.source_type === "commercial" ? currentRow.source_text : "")}" />
              <button type="button" class="btn btn-navy" id="src-comm-apply">Use Commercial</button>
            </div>
          </div>
        </div>
        <hr style="border:none;border-top:1px solid var(--border);margin:14px 0;" />
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:8px;">
          <b>Option 2: From Previous Experiment (Linear Synthesis)</b>
          <label style="font-size:12.5px;display:inline-flex;align-items:center;gap:6px;cursor:pointer;">
            <input type="checkbox" id="src-other-proj" /> Include other projects
          </label>
        </div>
        <input type="text" id="src-search" placeholder="Search by experiment code, product name, or title..." style="margin-bottom:10px;" />
        <div id="src-results" style="max-height:280px;overflow-y:auto;">Loading...</div>
      `,
      onMount: (root, doClose) => {
        const commInput = root.querySelector("#src-comm-text");
        root.querySelector("#src-comm-apply").onclick = () => {
          onPick({
            source_type: "commercial",
            source_exp_id: null,
            source_exp_code: null,
            source_text: commInput.value.trim() || "Commercial",
          });
          doClose();
        };

        const resultsEl = root.querySelector("#src-results");
        const load = async () => {
          resultsEl.innerHTML = `<div class="muted small">Searching experiments...</div>`;
          try {
            const params = new URLSearchParams({
              project_id: String(projectId),
              include_other_projects: includeOther ? "true" : "false",
              q: query,
            });
            if (excludeExpId) params.set("exclude_exp_id", String(excludeExpId));
            const data = await ns.api(`/api/experiments/sources?${params.toString()}`);
            const sources = data.sources || [];
            if (!sources.length) {
              resultsEl.innerHTML = `<div class="empty-state" style="padding:18px;">No matching experiments found.</div>`;
              return;
            }
            resultsEl.innerHTML = `
              <table class="data-table">
                <thead>
                  <tr><th>Exp ID</th><th>Output Product</th><th>MW</th><th>Isolated</th><th>Remaining</th><th></th></tr>
                </thead>
                <tbody>
                  ${sources.map((s) => `
                    <tr>
                      <td class="mono"><b>${ns.esc(s.exp_code)}</b><div class="muted" style="font-size:10.5px;">${ns.esc(s.author_name)}</div></td>
                      <td>${ns.esc(s.output_name || s.title || "—")}</td>
                      <td class="mono">${s.output_mw !== null ? ns.fmtNum(s.output_mw, 2) : "—"}</td>
                      <td class="mono">${s.output_qty_g !== null ? ns.fmtNum(s.output_qty_g, 3) + " g" : "—"}</td>
                      <td class="mono" style="color:${s.remaining_qty_g < 0 ? "#b91c1c" : "var(--teal)"};font-weight:700;">
                        ${ns.fmtNum(s.remaining_qty_g, 3)} g
                      </td>
                      <td style="text-align:right;">
                        <button type="button" class="btn btn-primary btn-xs" data-pick-id="${s.id}">Select</button>
                      </td>
                    </tr>`).join("")}
                </tbody>
              </table>
            `;
            resultsEl.querySelectorAll("[data-pick-id]").forEach((btn) => {
              btn.onclick = () => {
                const picked = sources.find((x) => String(x.id) === btn.dataset.pickId);
                if (!picked) return;
                onPick({
                  source_type: "internal_exp",
                  source_exp_id: picked.id,
                  source_exp_code: picked.exp_code,
                  source_text: picked.exp_code,
                  chemical_name: picked.output_name || picked.title || "",
                  mw: picked.output_mw,
                });
                doClose();
              };
            });
          } catch (err) {
            resultsEl.innerHTML = `<div class="muted">Error: ${ns.esc(err.message)}</div>`;
          }
        };

        root.querySelector("#src-other-proj").onchange = (e) => { includeOther = e.target.checked; load(); };
        let timer = null;
        root.querySelector("#src-search").oninput = (e) => {
          query = e.target.value;
          clearTimeout(timer);
          timer = setTimeout(load, 200);
        };
        load();
      },
    });
    return close;
  };

  ns.StoichTable = function ({ tbody, projectId, expId, reagents = [], readOnly = false, onChange = null }) {
    let rows = (reagents || []).map((r) => {
      const solvent = isSolventRole(r.role);
      const mode = solvent ? "mw" : (r.calc_mode || "mw");
      const defUnit = (solvent || mode === "molarity") ? "mL" : "g";
      let unit = (r.qty_unit || defUnit).replace("uL", "µL");
      if ((solvent || mode === "molarity") && !VOL_UNITS.includes(unit)) unit = "mL";
      if (mode === "catalyst_wt" && !MASS_UNITS.includes(unit)) unit = "g";

      const qtyVal = numOrNull(r.qty_value);
      const eqVal = numOrNull(r.eq);
      const mmolVal = (solvent || mode === "catalyst_wt") ? null : numOrNull(r.mmol);
      const concVal = (solvent || mode === "mw") ? null : numOrNull(r.conc_value);

      let _driver = "qty";
      if (r.is_limiting) _driver = "qty";
      else if (mode === "catalyst_wt") _driver = concVal !== null ? "eq" : "qty";
      else if (solvent) _driver = eqVal !== null ? "eq" : "qty";
      else if (eqVal !== null) _driver = "eq";
      else if (mmolVal !== null && qtyVal === null) _driver = "mmol";

      return {
        chemical_name: r.chemical_name || "",
        role: r.role || "Reagent",
        is_limiting: !solvent && mode !== "catalyst_wt" && Boolean(r.is_limiting),
        qty_value: qtyVal,
        qty_unit: unit,
        density: (solvent || mode === "molarity" || mode === "catalyst_wt") ? null : numOrNull(r.density),
        mw: (solvent || mode === "molarity" || mode === "catalyst_wt") ? null : numOrNull(r.mw),
        mmol: mmolVal,
        eq: (mode === "catalyst_wt") ? null : eqVal,
        source_type: r.source_type || "commercial",
        source_exp_id: r.source_exp_id || null,
        source_exp_code: r.source_exp_code || (r.source_type === "internal_exp" ? r.source_text : null),
        source_text: r.source_text || "",
        calc_mode: mode,
        conc_value: concVal,
        _driver,
      };
    });

    function getLimitingRow() {
      return rows.find((r) => r.is_limiting && !isSolventRole(r.role) && r.calc_mode !== "catalyst_wt") || null;
    }

    function getLimitingMmol() {
      const lim = getLimitingRow();
      return lim && lim.mmol !== null && lim.mmol > 0 ? lim.mmol : null;
    }

    function getLimitingGrams() {
      const lim = getLimitingRow();
      if (!lim) return null;
      const g = toGrams(lim.qty_value, lim.qty_unit, lim.density);
      if (g !== null && g > 0) {
        if (lim.calc_mode === "wt_pct" && lim.conc_value && lim.conc_value > 0) {
          return g * (lim.conc_value / 100);
        }
        return g;
      }
      if (lim.mmol !== null && lim.mmol > 0 && lim.mw !== null && lim.mw > 0) {
        return (lim.mmol * lim.mw) / 1000;
      }
      return null;
    }

    function recalcSolventRow(r, lrGrams) {
      r.is_limiting = false;
      r.mw = null; r.mmol = null; r.density = null; r.conc_value = null;
      if (!VOL_UNITS.includes(r.qty_unit)) r.qty_unit = "mL";
      if (!lrGrams || lrGrams <= 0) return;
      if (r._driver === "eq") {
        r.qty_value = r.eq !== null ? round(fromMl(r.eq * lrGrams, r.qty_unit), 3) : null;
      } else {
        const volMl = toMl(r.qty_value, r.qty_unit);
        r.eq = volMl !== null ? round(volMl / lrGrams, 2) : null;
      }
    }

    function recalcCatalystRow(r, lrGrams) {
      r.is_limiting = false;
      r.mw = null; r.mmol = null; r.density = null; r.eq = null;
      if (!MASS_UNITS.includes(r.qty_unit)) r.qty_unit = "g";
      if (!lrGrams || lrGrams <= 0) return;
      if (r._driver === "eq") {
        if (r.conc_value !== null && r.conc_value >= 0) {
          const catG = lrGrams * (r.conc_value / 100);
          r.qty_value = round(fromGrams(catG, r.qty_unit), 4);
        } else {
          r.qty_value = null;
        }
      } else {
        const catG = toGrams(r.qty_value, r.qty_unit);
        r.conc_value = catG !== null ? round((catG / lrGrams) * 100, 2) : null;
      }
    }

    function recalcLimitingRow(r) {
      r.eq = 1.0;
      const mode = r.calc_mode || "mw";
      if (mode === "molarity") {
        const volMl = toMl(r.qty_value, r.qty_unit);
        if (volMl !== null && r.conc_value && r.conc_value > 0) {
          r.mmol = round(volMl * r.conc_value, 4);
        } else if (r.qty_value === null) {
          r.mmol = null;
        }
        return;
      }
      const g = toGrams(r.qty_value, r.qty_unit, r.density);
      const frac = mode === "wt_pct" && r.conc_value && r.conc_value > 0 ? r.conc_value / 100 : 1.0;
      if (g !== null && r.mw !== null && r.mw > 0) {
        r.mmol = round(((g * frac) / r.mw) * 1000, 4);
      } else if (r._driver === "mmol" && r.mmol !== null && r.mw !== null && r.mw > 0) {
        const actualG = ((r.mmol * r.mw) / 1000) / frac;
        const q = fromGrams(actualG, r.qty_unit, r.density);
        r.qty_value = q !== null ? round(q, 4) : null;
      } else if (r.qty_value === null) {
        r.mmol = null;
      }
    }

    function recalcNonLimitingReagent(r, limMmol, lrGrams) {
      const mode = r.calc_mode || "mw";
      if (mode === "catalyst_wt") {
        recalcCatalystRow(r, lrGrams);
        return;
      }
      const driver = r._driver || "qty";

      if (mode === "molarity") {
        r.mw = null; r.density = null;
        if (!VOL_UNITS.includes(r.qty_unit)) r.qty_unit = "mL";
        if (driver === "eq") {
          if (r.eq !== null && limMmol) {
            r.mmol = round(r.eq * limMmol, 4);
          } else if (r.eq === null) {
            r.mmol = null; r.qty_value = null; return;
          }
          if (r.mmol !== null && r.conc_value && r.conc_value > 0) {
            r.qty_value = round(fromMl(r.mmol / r.conc_value, r.qty_unit), 3);
          } else {
            r.qty_value = null;
          }
        } else if (driver === "mmol") {
          if (r.mmol !== null) {
            if (limMmol) r.eq = round(r.mmol / limMmol, 3);
            r.qty_value = r.conc_value && r.conc_value > 0 ? round(fromMl(r.mmol / r.conc_value, r.qty_unit), 3) : null;
          } else {
            r.eq = null; r.qty_value = null;
          }
        } else {
          const volMl = toMl(r.qty_value, r.qty_unit);
          if (volMl !== null && r.conc_value && r.conc_value > 0) {
            r.mmol = round(volMl * r.conc_value, 4);
            if (limMmol) r.eq = round(r.mmol / limMmol, 3);
          } else if (r.qty_value === null) {
            r.mmol = null; r.eq = null;
          }
        }
        return;
      }

      // Standard 'mw' or Purity '% w/w'
      const frac = mode === "wt_pct" ? (r.conc_value && r.conc_value > 0 ? r.conc_value / 100 : null) : 1.0;

      if (driver === "eq") {
        if (r.eq !== null && limMmol) {
          r.mmol = round(r.eq * limMmol, 4);
        } else if (r.eq === null) {
          r.mmol = null; r.qty_value = null; return;
        }
        if (r.mmol !== null && r.mw !== null && r.mw > 0 && frac !== null) {
          const pureG = (r.mmol * r.mw) / 1000;
          const actualG = pureG / frac;
          const q = fromGrams(actualG, r.qty_unit, r.density);
          r.qty_value = q !== null ? round(q, 4) : null;
        } else {
          r.qty_value = null;
        }
      } else if (driver === "mmol") {
        if (r.mmol !== null) {
          if (limMmol) r.eq = round(r.mmol / limMmol, 3);
          if (r.mw !== null && r.mw > 0 && frac !== null) {
            const pureG = (r.mmol * r.mw) / 1000;
            const actualG = pureG / frac;
            const q = fromGrams(actualG, r.qty_unit, r.density);
            r.qty_value = q !== null ? round(q, 4) : null;
          } else {
            r.qty_value = null;
          }
        } else {
          r.eq = null; r.qty_value = null;
        }
      } else {
        const actualG = toGrams(r.qty_value, r.qty_unit, r.density);
        if (actualG !== null && r.mw !== null && r.mw > 0 && frac !== null) {
          r.mmol = round(((actualG * frac) / r.mw) * 1000, 4);
        } else if (r.qty_value === null) {
          r.mmol = null;
        }
        if (limMmol && r.mmol !== null) {
          r.eq = round(r.mmol / limMmol, 3);
        } else if (r.mmol === null) {
          r.eq = null;
        }
      }
    }

    function recalcDependents() {
      const limMmol = getLimitingMmol();
      const lrGrams = getLimitingGrams();
      for (const r of rows) {
        if (r.is_limiting) continue;
        if (isSolventRole(r.role)) recalcSolventRow(r, lrGrams);
        else recalcNonLimitingReagent(r, limMmol, lrGrams);
      }
    }

    function getCleanRows() {
      return rows.map(({ _driver, ...rest }) => ({ ...rest }));
    }

    function emit() {
      if (onChange) onChange(getCleanRows(), getLimitingMmol());
    }

    function syncAllRowInputs() {
      const active = document.activeElement;
      tbody.querySelectorAll("tr[data-idx]").forEach((tr) => {
        const r = rows[Number(tr.dataset.idx)];
        if (!r) return;
        const solvent = isSolventRole(r.role);
        tr.classList.toggle("limiting-row", r.is_limiting);
        tr.classList.toggle("solvent-row", solvent);
        for (const f of ["qty_value", "mmol", "eq", "conc_value"]) {
          const inp = tr.querySelector(`[data-f='${f}']`);
          if (!inp || inp === active) continue;
          if ((solvent || r.calc_mode === "catalyst_wt") && f === "mmol") {
            inp.value = "";
          } else {
            inp.value = r[f] !== null && r[f] !== undefined ? r[f] : "";
          }
        }
      });
    }

    function render() {
      if (!rows.length) {
        tbody.innerHTML = `<tr><td colspan="11" class="muted" style="text-align:center;padding:14px;">No reagents added yet. Click <b>+ Add Reagent</b> to begin.</td></tr>`;
        return;
      }
      const dis = readOnly ? "disabled" : "";
      tbody.innerHTML = rows.map((r, i) => {
        const solvent = isSolventRole(r.role);
        const mode = solvent ? "mw" : (r.calc_mode || "mw");
        const isCat = !solvent && mode === "catalyst_wt";
        const isMol = !solvent && mode === "molarity";
        const isPct = !solvent && mode === "wt_pct";
        const unitOpts = (solvent || isMol) ? VOL_UNITS : (isCat ? MASS_UNITS : UNITS);
        const srcLabel = r.source_type === "internal_exp"
          ? (r.source_exp_code || r.source_text || "Linked Exp")
          : (r.source_text || "Commercial");

        const densityCell = (solvent || isMol || isCat)
          ? `<div class="muted" style="text-align:center;font-size:11px;">—</div>`
          : `<input type="number" step="any" data-f="density" value="${r.density !== null ? r.density : ""}" placeholder="opt." ${dis} style="width:62px;" class="mono" title="Density (g/mL) for liquid mL/µL calculation" />`;

        let mwCell = "";
        if (solvent || isCat) {
          mwCell = `<div class="muted" style="text-align:center;font-size:11px;">—</div>`;
        } else if (isMol) {
          mwCell = `<div class="conc-wrap"><input type="number" step="any" data-f="conc_value" value="${r.conc_value !== null ? r.conc_value : ""}" placeholder="1.6" ${dis} style="width:58px;" class="mono" title="Solution molarity (mol/L, e.g. 1.6 for 1.6M n-BuLi)" /><span class="conc-tag">M</span></div>`;
        } else if (isPct) {
          mwCell = `<div style="display:flex;flex-direction:column;gap:2px;">
            <input type="number" step="any" data-f="mw" value="${r.mw !== null ? r.mw : ""}" placeholder="MW" ${dis} style="width:72px;" class="mono" />
            <div class="conc-wrap"><input type="number" step="any" data-f="conc_value" value="${r.conc_value !== null ? r.conc_value : ""}" placeholder="60" ${dis} style="width:50px;" class="mono" title="% w/w assay/purity (e.g. 60 for 60% NaH)" /><span class="conc-tag">%</span></div>
          </div>`;
        } else {
          mwCell = `<input type="number" step="any" data-f="mw" value="${r.mw !== null ? r.mw : ""}" placeholder="g/mol" ${dis} style="width:72px;" class="mono" />`;
        }

        const mmolCell = (solvent || isCat)
          ? `<div class="muted" style="text-align:center;font-size:11px;">—</div>`
          : `<input type="number" step="any" data-f="mmol" value="${r.mmol !== null ? r.mmol : ""}" placeholder="0" ${dis} style="width:74px;" class="mono" />`;

        let eqCell = "";
        if (isCat) {
          eqCell = `<div class="conc-wrap"><input type="number" step="any" data-f="conc_value" value="${r.conc_value !== null ? r.conc_value : ""}" placeholder="10" title="Catalyst loading % w/w of LR mass (e.g. 10 = 10% of SM weight)" ${dis} style="width:52px;" class="mono" /><span class="conc-tag">wt%</span></div>`;
        } else if (solvent) {
          eqCell = `<div class="conc-wrap"><input type="number" step="any" data-f="eq" value="${r.eq !== null ? r.eq : ""}" placeholder="20" title="Solvent volume factor (mL per 1 g of Limiting Reagent)" ${dis} style="width:56px;" class="mono" /><span class="conc-tag">V</span></div>`;
        } else {
          eqCell = `<input type="number" step="any" data-f="eq" value="${r.eq !== null ? r.eq : ""}" placeholder="${r.is_limiting ? "1" : "eq"}" title="Equivalents relative to Limiting Reagent" ${readOnly || r.is_limiting ? "disabled" : ""} style="width:62px;" class="mono" />`;
        }

        return `
          <tr data-idx="${i}" class="${r.is_limiting ? "limiting-row" : ""} ${solvent ? "solvent-row" : ""} ${isCat ? "catalyst-row" : ""}">
            <td style="text-align:center;">
              <input type="radio" name="limiting_reagent" title="${(solvent || isCat) ? "Cannot be Limiting Reagent" : "Mark as Limiting Reagent (1.00 eq)"}" ${r.is_limiting ? "checked" : ""} ${readOnly || solvent || isCat ? "disabled" : ""} data-f="is_limiting" />
            </td>
            <td><input type="text" data-f="chemical_name" value="${ns.esc(r.chemical_name)}" placeholder="${solvent ? "Solvent name" : isCat ? "e.g. 10% Pd/C" : isMol ? "e.g. n-BuLi (1.6M)" : isPct ? "e.g. NaH (60%)" : "Chemical name"}" ${dis} style="min-width:138px;" /></td>
            <td>
              <select data-f="role" ${dis} style="min-width:108px;">
                ${ROLES.map((role) => `<option value="${ns.esc(role)}" ${r.role === role ? "selected" : ""}>${ns.esc(role)}</option>`).join("")}
              </select>
              ${!solvent ? `
                <select data-f="calc_mode" class="mode-mini-sel" ${dis} title="Calculation mode for special reagents">
                  ${CALC_MODES.map((m) => `<option value="${m.id}" ${mode === m.id ? "selected" : ""}>${m.label}</option>`).join("")}
                </select>
              ` : ""}
            </td>
            <td><input type="number" step="any" data-f="qty_value" value="${r.qty_value !== null ? r.qty_value : ""}" placeholder="0" ${dis} style="width:74px;" class="mono" /></td>
            <td>
              <select data-f="qty_unit" ${dis} style="width:60px;">
                ${unitOpts.map((u) => `<option value="${u}" ${r.qty_unit === u ? "selected" : ""}>${u}</option>`).join("")}
              </select>
            </td>
            <td>${densityCell}</td>
            <td>${mwCell}</td>
            <td>${mmolCell}</td>
            <td>${eqCell}</td>
            <td>
              <button type="button" class="src-cell-btn ${r.source_type === "internal_exp" ? "internal" : ""}" data-src-btn="${i}" title="${ns.esc(srcLabel)}" ${dis}>
                ${r.source_type === "internal_exp" ? "🔗 " : ""}${ns.esc(srcLabel)}
              </button>
            </td>
            <td style="text-align:center;">
              <button type="button" class="btn btn-xs btn-danger" data-del="${i}" title="Remove row" ${dis}>&times;</button>
            </td>
          </tr>
        `;
      }).join("");

      tbody.querySelectorAll("tr[data-idx]").forEach((tr) => {
        const idx = Number(tr.dataset.idx);
        const r = rows[idx];
        const solvent = isSolventRole(r.role);

        tr.querySelector("[data-f='is_limiting']").onchange = () => {
          if (isSolventRole(r.role) || r.calc_mode === "catalyst_wt") return;
          rows.forEach((x, xi) => { x.is_limiting = xi === idx; });
          r._driver = "qty";
          recalcLimitingRow(r);
          recalcDependents();
          render();
          emit();
        };

        tr.querySelector("[data-f='chemical_name']").oninput = (e) => {
          r.chemical_name = e.target.value;
          emit();
        };

        tr.querySelector("[data-f='role']").onchange = (e) => {
          const prevSolvent = isSolventRole(r.role);
          r.role = e.target.value;
          const nowSolvent = isSolventRole(r.role);
          if (nowSolvent && !prevSolvent) {
            r.is_limiting = false; r.calc_mode = "mw"; r.conc_value = null;
            r.density = null; r.mw = null; r.mmol = null;
            r.qty_unit = VOL_UNITS.includes(r.qty_unit) ? r.qty_unit : "mL";
            r._driver = r.eq !== null ? "eq" : "qty";
            recalcSolventRow(r, getLimitingGrams());
          } else if (!nowSolvent && prevSolvent) {
            r.qty_unit = "g";
            r._driver = r.eq !== null ? "eq" : "qty";
            recalcNonLimitingReagent(r, getLimitingMmol(), getLimitingGrams());
          }
          render();
          emit();
        };

        const modeSel = tr.querySelector("[data-f='calc_mode']");
        if (modeSel) {
          modeSel.onchange = (e) => {
            const nextMode = e.target.value;
            r.calc_mode = nextMode;
            r.conc_value = null;
            if (nextMode === "molarity") {
              r.mw = null; r.density = null;
              r.qty_unit = VOL_UNITS.includes(r.qty_unit) ? r.qty_unit : "mL";
              r._driver = r.is_limiting ? "qty" : (r.eq !== null ? "eq" : "qty");
            } else if (nextMode === "catalyst_wt") {
              r.is_limiting = false; r.mw = null; r.mmol = null; r.density = null; r.eq = null;
              r.qty_unit = MASS_UNITS.includes(r.qty_unit) ? r.qty_unit : "g";
              r._driver = "eq";
            } else if (nextMode === "wt_pct") {
              r.qty_unit = UNITS.includes(r.qty_unit) ? r.qty_unit : "g";
              r._driver = r.is_limiting ? "qty" : (r.eq !== null ? "eq" : "qty");
            } else {
              r.qty_unit = UNITS.includes(r.qty_unit) ? r.qty_unit : "g";
              r._driver = r.is_limiting ? "qty" : (r.eq !== null ? "eq" : "qty");
            }
            if (r.is_limiting) {
              recalcLimitingRow(r);
              recalcDependents();
            } else {
              recalcNonLimitingReagent(r, getLimitingMmol(), getLimitingGrams());
            }
            render();
            emit();
          };
        }

        tr.querySelector("[data-f='qty_value']").oninput = (e) => {
          r.qty_value = numOrNull(e.target.value);
          r._driver = "qty";
          if (r.is_limiting) {
            recalcLimitingRow(r);
            recalcDependents();
          } else if (solvent) {
            recalcSolventRow(r, getLimitingGrams());
          } else {
            recalcNonLimitingReagent(r, getLimitingMmol(), getLimitingGrams());
          }
          syncAllRowInputs();
          emit();
        };

        tr.querySelector("[data-f='qty_unit']").onchange = (e) => {
          r.qty_unit = e.target.value;
          if (r.is_limiting) {
            recalcLimitingRow(r);
            recalcDependents();
          } else if (solvent) {
            recalcSolventRow(r, getLimitingGrams());
          } else {
            recalcNonLimitingReagent(r, getLimitingMmol(), getLimitingGrams());
          }
          syncAllRowInputs();
          emit();
        };

        const densityInp = tr.querySelector("[data-f='density']");
        if (densityInp) {
          densityInp.oninput = (e) => {
            r.density = numOrNull(e.target.value);
            if (r.is_limiting) { recalcLimitingRow(r); recalcDependents(); }
            else recalcNonLimitingReagent(r, getLimitingMmol(), getLimitingGrams());
            syncAllRowInputs();
            emit();
          };
        }

        const mwInp = tr.querySelector("[data-f='mw']");
        if (mwInp) {
          mwInp.oninput = (e) => {
            r.mw = numOrNull(e.target.value);
            if (r.is_limiting) { recalcLimitingRow(r); recalcDependents(); }
            else recalcNonLimitingReagent(r, getLimitingMmol(), getLimitingGrams());
            syncAllRowInputs();
            emit();
          };
        }

        const concInp = tr.querySelector("[data-f='conc_value']");
        if (concInp) {
          concInp.oninput = (e) => {
            r.conc_value = numOrNull(e.target.value);
            if (r.calc_mode === "catalyst_wt") r._driver = "eq";
            if (r.is_limiting) { recalcLimitingRow(r); recalcDependents(); }
            else recalcNonLimitingReagent(r, getLimitingMmol(), getLimitingGrams());
            syncAllRowInputs();
            emit();
          };
        }

        const mmolInp = tr.querySelector("[data-f='mmol']");
        if (mmolInp) {
          mmolInp.oninput = (e) => {
            r.mmol = numOrNull(e.target.value);
            r._driver = "mmol";
            if (r.is_limiting) {
              if (r.calc_mode === "molarity" && r.conc_value && r.conc_value > 0 && r.mmol !== null) {
                r.qty_value = round(fromMl(r.mmol / r.conc_value, r.qty_unit), 3);
              } else if (r.mmol !== null && r.mw !== null && r.mw > 0) {
                const frac = r.calc_mode === "wt_pct" && r.conc_value && r.conc_value > 0 ? r.conc_value / 100 : 1.0;
                const actualG = ((r.mmol * r.mw) / 1000) / frac;
                const q = fromGrams(actualG, r.qty_unit, r.density);
                r.qty_value = q !== null ? round(q, 4) : null;
              }
              recalcDependents();
            } else {
              recalcNonLimitingReagent(r, getLimitingMmol(), getLimitingGrams());
            }
            syncAllRowInputs();
            emit();
          };
        }

        const eqInp = tr.querySelector("[data-f='eq']");
        if (eqInp) {
          eqInp.oninput = (e) => {
            if (r.is_limiting) { r.eq = 1.0; return; }
            r.eq = numOrNull(e.target.value);
            r._driver = "eq";
            if (solvent) recalcSolventRow(r, getLimitingGrams());
            else recalcNonLimitingReagent(r, getLimitingMmol(), getLimitingGrams());
            syncAllRowInputs();
            emit();
          };
        }

        tr.querySelector("[data-src-btn]").onclick = () => {
          if (readOnly) return;
          ns.openSourcePickerModal({
            projectId,
            excludeExpId: expId,
            currentRow: r,
            onPick: (picked) => {
              r.source_type = picked.source_type;
              r.source_exp_id = picked.source_exp_id;
              r.source_exp_code = picked.source_exp_code;
              r.source_text = picked.source_text;
              if (picked.source_type === "internal_exp") {
                if (picked.chemical_name) r.chemical_name = picked.chemical_name;
                if (!solvent && r.calc_mode !== "molarity" && r.calc_mode !== "catalyst_wt" && picked.mw !== null && picked.mw !== undefined) {
                  r.mw = Number(picked.mw);
                }
                if (r.is_limiting) { recalcLimitingRow(r); recalcDependents(); }
                else if (!solvent) recalcNonLimitingReagent(r, getLimitingMmol(), getLimitingGrams());
              }
              render();
              emit();
            },
          });
        };

        tr.querySelector("[data-del]").onclick = () => {
          if (readOnly) return;
          rows.splice(idx, 1);
          recalcDependents();
          render();
          emit();
        };
      });
    }

    render();

    return {
      addRow: () => {
        if (readOnly) return;
        const isFirst = rows.length === 0;
        rows.push({
          chemical_name: "",
          role: isFirst ? "SM / Substrate" : "Reagent",
          is_limiting: isFirst,
          qty_value: null,
          qty_unit: "g",
          density: null,
          mw: null,
          mmol: null,
          eq: isFirst ? 1.0 : null,
          source_type: "commercial",
          source_exp_id: null,
          source_exp_code: null,
          source_text: "",
          calc_mode: "mw",
          conc_value: null,
          _driver: isFirst ? "qty" : "eq",
        });
        render();
        emit();
      },
      getRows: getCleanRows,
      getLimitingMmol,
    };
  };
})(window.ELN);
