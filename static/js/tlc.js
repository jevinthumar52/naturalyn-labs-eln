/* Interactive HTML5 Canvas TLC Plate Drawer — 2.5H × 1W with auto Co-spot mirroring */
window.ELN = window.ELN || {};

(function (ns) {
  const LANES_3 = ["SM", "Co", "RM"];
  const LANES_4 = ["SM1", "SM2", "Co", "RM"];
  const INTENSITIES = ["major", "minor", "faint", "streak"];
  const SPOT_COLORS = [
    { name: "Dark (UV 254)", hex: "#1e293b" },
    { name: "Blue (UV 365)", hex: "#2563eb" },
    { name: "Green/Teal", hex: "#4b991c" },
    { name: "Purple (Ninhydrin)", hex: "#7c3aed" },
    { name: "Amber (KMnO4)", hex: "#d97706" },
    { name: "Red/Pink", hex: "#dc2626" },
  ];

  ns.TLCDrawer = function ({
    canvas,
    rfTableBody,
    spotEditorEl,
    readOnly = false,
    spots = [],
    twoStartingMaterials = false,
    onChange = null,
  }) {
    const ctx = canvas.getContext("2d");
    const DPR = Math.min(window.devicePixelRatio || 1, 2);

    // Compact outer canvas hosting an exact 2.5 height : 1 width silica plate
    let isTwoSM = Boolean(
      twoStartingMaterials ||
        (spots || []).some((s) => s.lane === "SM1" || s.lane === "SM2")
    );

    const W = 186;
    const H = 290;
    canvas.width = W * DPR;
    canvas.height = H * DPR;
    canvas.style.width = W + "px";
    canvas.style.height = H + "px";
    ctx.scale(DPR, DPR);

    // Exact 2.5 : 1 plate dimensions (height = 2.5 × width)
    const getGeometry = () => {
      const plateW = isTwoSM ? 96 : 92; // 240 / 96 = 2.5 | 230 / 92 = 2.5
      const plateH = plateW * 2.5;
      const plateX = Math.round((W - plateW) / 2) + 12;
      const plateY = 14;
      const baseY = plateY + plateH - plateH * 0.10;
      const frontY = plateY + plateH * 0.10;
      return {
        lanes: isTwoSM ? LANES_4 : LANES_3,
        plate: { x: plateX, y: plateY, w: plateW, h: plateH },
        baseY,
        frontY,
        runDist: baseY - frontY,
      };
    };

    // Keep only primary editable spots (SM/SM1/SM2/RM); Co is always auto-mirrored
    const normalizeIncoming = (list) => {
      const out = [];
      (list || []).forEach((s, i) => {
        let lane = String(s.lane || "RM");
        if (lane === "Product") lane = "RM";
        if (lane === "Co" || lane === "Co-spot") return; // auto-mirrored
        if (!["SM", "SM1", "SM2", "RM"].includes(lane)) return;
        if (isTwoSM && lane === "SM") lane = "SM1";
        if (!isTwoSM && (lane === "SM1" || lane === "SM2")) lane = "SM";
        out.push({
          id: s.id || `sp_${Date.now()}_${i}`,
          lane,
          rf: Math.round(Math.max(0, Math.min(1, Number(s.rf) || 0)) * 100) / 100,
          intensity: INTENSITIES.includes(s.intensity) ? s.intensity : "major",
          color: s.color || "#1e293b",
          label: s.label || "",
        });
      });
      return out;
    };

    let stateSpots = normalizeIncoming(spots);
    let selectedId = null;
    let draggingId = null;
    let didDrag = false;
    let activeColor = "#1e293b";
    let activeIntensity = "major";

    function computeCoSpots(sourceSpots) {
      const seen = new Set();
      const co = [];
      for (const sp of sourceSpots) {
        const key = `${sp.rf.toFixed(2)}|${sp.intensity}|${sp.color}`;
        if (seen.has(key)) continue;
        seen.add(key);
        co.push({
          id: `co_${sp.id}`,
          lane: "Co",
          rf: sp.rf,
          intensity: sp.intensity,
          color: sp.color,
          label: sp.label || "",
          mirrored: true,
        });
      }
      return co;
    }

    function laneCenterX(geom, lane) {
      const idx = geom.lanes.indexOf(lane);
      return geom.plate.x + (geom.plate.w / geom.lanes.length) * (idx + 0.5);
    }

    function nearestEditableLane(geom, x) {
      const rel = (x - geom.plate.x) / geom.plate.w;
      const idx = Math.max(0, Math.min(geom.lanes.length - 1, Math.floor(rel * geom.lanes.length)));
      return geom.lanes[idx];
    }

    function yToRf(geom, y) {
      const rf = (geom.baseY - y) / geom.runDist;
      return Math.round(Math.max(0, Math.min(1, rf)) * 100) / 100;
    }

    function rfToY(geom, rf) {
      return geom.baseY - Math.max(0, Math.min(1, rf)) * geom.runDist;
    }

    function drawSingleSpot(geom, sp, isSel) {
      const cx = laneCenterX(geom, sp.lane);
      const cy = rfToY(geom, sp.rf);
      const rMaj = isTwoSM ? 5.2 : 6.0;

      ctx.save();
      if (sp.intensity === "major") {
        ctx.fillStyle = sp.color;
        ctx.globalAlpha = 0.92;
        ctx.beginPath();
        ctx.ellipse(cx, cy, rMaj, rMaj * 0.82, 0, 0, Math.PI * 2);
        ctx.fill();
        ctx.globalAlpha = 1;
        ctx.strokeStyle = isSel ? "#0ea5e9" : "#173b1e";
        ctx.lineWidth = isSel ? 2.2 : 0.85;
        ctx.stroke();
      } else if (sp.intensity === "minor") {
        ctx.fillStyle = sp.color;
        ctx.globalAlpha = 0.72;
        ctx.beginPath();
        ctx.ellipse(cx, cy, rMaj * 0.7, rMaj * 0.58, 0, 0, Math.PI * 2);
        ctx.fill();
        ctx.globalAlpha = 1;
        ctx.strokeStyle = isSel ? "#0ea5e9" : "#334155";
        ctx.lineWidth = isSel ? 2.0 : 0.7;
        ctx.stroke();
      } else if (sp.intensity === "faint") {
        ctx.fillStyle = sp.color;
        ctx.globalAlpha = 0.28;
        ctx.beginPath();
        ctx.ellipse(cx, cy, rMaj * 0.68, rMaj * 0.56, 0, 0, Math.PI * 2);
        ctx.fill();
        ctx.globalAlpha = 0.9;
        ctx.setLineDash([2.2, 2]);
        ctx.strokeStyle = isSel ? "#0ea5e9" : "#64748b";
        ctx.lineWidth = isSel ? 2.0 : 0.85;
        ctx.stroke();
        ctx.setLineDash([]);
      } else {
        ctx.fillStyle = sp.color;
        ctx.globalAlpha = 0.55;
        ctx.beginPath();
        ctx.roundRect(cx - 3.6, cy - 16, 7.2, 32, 3.5);
        ctx.fill();
        ctx.globalAlpha = 1;
        ctx.strokeStyle = isSel ? "#0ea5e9" : "#334155";
        ctx.lineWidth = isSel ? 2.0 : 0.7;
        ctx.stroke();
      }
      ctx.restore();
    }

    function draw() {
      const geom = getGeometry();
      const { plate, baseY, frontY, lanes } = geom;
      ctx.clearRect(0, 0, W, H);

      // Silica plate rectangle (exact 2.5H × 1W)
      ctx.fillStyle = "#f9fcf7";
      ctx.fillRect(plate.x, plate.y, plate.w, plate.h);
      ctx.strokeStyle = "#173b1e";
      ctx.lineWidth = 1.5;
      ctx.strokeRect(plate.x, plate.y, plate.w, plate.h);

      // Subtle tint on auto-derived Co column
      const coIdx = lanes.indexOf("Co");
      if (coIdx >= 0) {
        const lw = plate.w / lanes.length;
        ctx.fillStyle = "rgba(75, 153, 28, 0.05)";
        ctx.fillRect(plate.x + lw * coIdx, plate.y + 1, lw, plate.h - 2);
      }

      // Rf grid ticks (0.2 intervals)
      ctx.font = "9.5px Consolas, monospace";
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      for (let t = 0; t <= 10; t += 2) {
        const rf = t / 10;
        const y = rfToY(geom, rf);
        ctx.strokeStyle = t === 0 ? "#506454" : t === 10 ? "#4b991c" : "#e3ece0";
        ctx.lineWidth = t === 0 || t === 10 ? 1.1 : 0.7;
        ctx.setLineDash(t === 0 ? [3, 2.5] : t === 10 ? [4, 2.5] : []);
        ctx.beginPath();
        ctx.moveTo(plate.x, y);
        ctx.lineTo(plate.x + plate.w, y);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = t === 10 ? "#4b991c" : "#506454";
        ctx.fillText(rf.toFixed(1), plate.x - 6, y);
      }

      // Subtle lane dividers
      ctx.strokeStyle = "#e6efe2";
      ctx.lineWidth = 0.8;
      for (let i = 1; i < lanes.length; i++) {
        const lx = plate.x + (plate.w / lanes.length) * i;
        ctx.beginPath();
        ctx.moveTo(lx, frontY);
        ctx.lineTo(lx, baseY);
        ctx.stroke();
      }

      // Lane labels & baseline ticks
      ctx.font = `bold ${isTwoSM ? "9.5px" : "10.5px"} 'Segoe UI', system-ui, sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      for (const lane of lanes) {
        const cx = laneCenterX(geom, lane);
        ctx.fillStyle = lane === "Co" ? "#4b991c" : "#173b1e";
        ctx.fillText(lane, cx, plate.y + plate.h + 7);
        ctx.strokeStyle = "#475569";
        ctx.lineWidth = 1.1;
        ctx.beginPath();
        ctx.moveTo(cx, baseY - 2.5);
        ctx.lineTo(cx, baseY + 2.5);
        ctx.stroke();
      }

      // Draw primary spots + automatically mirrored Co spots
      for (const sp of stateSpots) {
        drawSingleSpot(geom, sp, sp.id === selectedId);
      }
      const coSpots = computeCoSpots(stateSpots);
      for (const csp of coSpots) {
        const isTwinSelected = Boolean(selectedId && csp.id === `co_${selectedId}`);
        drawSingleSpot(geom, csp, isTwinSelected);
      }

      // Compact vertical axis label
      ctx.save();
      ctx.translate(10, plate.y + plate.h / 2);
      ctx.rotate(-Math.PI / 2);
      ctx.font = "bold 9px 'Segoe UI', sans-serif";
      ctx.fillStyle = "#506454";
      ctx.textAlign = "center";
      ctx.fillText("Rf (2.5 : 1)", 0, 0);
      ctx.restore();
    }

    function renderRfTable() {
      if (!rfTableBody) return;
      const geom = getGeometry();
      if (!stateSpots.length) {
        rfTableBody.innerHTML = `<tr><td colspan="4" class="muted">Click <b>${geom.lanes.filter((l) => l !== "Co").join(" / ")}</b> on the plate to add spots. <b>Co</b> mirrors automatically.</td></tr>`;
        return;
      }
      const sorted = [...stateSpots].sort((a, b) => {
        const li = geom.lanes.indexOf(a.lane) - geom.lanes.indexOf(b.lane);
        return li !== 0 ? li : b.rf - a.rf;
      });
      rfTableBody.innerHTML = sorted
        .map(
          (sp) => `
          <tr data-spot-id="${ns.esc(sp.id)}" style="cursor:pointer; ${sp.id === selectedId ? "background:var(--leaf-soft);" : ""}">
            <td><b>${ns.esc(sp.lane)}</b></td>
            <td class="mono"><b>${sp.rf.toFixed(2)}</b></td>
            <td><span class="badge badge-navy">${ns.esc(sp.intensity)}</span></td>
            <td style="text-align:left;">${ns.esc(sp.label || "—")}</td>
          </tr>`
        )
        .join("");
      rfTableBody.querySelectorAll("tr[data-spot-id]").forEach((tr) => {
        tr.onclick = () => {
          selectedId = tr.dataset.spotId;
          refresh();
        };
      });
    }

    function renderSpotEditor() {
      if (!spotEditorEl) return;
      const sp = stateSpots.find((s) => s.id === selectedId);
      if (!sp) {
        spotEditorEl.innerHTML = readOnly
          ? `<div class="muted small">Read-only mode.</div>`
          : `<div class="muted small mt-1">Click SM / RM to spot. <b>Co</b> mirrors automatically at same R<sub>f</sub>.</div>`;
        return;
      }
      if (readOnly) {
        spotEditorEl.innerHTML = `<div class="spot-editor"><b>${ns.esc(sp.lane)}</b> &middot; R<sub>f</sub> ${sp.rf.toFixed(2)} (${ns.esc(sp.intensity)})</div>`;
        return;
      }
      spotEditorEl.innerHTML = `
        <div class="spot-editor">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:5px;gap:6px;">
            <b>${ns.esc(sp.lane)} &middot; R<sub>f</sub> <span class="mono">${sp.rf.toFixed(2)}</span></b>
            <button type="button" class="btn btn-xs btn-danger" id="tlc-del-spot">&times;</button>
          </div>
          <div class="flex-gap" style="gap:4px;">
            ${INTENSITIES.map(
              (intName) =>
                `<button type="button" class="chip ${sp.intensity === intName ? "active" : ""}" data-int="${intName}" style="padding:2px 7px;font-size:11px;">${intName}</button>`
            ).join("")}
          </div>
          <div class="flex-gap mt-1" style="gap:4px;">
            ${SPOT_COLORS.map(
              (c) =>
                `<button type="button" title="${c.name}" data-col="${c.hex}" style="width:16px;height:16px;border-radius:50%;border:${sp.color === c.hex ? "2px solid #173b1e" : "1px solid #cbd5e1"};background:${c.hex};cursor:pointer;"></button>`
            ).join("")}
          </div>
          <input type="text" id="tlc-spot-label" placeholder="Spot note..." value="${ns.esc(sp.label)}" class="mt-1" style="padding:4px 7px;font-size:11.5px;" />
        </div>
      `;
      spotEditorEl.querySelector("#tlc-del-spot").onclick = () => {
        stateSpots = stateSpots.filter((s) => s.id !== sp.id);
        selectedId = null;
        emit();
        refresh();
      };
      spotEditorEl.querySelectorAll("[data-int]").forEach((btn) => {
        btn.onclick = () => {
          sp.intensity = btn.dataset.int;
          activeIntensity = sp.intensity;
          emit();
          refresh();
        };
      });
      spotEditorEl.querySelectorAll("[data-col]").forEach((btn) => {
        btn.onclick = () => {
          sp.color = btn.dataset.col;
          activeColor = sp.color;
          emit();
          refresh();
        };
      });
      const lbl = spotEditorEl.querySelector("#tlc-spot-label");
      lbl.oninput = () => {
        sp.label = lbl.value;
        emit();
        renderRfTable();
      };
    }

    function refresh() {
      draw();
      renderRfTable();
      renderSpotEditor();
    }

    function emit() {
      if (onChange) onChange(getAllSpotsWithCo());
    }

    function getAllSpotsWithCo() {
      const prim = stateSpots.map((s) => ({ ...s }));
      const co = computeCoSpots(stateSpots).map(({ mirrored, ...rest }) => rest);
      return prim.concat(co);
    }

    function pointerPos(evt) {
      const rect = canvas.getBoundingClientRect();
      return {
        x: ((evt.clientX - rect.left) / rect.width) * W,
        y: ((evt.clientY - rect.top) / rect.height) * H,
      };
    }

    function hitSpot(geom, x, y) {
      for (let i = stateSpots.length - 1; i >= 0; i--) {
        const sp = stateSpots[i];
        const cx = laneCenterX(geom, sp.lane);
        const cy = rfToY(geom, sp.rf);
        const ry = sp.intensity === "streak" ? 18 : 10;
        if (Math.abs(x - cx) <= 12 && Math.abs(y - cy) <= ry) return sp;
      }
      return null;
    }

    canvas.style.cursor = readOnly ? "default" : "crosshair";

    canvas.onpointerdown = (evt) => {
      if (readOnly) return;
      const geom = getGeometry();
      const { x, y } = pointerPos(evt);
      const { plate } = geom;
      if (x < plate.x || x > plate.x + plate.w || y < plate.y || y > plate.y + plate.h) return;

      const hit = hitSpot(geom, x, y);
      if (hit) {
        selectedId = hit.id;
        draggingId = hit.id;
        didDrag = false;
        canvas.setPointerCapture(evt.pointerId);
        refresh();
        return;
      }

      const lane = nearestEditableLane(geom, x);
      if (lane === "Co") {
        ns.toast("Co lane automatically mirrors SM and RM spots at the same Rf.", "info", 2400);
        return;
      }

      const newSpot = {
        id: `sp_${Date.now()}_${Math.floor(Math.random() * 1000)}`,
        lane,
        rf: yToRf(geom, y),
        intensity: activeIntensity,
        color: activeColor,
        label: "",
      };
      stateSpots.push(newSpot);
      selectedId = newSpot.id;
      draggingId = newSpot.id;
      didDrag = false;
      canvas.setPointerCapture(evt.pointerId);
      emit();
      refresh();
    };

    canvas.onpointermove = (evt) => {
      if (readOnly || !draggingId) return;
      const sp = stateSpots.find((s) => s.id === draggingId);
      if (!sp) return;
      const geom = getGeometry();
      const { x, y } = pointerPos(evt);
      didDrag = true;
      sp.rf = yToRf(geom, y);
      if (x >= geom.plate.x && x <= geom.plate.x + geom.plate.w) {
        const lane = nearestEditableLane(geom, x);
        if (lane !== "Co") sp.lane = lane;
      }
      refresh();
    };

    canvas.onpointerup = () => {
      if (draggingId) {
        draggingId = null;
        if (didDrag) emit();
      }
    };

    refresh();

    return {
      getSpots: getAllSpotsWithCo,
      isTwoStartingMaterials: () => isTwoSM,
      setTwoStartingMaterials: (flag, silent = false) => {
        const next = Boolean(flag);
        if (next === isTwoSM) return;
        isTwoSM = next;
        // Remap SM <-> SM1 seamlessly without losing any spots
        stateSpots.forEach((s) => {
          if (isTwoSM && s.lane === "SM") s.lane = "SM1";
          if (!isTwoSM && (s.lane === "SM1" || s.lane === "SM2")) s.lane = "SM";
        });
        if (!silent) emit();
        refresh();
      },
      clearAll: () => {
        if (readOnly) return;
        stateSpots = [];
        selectedId = null;
        emit();
        refresh();
      },
      toPngDataUrl: () => {
        const prevSel = selectedId;
        selectedId = null;
        draw();
        const url = canvas.toDataURL("image/png");
        selectedId = prevSel;
        draw();
        return url;
      },
    };
  };
})(window.ELN);
