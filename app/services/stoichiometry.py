"""Stoichiometry math supporting standard MW, Solution Molarity (M),
Purity/Dispersion (% w/w), Heterogeneous Catalysts (% w/w loading),
Solvent Volume factor (V), % Yield, and ERA hazard detection.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from app.db import utc_now_iso

# Common high-risk chemicals warranting ERA Level = HIGH
_ERA_HAZARD_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("n-BuLi / BuLi", re.compile(r"\b(n|s|t|sec|tert)?-?\s*buli\b|\bbutyllithium\b|\b(me|ph)li\b", re.I)),
    ("Hydride (LiAlH4 / NaH / KH / DIBAL)", re.compile(r"\blialh4\b|\blah\b|\bnah\b|\bkh\b|\bcah2\b|\bdibal(-h)?\b|\bsodium\s+hydride\b|\blithium\s+aluminium\s+hydride\b", re.I)),
    ("Pd/C / Pt / Raney Ni catalyst", re.compile(r"\bpd\s*/\s*c\b|\bpd-c\b|\bpt\s*/\s*c\b|\bpto2\b|\braney\s*ni\b|\bra-ni\b|\bpalladium\s+on\s+carbon\b", re.I)),
    ("Grignard / Organometallic", re.compile(r"\b\w*mg(br|cl|i)\b|\bgrignard\b|\balme3\b|\bet2zn\b|\blda\b|\b(na|k|li)hmds\b", re.I)),
    ("Borane / BH3", re.compile(r"\bbh3\b|\bb2h6\b|\bborane\b", re.I)),
    ("Azide / Cyanide / Peroxide", re.compile(r"\bnan3\b|\btmsn3\b|\bazide\b|\bm-?cpba\b|\bh2o2\b|\bperoxide\b|\b(na|k)cn\b|\bcyanide\b|\bdiazomethane\b", re.I)),
    ("Highly corrosive / toxic", re.compile(r"\bhf\b|\bbr2\b|\bbromine\b|\bsocl2\b|\bpocl3\b|\b(tri)?phosgene\b|\bcocl2\b|\boso4\b|\bcro3\b|\bk2cr2o7\b", re.I)),
]


def detect_era_hazards(reagents: list[dict[str, Any]]) -> list[str]:
    """Return list of hazardous chemical names detected in the stoichiometry table."""
    hits: list[str] = []
    seen: set[str] = set()
    for r in reagents:
        name = (r.get("chemical_name") or "").strip()
        if not name:
            continue
        for _label, pat in _ERA_HAZARD_PATTERNS:
            if pat.search(name):
                if name.lower() not in seen:
                    seen.add(name.lower())
                    hits.append(name)
                break
    return hits


def is_solvent_role(role: str | None) -> bool:
    return (role or "").strip().lower() == "solvent"


def qty_to_grams(qty_value: float | None, qty_unit: str, density: float | None = None) -> float | None:
    """Convert reagent quantity to grams for mmol calculation and ledger tracking."""
    if qty_value is None:
        return None
    try:
        qty = float(qty_value)
    except (TypeError, ValueError):
        return None
    if qty < 0:
        return None

    unit = (qty_unit or "g").replace("uL", "µL")
    if unit == "g":
        return qty
    if unit == "mg":
        return qty / 1000.0
    if unit == "kg":
        return qty * 1000.0
    if unit == "mL":
        if density is None or density <= 0:
            return None
        return qty * float(density)
    if unit == "µL":
        if density is None or density <= 0:
            return None
        return (qty / 1000.0) * float(density)
    return None


def grams_to_qty(grams: float | None, qty_unit: str, density: float | None = None) -> float | None:
    """Convert mass in grams to the requested unit (g/mg/kg, or mL/µL using density)."""
    if grams is None:
        return None
    g = float(grams)
    unit = (qty_unit or "g").replace("uL", "µL")
    if unit == "g":
        return g
    if unit == "mg":
        return g * 1000.0
    if unit == "kg":
        return g / 1000.0
    if unit == "mL":
        if density is None or density <= 0:
            return None
        return g / float(density)
    if unit == "µL":
        if density is None or density <= 0:
            return None
        return (g / float(density)) * 1000.0
    return None


def qty_to_ml(qty_value: float | None, qty_unit: str) -> float | None:
    if qty_value is None:
        return None
    try:
        qty = float(qty_value)
    except (TypeError, ValueError):
        return None
    if qty < 0:
        return None
    unit = (qty_unit or "mL").replace("uL", "µL")
    if unit == "mL":
        return qty
    if unit == "µL":
        return qty / 1000.0
    return None


def ml_to_qty(vol_ml: float | None, qty_unit: str) -> float | None:
    if vol_ml is None:
        return None
    unit = (qty_unit or "mL").replace("uL", "µL")
    if unit == "µL":
        return float(vol_ml) * 1000.0
    return float(vol_ml)


def compute_yield_pct(
    output_qty_g: float | None,
    output_mw: float | None,
    reagents: list[dict[str, Any]],
) -> float | None:
    """Compute isolated % yield based on the limiting reagent's mmol."""
    if output_qty_g is None or output_mw is None or output_mw <= 0:
        return None
    limiting = next(
        (r for r in reagents if r.get("is_limiting") and not is_solvent_role(r.get("role")) and r.get("calc_mode", "mw") != "catalyst_wt"),
        None,
    )
    if not limiting:
        return None
    lim_mmol = limiting.get("mmol")
    if lim_mmol is None or lim_mmol <= 0:
        grams = qty_to_grams(limiting.get("qty_value"), limiting.get("qty_unit", "g"), limiting.get("density"))
        if grams is not None and limiting.get("mw") and limiting["mw"] > 0:
            lim_mmol = (grams / float(limiting["mw"])) * 1000.0
    if not lim_mmol or lim_mmol <= 0:
        return None
    theoretical_g = (float(lim_mmol) * float(output_mw)) / 1000.0
    if theoretical_g <= 0:
        return None
    return round((float(output_qty_g) / theoretical_g) * 100.0, 2)


