# NATURALYN LABS ELN

A lightweight, installable Windows 10/11 desktop **Electronic Lab Notebook (ELN)** designed to run smoothly on older laptops (~40–50 MB idle RAM) while supporting **2–3 chemists simultaneously** over the same office Wi-Fi.

## Highlights
- **Zero-bloat Architecture:** `FastAPI` + `Uvicorn` + `SQLite` (WAL mode) serving vanilla HTML/CSS/JavaScript with an Apple-inspired bold typography & Liquid Glass botanical theme — no Electron, no heavy frontend bundler.
- **Lazy PDF Export:** `ReportLab`, `pypdf`, and `Pillow` load only when clicking **Export Client PDF**, then release memory (`gc.collect()`).
- **Multi-User Office Wi-Fi:** Binds to `0.0.0.0:8765`. Client laptops open the host's Wi-Fi URL (e.g., `http://192.168.1.42:8765`) in Chrome or Edge — nothing to install.
- **Local PIN Auth & Strict Ownership Locking:** Name/Initials + 4–6 digit `scrypt`-hashed PIN. Only the author can edit or delete an experiment (UI disabled + backend `HTTP 403 Forbidden`). Admins manage users/projects, add QC sign-off badges, and reassign ownership with audit logging.
- **LNB-Wide Atomic Experiment IDs:** `<PROJECT>-<TYPE>-<TARGET>-<STEP>-<PAGE>` (e.g., `CHI-T-0001-A1-001`, next page `002`, etc.) generated inside SQLite `BEGIN IMMEDIATE` transactions so simultaneous Wi-Fi chemists never collide.
- **1-Second Silent Autosave:** Automatically persists edits in the background without stealing focus or flooding the audit log (`?autosave=1` throttles audit entries).
- **Smart First-Letter Auto-Capitalization:** Capitalizes entries while preserving chemistry prefixes (`n-BuLi`, `t-BuOH`, `p-TsOH`, `o-xylene`) and analytical fields (`NMR`, `LCMS`, `IR`, `MP/BP`).
- **ChemDraw Workflow:** Native Windows clipboard reader captures **`Ctrl+C` EMF/WMF/DIB/PNG + editable `.cdxml`/`.cdx`** directly via **Paste from ChemDraw** or `Ctrl+V`. Includes **Edit in ChemDraw** (`os.startfile` on host PC) and auto-refresh polling.
- **Complete Synthetic Stoichiometry Table:**
  - **Starting Material (LR):** `Qty` & `MW` → `mmol` (`eq = 1.0`).
  - **`Std (MW)`:** `eq` → `mmol` → `MW` *(+ optional `Density` for `mL`/`µL`)* → `Qty`.
  - **`Soln (M)`:** e.g. `n-BuLi (1.6 M)` → `eq` ↔ `mmol` ↔ `mL`.
  - **`Purity % w/w`:** e.g. `NaH (60%)` → `actual g = pure g / (% / 100)`.
  - **`Cat % w/w`:** e.g. `10% Pd/C` at `10% w/w` of LR mass (no MW/mmol/eq).
  - **`Solvent (V)`:** `20 V` = `20 mL` per `1 g` of LR (no MW/mmol/density).
  - **Linear Synthesis Material Ledger:** Link previous experiments' isolated outputs across projects; live `Isolated | Used | Remaining` stock updates automatically.
- **ERA Risk Level (`LOW` | `HIGH`):** Automatically flags hazardous chemicals (`n-BuLi`, `LiAlH4`, `NaH`, `Pd/C`, `Raney Ni`, Grignards, azides, `m-CPBA`, `H2O2`, `Br2`, `SOCl2`, `POCl3`, `HF`, etc.) with manual override and safety notes shown on cards, editor, and PDFs.
- **Compact `2.5 : 1` Interactive TLC Plate Drawer:** `SM · Co · RM` (or `SM1 · SM2 · Co · RM` when 2 starting materials are present), automatic `Co`-spot mirroring at identical $R_f$, live $R_f$ table, visualization chips, and side-by-side real photo upload.
- **Client-Ready Compiled PDF Export:** Branded header, `KeepTogether` section pagination (no broken tables across pages), compact TLC plate + Conditions/Notes + slim `Lane | Rf | Note` table, Inventory Ledger, QC sign-off footer, and automatic **Appendix A/B/...** divider pages merging checked PDF/image attachments.
- **Backups:** One-click Full WAL-safe DB + attachments + exports zip, plus per-project LNB backup zip.

---

## Install (Windows 10/11 — End Users)
Download the latest **`NaturalynLabsELN_Setup_v1.1.0.exe`** from the **Releases** page, double-click it, and follow **Next → Install → Finish**.
- Installs to `C:\LabELN` with writable `data\` and `exports\` folders (preserved across upgrades).
- Adds a Desktop shortcut and configures Windows Firewall (`TCP 8765`, Private office Wi-Fi).
- Opens automatically into **First-Time Lab Setup** so you can create your Admin account.

---

## Quick Start (Source / Development)
```powershell
py -3.11 -m pip install -r requirements.txt
py -3.11 launcher.py
```
Or double-click `run_dev.bat`.

### Run Automated Tests
```powershell
py -3.11 -m unittest discover -s tests -v
```

### Build Windows Executable & Installer
```powershell
py -3.11 build_exe.py
```
Produces `dist/LabELN/LabELN.exe`, and (if [Inno Setup 6](https://jrsoftware.org/isinfo.php) is installed) compiles `dist_installer/NaturalynLabsELN_Setup_v1.1.0.exe`.

---

## License
Code is released under the [MIT License](LICENSE). Note: the **NaturaLyn Labs** brand name and logo assets in `static/img/` and `assets/` belong to NATURALYN LABS; please replace them with your own branding if you fork and redistribute this software for another organization.