def normalize_reagents(reagents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Recalculate all stoichiometry modes server-side consistently.

    Modes (calc_mode):
    - 'mw':          Standard reagent (Qty/MW/Density <-> mmol <-> eq)
    - 'molarity':    Solution reagent in M (e.g. n-BuLi 1.6 M): mmol = M * mL; mL = mmol / M
    - 'wt_pct':      Dispersion/purity % w/w (e.g. NaH 60%): actual_g = pure_g / (wt% / 100)
    - 'catalyst_wt': Heterogeneous catalyst % w/w of LR mass (e.g. 10% Pd/C at 10 wt%)
    - Solvent role:  Volume factor V (mL per 1 g LR); MW/mmol/density unused
    """
    normalized: list[dict[str, Any]] = []
    lim_mmol: float | None = None
    lr_grams: float | None = None

    # Pass 1: sanitize items and identify the single Limiting Reagent
    seen_lim = False
    for idx, raw in enumerate(reagents):
        role = (raw.get("role") or "Reagent").strip()
        solvent = is_solvent_role(role)
        mode = raw.get("calc_mode") or "mw"
        if mode not in ("mw", "molarity", "wt_pct", "catalyst_wt"):
            mode = "mw"
        if solvent:
            mode = "mw"

        default_unit = "mL" if (solvent or mode == "molarity") else "g"
        unit = (raw.get("qty_unit") or default_unit).replace("uL", "µL")
        if (solvent or mode == "molarity") and unit not in ("mL", "µL"):
            unit = "mL"
        if mode == "catalyst_wt" and unit not in ("g", "mg", "kg"):
            unit = "g"

        qty_val = float(raw["qty_value"]) if raw.get("qty_value") is not None else None
        conc_val = float(raw["conc_value"]) if raw.get("conc_value") is not None else None
        density = None if (solvent or mode in ("molarity", "catalyst_wt")) else (
            float(raw["density"]) if raw.get("density") is not None else None
        )
        mw = None if (solvent or mode in ("molarity", "catalyst_wt")) else (
            float(raw["mw"]) if raw.get("mw") is not None else None
        )
        mmol = None if (solvent or mode == "catalyst_wt") else (
            float(raw["mmol"]) if raw.get("mmol") is not None else None
        )
        eq = float(raw["eq"]) if raw.get("eq") is not None else None

        is_lim = 0
        if not solvent and mode != "catalyst_wt" and raw.get("is_limiting") and not seen_lim:
            is_lim = 1
            seen_lim = True

        item = {
            "chemical_name": (raw.get("chemical_name") or "").strip(),
            "role": role,
            "is_limiting": is_lim,
            "qty_value": qty_val,
            "qty_unit": unit,
            "density": density,
            "mw": mw,
            "mmol": mmol,
            "eq": eq,
            "source_type": raw.get("source_type") or "commercial",
            "source_exp_id": int(raw["source_exp_id"]) if raw.get("source_exp_id") else None,
            "source_text": (raw.get("source_text") or "").strip(),
            "calc_mode": mode,
            "conc_value": conc_val if not solvent and mode != "mw" else None,
            "sort_order": idx,
        }

        if is_lim:
            item["eq"] = 1.0
            if mode == "molarity" and conc_val and conc_val > 0:
                vol_ml = qty_to_ml(qty_val, unit)
                if vol_ml is not None:
                    item["mmol"] = round(vol_ml * conc_val, 4)
            elif mode == "wt_pct" and conc_val and conc_val > 0:
                grams = qty_to_grams(qty_val, unit, density)
                if grams is not None and mw is not None and mw > 0:
                    pure_g = grams * (conc_val / 100.0)
                    item["mmol"] = round((pure_g / mw) * 1000.0, 4)
                    lr_grams = pure_g
            else:
                grams = qty_to_grams(qty_val, unit, density)
                if grams is not None and mw is not None and mw > 0:
                    item["mmol"] = round((grams / mw) * 1000.0, 4)
                elif mmol is not None:
                    item["mmol"] = round(mmol, 4)
                    if mw is not None and mw > 0 and qty_val is None:
                        q_calc = grams_to_qty((item["mmol"] * mw) / 1000.0, unit, density)
                        if q_calc is not None:
                            item["qty_value"] = round(q_calc, 4)
                            grams = qty_to_grams(item["qty_value"], unit, density)
                lr_grams = grams if grams and grams > 0 else (
                    (item["mmol"] * mw) / 1000.0 if item["mmol"] and mw else None
                )
            lim_mmol = item["mmol"] if item["mmol"] and item["mmol"] > 0 else None

        normalized.append(item)

    # Pass 2: compute dependent reagents and solvent volume factors
    for item in normalized:
        if item["is_limiting"]:
            continue

        if is_solvent_role(item["role"]):
            item["mw"] = None
            item["mmol"] = None
            item["density"] = None
            item["conc_value"] = None
            if lr_grams and lr_grams > 0:
                if item["eq"] is not None:
                    item["qty_value"] = round(ml_to_qty(item["eq"] * lr_grams, item["qty_unit"]), 3)
                elif item["qty_value"] is not None:
                    vol_ml = qty_to_ml(item["qty_value"], item["qty_unit"])
                    if vol_ml is not None:
                        item["eq"] = round(vol_ml / lr_grams, 2)
            continue

        mode = item["calc_mode"]
        conc = item["conc_value"]

        if mode == "catalyst_wt":
            item["mw"] = None
            item["mmol"] = None
            item["density"] = None
            item["eq"] = None
            if lr_grams and lr_grams > 0:
                if conc is not None and conc >= 0:
                    cat_g = lr_grams * (conc / 100.0)
                    q_calc = grams_to_qty(cat_g, item["qty_unit"])
                    if q_calc is not None:
                        item["qty_value"] = round(q_calc, 4)
                elif item["qty_value"] is not None:
                    cat_g = qty_to_grams(item["qty_value"], item["qty_unit"])
                    if cat_g is not None:
                        item["conc_value"] = round((cat_g / lr_grams) * 100.0, 2)
            continue

        if mode == "molarity":
            item["mw"] = None
            item["density"] = None
            if item["eq"] is not None and lim_mmol:
                item["mmol"] = round(item["eq"] * lim_mmol, 4)
                if conc and conc > 0:
                    vol_ml = item["mmol"] / conc
                    item["qty_value"] = round(ml_to_qty(vol_ml, item["qty_unit"]), 3)
            elif item["qty_value"] is not None and conc and conc > 0:
                vol_ml = qty_to_ml(item["qty_value"], item["qty_unit"])
                if vol_ml is not None:
                    item["mmol"] = round(vol_ml * conc, 4)
                    if lim_mmol:
                        item["eq"] = round(item["mmol"] / lim_mmol, 3)
            elif item["mmol"] is not None:
                item["mmol"] = round(item["mmol"], 4)
                if lim_mmol:
                    item["eq"] = round(item["mmol"] / lim_mmol, 3)
                if conc and conc > 0:
                    vol_ml = item["mmol"] / conc
                    item["qty_value"] = round(ml_to_qty(vol_ml, item["qty_unit"]), 3)
            continue

        if mode == "wt_pct":
            frac = (conc / 100.0) if (conc and conc > 0) else 1.0
            if item["eq"] is not None and lim_mmol:
                item["mmol"] = round(item["eq"] * lim_mmol, 4)
                if item["mw"] is not None and item["mw"] > 0:
                    pure_g = (item["mmol"] * item["mw"]) / 1000.0
                    actual_g = pure_g / frac
                    q_calc = grams_to_qty(actual_g, item["qty_unit"], item["density"])
                    if q_calc is not None:
                        item["qty_value"] = round(q_calc, 4)
            elif item["qty_value"] is not None:
                actual_g = qty_to_grams(item["qty_value"], item["qty_unit"], item["density"])
                if actual_g is not None and item["mw"] is not None and item["mw"] > 0:
                    pure_g = actual_g * frac
                    item["mmol"] = round((pure_g / item["mw"]) * 1000.0, 4)
                    if lim_mmol:
                        item["eq"] = round(item["mmol"] / lim_mmol, 3)
            elif item["mmol"] is not None:
                item["mmol"] = round(item["mmol"], 4)
                if lim_mmol:
                    item["eq"] = round(item["mmol"] / lim_mmol, 3)
                if item["mw"] is not None and item["mw"] > 0:
                    pure_g = (item["mmol"] * item["mw"]) / 1000.0
                    actual_g = pure_g / frac
                    q_calc = grams_to_qty(actual_g, item["qty_unit"], item["density"])
                    if q_calc is not None:
                        item["qty_value"] = round(q_calc, 4)
            continue

        # Standard 'mw' mode
        if item["eq"] is not None and lim_mmol:
            item["mmol"] = round(item["eq"] * lim_mmol, 4)
            if item["mw"] is not None and item["mw"] > 0:
                q_calc = grams_to_qty((item["mmol"] * item["mw"]) / 1000.0, item["qty_unit"], item["density"])
                if q_calc is not None:
                    item["qty_value"] = round(q_calc, 4)
        elif item["qty_value"] is not None:
            grams = qty_to_grams(item["qty_value"], item["qty_unit"], item["density"])
            if grams is not None and item["mw"] is not None and item["mw"] > 0:
                item["mmol"] = round((grams / item["mw"]) * 1000.0, 4)
                if lim_mmol:
                    item["eq"] = round(item["mmol"] / lim_mmol, 3)
        elif item["mmol"] is not None:
            item["mmol"] = round(item["mmol"], 4)
            if lim_mmol:
                item["eq"] = round(item["mmol"] / lim_mmol, 3)
            if item["mw"] is not None and item["mw"] > 0:
                q_calc = grams_to_qty((item["mmol"] * item["mw"]) / 1000.0, item["qty_unit"], item["density"])
                if q_calc is not None:
                    item["qty_value"] = round(q_calc, 4)

    return normalized


def sync_material_usage_log(
    conn: sqlite3.Connection,
    target_exp_id: int,
    reagents: list[dict[str, Any]],
) -> None:
    """Keep material_usage_log in sync with this experiment's internal_exp reagents.

    Aggregates multiple rows referencing the same source experiment cleanly.
    """
    usage_by_source: dict[int, float] = {}
    for r in reagents:
        if r.get("source_type") == "internal_exp" and r.get("source_exp_id"):
            src_id = int(r["source_exp_id"])
            if src_id == target_exp_id:
                continue  # Prevent self-referencing loop
            grams = qty_to_grams(r.get("qty_value"), r.get("qty_unit", "g"), r.get("density"))
            used_g = float(grams) if grams is not None else 0.0
            usage_by_source[src_id] = round(usage_by_source.get(src_id, 0.0) + used_g, 6)

    conn.execute("DELETE FROM material_usage_log WHERE target_exp_id = ?", (target_exp_id,))

    now = utc_now_iso()
    for src_id, used_g in usage_by_source.items():
        exists = conn.execute("SELECT id FROM experiments WHERE id = ?", (src_id,)).fetchone()
        if not exists:
            continue
        conn.execute(
            """
            INSERT INTO material_usage_log (source_exp_id, target_exp_id, used_qty_g, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            (src_id, target_exp_id, round(used_g, 6), now),
        )


def get_inventory_summary(conn: sqlite3.Connection, exp_id: int) -> dict[str, Any]:
    """Compute live Isolated / Used / Remaining stock for a source experiment."""
    exp = conn.execute(
        "SELECT id, exp_code, output_name, output_qty_g FROM experiments WHERE id = ?",
        (exp_id,),
    ).fetchone()
    isolated_g = float(exp["output_qty_g"]) if exp and exp["output_qty_g"] is not None else 0.0

    rows = conn.execute(
        """
        SELECT l.target_exp_id, l.used_qty_g, l.updated_at, e.exp_code AS target_exp_code,
               p.id AS target_project_id, p.code_prefix AS target_project_code
        FROM material_usage_log l
        JOIN experiments e ON e.id = l.target_exp_id
        JOIN projects p ON p.id = e.project_id
        WHERE l.source_exp_id = ?
        ORDER BY l.updated_at ASC, e.exp_code ASC
        """,
        (exp_id,),
    ).fetchall()

    usages = [
        {
            "target_exp_id": r["target_exp_id"],
            "target_exp_code": r["target_exp_code"],
            "target_project_id": r["target_project_id"],
            "target_project_code": r["target_project_code"],
            "used_qty_g": round(float(r["used_qty_g"]), 4),
            "updated_at": r["updated_at"],
        }
        for r in rows
    ]
    total_used_g = round(sum(u["used_qty_g"] for u in usages), 4)
    remaining_g = round(isolated_g - total_used_g, 4)

    return {
        "isolated_qty_g": round(isolated_g, 4),
        "used_qty_g": total_used_g,
        "remaining_qty_g": remaining_g,
        "usages": usages,
    }
