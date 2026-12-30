"""Experiment CRUD, strict ownership locking, ChemDraw workflow, TLC, attachments, QC, PDF."""

from __future__ import annotations

import base64
import json
import mimetypes
import sqlite3
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse

from app import config
from app.db import create_experiment_atomic, db_session, log_audit, utc_now_iso
from app.schemas import (
    AttachmentUpdateRequest,
    ExperimentCreateRequest,
    ExperimentUpdateRequest,
    QCReviewRequest,
    ReassignOwnershipRequest,
)
from app.security import assert_experiment_owner, get_current_user, require_admin
from app.services.network import is_local_request, open_in_default_app
from app.services.stoichiometry import (
    compute_yield_pct,
    get_inventory_summary,
    normalize_reagents,
    sync_material_usage_log,
)

router = APIRouter(prefix="/api", tags=["experiments"])


def _fetch_exp_row(conn: sqlite3.Connection, exp_id: int) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT e.*,
               p.name AS project_name,
               p.code_prefix AS project_code,
               p.client_name AS project_client,
               p.status AS project_status,
               u.full_name AS author_name,
               u.initials AS author_initials,
               r.full_name AS qc_reviewer_name,
               r.initials AS qc_reviewer_initials
        FROM experiments e
        JOIN projects p ON p.id = e.project_id
        JOIN users u ON u.id = e.author_id
        LEFT JOIN users r ON r.id = e.qc_reviewer_id
        WHERE e.id = ?
        """,
        (exp_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Experiment not found.")
    return dict(row)


def _fetch_experiment_bundle(conn: sqlite3.Connection, exp_id: int) -> dict[str, Any]:
    exp = _fetch_exp_row(conn, exp_id)
    reagents = [
        dict(r)
        for r in conn.execute(
            """
            SELECT rg.*, se.exp_code AS source_exp_code
            FROM reagents rg
            LEFT JOIN experiments se ON se.id = rg.source_exp_id
            WHERE rg.exp_id = ?
            ORDER BY rg.sort_order ASC, rg.id ASC
            """,
            (exp_id,),
        ).fetchall()
    ]
    for rg in reagents:
        rg["is_limiting"] = bool(rg["is_limiting"])

    tlc_row = conn.execute("SELECT * FROM tlc_plates WHERE exp_id = ?", (exp_id,)).fetchone()
    tlc = dict(tlc_row) if tlc_row else {
        "solvent_system": "", "visualization": "", "spots_json": "[]",
        "photo_path": None, "canvas_img_path": None, "notes": "",
    }
    try:
        tlc["spots"] = json.loads(tlc.get("spots_json") or "[]")
    except json.JSONDecodeError:
        tlc["spots"] = []

    attachments = [
        dict(a)
        for a in conn.execute(
            "SELECT * FROM attachments WHERE exp_id = ? ORDER BY id ASC",
            (exp_id,),
        ).fetchall()
    ]
    for a in attachments:
        a["include_in_pdf"] = bool(a["include_in_pdf"])
        a["filename"] = Path(a["file_path"]).name

    audit = [
        dict(a)
        for a in conn.execute(
            """
            SELECT al.*, u.full_name AS actor_name, u.initials AS actor_initials
            FROM audit_log al
            LEFT JOIN users u ON u.id = al.performed_by
            WHERE al.exp_id = ?
            ORDER BY al.id DESC
            LIMIT 100
            """,
            (exp_id,),
        ).fetchall()
    ]

    inventory = get_inventory_summary(conn, exp_id)

    scheme_img = config.resolve_data_relpath(exp.get("scheme_img_path"))
    scheme_cdxml = config.resolve_data_relpath(exp.get("scheme_cdxml_path"))
    exp["scheme_img_mtime"] = scheme_img.stat().st_mtime if scheme_img and scheme_img.exists() else None
    exp["scheme_cdxml_mtime"] = scheme_cdxml.stat().st_mtime if scheme_cdxml and scheme_cdxml.exists() else None
    exp["scheme_cdxml_name"] = scheme_cdxml.name if scheme_cdxml else None

    return {
        "experiment": exp,
        "reagents": reagents,
        "tlc": tlc,
        "attachments": attachments,
        "inventory": inventory,
        "audit_log": audit,
    }


def _save_upload_file(upload: UploadFile, dest_dir: Path, prefix: str = "") -> Path:
    orig_name = config.safe_filename(upload.filename or "file.bin")
    stamp = int(time.time() * 1000)
    filename = f"{prefix}{stamp}_{orig_name}" if prefix else f"{stamp}_{orig_name}"
    dest = dest_dir / filename
    total = 0
    with dest.open("wb") as out:
        while True:
            chunk = upload.file.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > config.MAX_UPLOAD_BYTES:
                out.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="Uploaded file exceeds 100 MB limit.")
            out.write(chunk)
    return dest


def _save_data_url_png(data_url: str, dest_path: Path) -> Path | None:
    if not data_url or "," not in data_url:
        return None
    header, b64_data = data_url.split(",", 1)
    if "image/png" not in header and "image/jpeg" not in header and "image/svg+xml" not in header:
        return None
    try:
        raw = base64.b64decode(b64_data)
    except Exception:
        return None
    if len(raw) > 15 * 1024 * 1024:
        return None
    dest_path.write_bytes(raw)
    return dest_path


@router.get("/projects/{project_id}/experiments")
def list_project_experiments(
    project_id: int,
    q: str = Query(default=""),
    exp_type: str = Query(default=""),
    user: dict = Depends(get_current_user),
) -> dict:
    sql = """
        SELECT e.id, e.project_id, e.exp_type, e.target_no, e.step_code, e.page_no,
               e.exp_code, e.title, e.author_id, e.status, e.output_name, e.output_qty_g,
               e.output_yield_pct, e.qc_status, e.qc_reviewed_at, e.era_level, e.created_at, e.updated_at,
               u.full_name AS author_name, u.initials AS author_initials,
               r.full_name AS qc_reviewer_name,
               COALESCE((SELECT SUM(l.used_qty_g) FROM material_usage_log l WHERE l.source_exp_id = e.id), 0) AS used_qty_g
        FROM experiments e
        JOIN users u ON u.id = e.author_id
        LEFT JOIN users r ON r.id = e.qc_reviewer_id
        WHERE e.project_id = ?
    """
    params: list[Any] = [project_id]
    if exp_type in ("T", "INT"):
        sql += " AND e.exp_type = ?"
        params.append(exp_type)
    if q.strip():
        like = f"%{q.strip()}%"
        sql += " AND (e.exp_code LIKE ? OR e.title LIKE ? OR e.output_name LIKE ? OR u.full_name LIKE ?)"
        params.extend([like, like, like, like])
    sql += " ORDER BY e.updated_at DESC, e.exp_code DESC"

    with db_session() as conn:
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    for r in rows:
        iso = float(r["output_qty_g"]) if r["output_qty_g"] is not None else 0.0
        used = float(r["used_qty_g"] or 0.0)
        r["remaining_qty_g"] = round(iso - used, 4)
    return {"experiments": rows}


@router.get("/experiments/sources")
def list_starting_material_sources(
    project_id: int = Query(...),
    include_other_projects: bool = Query(default=False),
    exclude_exp_id: int | None = Query(default=None),
    q: str = Query(default=""),
    user: dict = Depends(get_current_user),
) -> dict:
    """List previous experiments usable as starting materials (Linear Synthesis)."""
    sql = """
        SELECT e.id, e.project_id, p.code_prefix AS project_code, p.name AS project_name,
               e.exp_code, e.title, e.output_name, e.output_mw, e.output_qty_g,
               u.full_name AS author_name,
               COALESCE((SELECT SUM(l.used_qty_g) FROM material_usage_log l WHERE l.source_exp_id = e.id), 0) AS used_qty_g
        FROM experiments e
        JOIN projects p ON p.id = e.project_id
        JOIN users u ON u.id = e.author_id
        WHERE 1=1
    """
    params: list[Any] = []
    if not include_other_projects:
        sql += " AND e.project_id = ?"
        params.append(project_id)
    if exclude_exp_id is not None:
        sql += " AND e.id != ?"
        params.append(exclude_exp_id)
    if q.strip():
        like = f"%{q.strip()}%"
        sql += " AND (e.exp_code LIKE ? OR e.output_name LIKE ? OR e.title LIKE ?)"
        params.extend([like, like, like])
    sql += " ORDER BY e.created_at DESC, e.exp_code DESC LIMIT 200"

    with db_session() as conn:
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    for r in rows:
        iso = float(r["output_qty_g"]) if r["output_qty_g"] is not None else 0.0
        used = float(r["used_qty_g"] or 0.0)
        r["used_qty_g"] = round(used, 4)
        r["remaining_qty_g"] = round(iso - used, 4)
    return {"sources": rows}


@router.post("/experiments", status_code=status.HTTP_201_CREATED)
def create_experiment(payload: ExperimentCreateRequest, user: dict = Depends(get_current_user)) -> dict:
    """Create a new experiment with concurrency-safe atomic EXP_CODE generation."""
    try:
        created = create_experiment_atomic(
            project_id=payload.project_id,
            exp_type=payload.exp_type,
            target_no=payload.target_no,
            step_code=payload.step_code,
            title=payload.title,
            author_id=user["id"],
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    with db_session() as conn:
        bundle = _fetch_experiment_bundle(conn, created["id"])
    return bundle


@router.get("/experiments/{exp_id}")
def get_experiment(exp_id: int, user: dict = Depends(get_current_user)) -> dict:
    with db_session() as conn:
        bundle = _fetch_experiment_bundle(conn, exp_id)
    bundle["is_owner"] = int(bundle["experiment"]["author_id"]) == int(user["id"])
    return bundle


@router.put("/experiments/{exp_id}")
def update_experiment(
    exp_id: int,
    payload: ExperimentUpdateRequest,
    autosave: bool = Query(default=False),
    user: dict = Depends(get_current_user),
) -> dict:
    """Save experiment fields, stoichiometry table, material usage ledger, and TLC plate.

    When autosave=true (called by the 1-second background autosave loop),
    experimental data and the material ledger update normally while audit_log
    entries are throttled so history remains clean and readable.
    """
    with db_session() as conn:
        exp = _fetch_exp_row(conn, exp_id)
        assert_experiment_owner(exp, user)

        fields = payload.model_dump(exclude_unset=True)
        reagents_in = fields.pop("reagents", None)
        tlc_in = fields.pop("tlc", None)

        # Normalize & persist reagents + live material_usage_log ledger
        active_reagents: list[dict[str, Any]]
        if reagents_in is not None:
            active_reagents = normalize_reagents(reagents_in)
            conn.execute("DELETE FROM reagents WHERE exp_id = ?", (exp_id,))
            for r in active_reagents:
                conn.execute(
                    """
                    INSERT INTO reagents (
                        exp_id, chemical_name, role, is_limiting, qty_value, qty_unit,
                        density, mw, mmol, eq, source_type, source_exp_id, source_text,
                        calc_mode, conc_value, sort_order
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        exp_id, r["chemical_name"], r["role"], r["is_limiting"],
                        r["qty_value"], r["qty_unit"], r["density"], r["mw"],
                        r["mmol"], r["eq"], r["source_type"], r["source_exp_id"],
                        r["source_text"], r["calc_mode"], r["conc_value"], r["sort_order"],
                    ),
                )
            sync_material_usage_log(conn, exp_id, active_reagents)
        else:
            active_reagents = [
                dict(r)
                for r in conn.execute("SELECT * FROM reagents WHERE exp_id = ?", (exp_id,)).fetchall()
            ]

        # Recompute % Yield automatically when inputs exist
        out_qty_g = fields.get("output_qty_g", exp["output_qty_g"])
        out_mw = fields.get("output_mw", exp["output_mw"])
        auto_yield = compute_yield_pct(out_qty_g, out_mw, active_reagents)
        if auto_yield is not None:
            fields["output_yield_pct"] = auto_yield
        elif "output_qty_g" in fields or "output_mw" in fields or reagents_in is not None:
            if out_qty_g is None or out_mw is None:
                fields["output_yield_pct"] = None

        updatable_cols = {
            "title", "status", "procedure", "observation", "workup", "purification",
            "output_name", "output_mw", "output_qty_g", "output_qty_unit", "output_yield_pct",
            "nmr_1h", "nmr_13c", "lcms", "mp_bp", "ir_notes", "conclusion",
            "era_level", "era_notes",
        }
        set_clauses = []
        params: list[Any] = []
        for col, val in fields.items():
            if col in updatable_cols:
                set_clauses.append(f"{col} = ?")
                params.append(val)

        now = utc_now_iso()
        set_clauses.append("updated_at = ?")
        params.append(now)
        params.append(exp_id)
        conn.execute(f"UPDATE experiments SET {', '.join(set_clauses)} WHERE id = ?", params)

        # Save TLC plate data + optional rendered canvas PNG snapshot
        if tlc_in is not None:
            exp_dir = config.get_experiment_attachment_dir(exp["project_code"], exp["exp_code"])
            existing_tlc = conn.execute("SELECT * FROM tlc_plates WHERE exp_id = ?", (exp_id,)).fetchone()
            canvas_rel = existing_tlc["canvas_img_path"] if existing_tlc else None
            if tlc_in.get("canvas_data_url"):
                saved = _save_data_url_png(tlc_in["canvas_data_url"], exp_dir / "tlc_canvas.png")
                if saved:
                    canvas_rel = config.to_data_relpath(saved)

            spots_json = json.dumps(tlc_in.get("spots", []))
            if existing_tlc:
                conn.execute(
                    """
                    UPDATE tlc_plates
                    SET solvent_system = ?, visualization = ?, spots_json = ?, notes = ?, canvas_img_path = ?
                    WHERE exp_id = ?
                    """,
                    (
                        tlc_in.get("solvent_system", ""),
                        tlc_in.get("visualization", ""),
                        spots_json,
                        tlc_in.get("notes", ""),
                        canvas_rel,
                        exp_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO tlc_plates (exp_id, solvent_system, visualization, spots_json, notes, canvas_img_path)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        exp_id,
                        tlc_in.get("solvent_system", ""),
                        tlc_in.get("visualization", ""),
                        spots_json,
                        tlc_in.get("notes", ""),
                        canvas_rel,
                    ),
                )

        if autosave:
            recent = conn.execute(
                """
                SELECT timestamp FROM audit_log
                WHERE exp_id = ? AND action IN ('AUTOSAVED', 'UPDATED')
                ORDER BY id DESC LIMIT 1
                """,
                (exp_id,),
            ).fetchone()
            should_log = True
            if recent and recent["timestamp"]:
                from datetime import datetime, timezone

                try:
                    last_dt = datetime.fromisoformat(recent["timestamp"].replace("Z", "+00:00"))
                    if (datetime.now(timezone.utc) - last_dt).total_seconds() < 300:
                        should_log = False
                except ValueError:
                    pass
            if should_log:
                log_audit(conn, exp_id, "AUTOSAVED", user["id"], f"Autosaved changes to {exp['exp_code']}")
        else:
            log_audit(conn, exp_id, "UPDATED", user["id"], f"Saved changes to {exp['exp_code']}")
        bundle = _fetch_experiment_bundle(conn, exp_id)
    bundle["is_owner"] = True
    return bundle


@router.delete("/experiments/{exp_id}")
def delete_experiment(exp_id: int, user: dict = Depends(get_current_user)) -> dict:
    """Delete an experiment (owner only). Cascades its own ledger usage cleanly."""
    with db_session() as conn:
        exp = _fetch_exp_row(conn, exp_id)
        assert_experiment_owner(exp, user)

        # Protect traceability if downstream experiments consume this isolated output
        downstream = conn.execute(
            """
            SELECT e.exp_code
            FROM material_usage_log l
            JOIN experiments e ON e.id = l.target_exp_id
            WHERE l.source_exp_id = ?
            """,
            (exp_id,),
        ).fetchall()
        if downstream:
            codes = ", ".join(r["exp_code"] for r in downstream)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot delete: isolated output is referenced by downstream experiment(s): {codes}.",
            )

        conn.execute("DELETE FROM material_usage_log WHERE target_exp_id = ?", (exp_id,))
        conn.execute("DELETE FROM experiments WHERE id = ?", (exp_id,))
    return {"ok": True, "deleted_exp_code": exp["exp_code"]}


@router.post("/experiments/{exp_id}/scheme-image")
def upload_scheme_image(
    exp_id: int,
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
) -> dict:
    """Upload or paste (Ctrl+V) a high-res PNG/JPEG/SVG reaction scheme image."""
    with db_session() as conn:
        exp = _fetch_exp_row(conn, exp_id)
        assert_experiment_owner(exp, user)
        exp_dir = config.get_experiment_attachment_dir(exp["project_code"], exp["exp_code"])
        suffix = Path(file.filename or "scheme.png").suffix.lower()
        if suffix not in (".png", ".jpg", ".jpeg", ".svg", ".webp", ".bmp"):
            raise HTTPException(status_code=400, detail="Unsupported image format. Use PNG, JPG, SVG, or WEBP.")
        saved = _save_upload_file(file, exp_dir, prefix="scheme_")
        # Remove previous scheme image if different file
        old = config.resolve_data_relpath(exp.get("scheme_img_path"))
        if old and old.exists() and old != saved:
            old.unlink(missing_ok=True)
        rel = config.to_data_relpath(saved)
        conn.execute(
            "UPDATE experiments SET scheme_img_path = ?, updated_at = ? WHERE id = ?",
            (rel, utc_now_iso(), exp_id),
        )
        log_audit(conn, exp_id, "SCHEME_IMAGE", user["id"], f"Uploaded scheme image: {saved.name}")
    return {"scheme_img_path": rel, "scheme_img_mtime": saved.stat().st_mtime}


@router.post("/experiments/{exp_id}/scheme-cdxml")
def upload_scheme_cdxml(
    exp_id: int,
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
) -> dict:
    """Upload editable ChemDraw .cdxml or .cdx source file."""
    with db_session() as conn:
        exp = _fetch_exp_row(conn, exp_id)
        assert_experiment_owner(exp, user)
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in (".cdxml", ".cdx"):
            raise HTTPException(status_code=400, detail="Only .cdxml or .cdx ChemDraw files are accepted.")
        exp_dir = config.get_experiment_attachment_dir(exp["project_code"], exp["exp_code"])
        saved = _save_upload_file(file, exp_dir, prefix="chemdraw_")
        old = config.resolve_data_relpath(exp.get("scheme_cdxml_path"))
        if old and old.exists() and old != saved:
            old.unlink(missing_ok=True)
        rel = config.to_data_relpath(saved)
        conn.execute(
            "UPDATE experiments SET scheme_cdxml_path = ?, updated_at = ? WHERE id = ?",
            (rel, utc_now_iso(), exp_id),
        )
        log_audit(conn, exp_id, "SCHEME_CDXML", user["id"], f"Attached ChemDraw file: {saved.name}")
    return {
        "scheme_cdxml_path": rel,
        "scheme_cdxml_name": saved.name,
        "scheme_cdxml_mtime": saved.stat().st_mtime,
    }


@router.post("/experiments/{exp_id}/paste-clipboard")
def paste_chemdraw_from_clipboard(
    exp_id: int,
    request: Request,
    user: dict = Depends(get_current_user),
) -> dict:
    """Read ChemDraw EMF/WMF/DIB/PNG + editable CDXML/CDX directly from the host Windows clipboard."""
    if not is_local_request(request):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Direct ChemDraw clipboard paste works on the host PC. On a Wi-Fi client laptop, use Win+Shift+S (or export PNG from ChemDraw) and press Ctrl+V.",
        )

    import gc
    from app.services.win_clipboard import read_chemdraw_clipboard

    with db_session() as conn:
        exp = _fetch_exp_row(conn, exp_id)
        assert_experiment_owner(exp, user)
        clip = read_chemdraw_clipboard()
        if clip.error and not clip.image_bytes and not clip.cd_bytes:
            raise HTTPException(status_code=400, detail=clip.error)

        exp_dir = config.get_experiment_attachment_dir(exp["project_code"], exp["exp_code"])
        stamp = int(time.time() * 1000)
        updates: dict[str, Any] = {}
        resp: dict[str, Any] = {"ok": True, "source_format": clip.source_format}

        if clip.image_bytes:
            img_ext = clip.image_ext if clip.image_ext in (".png", ".jpg", ".jpeg", ".svg", ".webp", ".bmp") else ".png"
            dest_img = exp_dir / f"scheme_{stamp}{img_ext}"
            dest_img.write_bytes(clip.image_bytes)
            old_img = config.resolve_data_relpath(exp.get("scheme_img_path"))
            if old_img and old_img.exists() and old_img != dest_img:
                old_img.unlink(missing_ok=True)
            rel_img = config.to_data_relpath(dest_img)
            updates["scheme_img_path"] = rel_img
            resp["scheme_img_path"] = rel_img
            resp["scheme_img_mtime"] = dest_img.stat().st_mtime

        if clip.cd_bytes and clip.cd_ext in (".cdxml", ".cdx"):
            dest_cd = exp_dir / f"chemdraw_{stamp}{clip.cd_ext}"
            dest_cd.write_bytes(clip.cd_bytes)
            old_cd = config.resolve_data_relpath(exp.get("scheme_cdxml_path"))
            if old_cd and old_cd.exists() and old_cd != dest_cd:
                old_cd.unlink(missing_ok=True)
            rel_cd = config.to_data_relpath(dest_cd)
            updates["scheme_cdxml_path"] = rel_cd
            resp["scheme_cdxml_path"] = rel_cd
            resp["scheme_cdxml_name"] = dest_cd.name
            resp["scheme_cdxml_mtime"] = dest_cd.stat().st_mtime

        if updates:
            now = utc_now_iso()
            set_sql = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE experiments SET {set_sql}, updated_at = ? WHERE id = ?",
                [*updates.values(), now, exp_id],
            )
            detail_parts = []
            if "scheme_img_path" in updates:
                detail_parts.append(f"image ({clip.source_format or 'clipboard'})")
            if "scheme_cdxml_path" in updates:
                detail_parts.append(f"editable {clip.cd_ext}")
            log_audit(conn, exp_id, "SCHEME_PASTED", user["id"], "Pasted from clipboard: " + ", ".join(detail_parts))

    del clip
    gc.collect()
    return resp


@router.post("/experiments/{exp_id}/open-chemdraw")
def open_chemdraw(exp_id: int, request: Request, user: dict = Depends(get_current_user)) -> dict:
    """Open the attached .cdxml/.cdx file in ChemDraw on the host PC via os.startfile."""
    if not is_local_request(request):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Edit in ChemDraw opens on the host PC only. Download the .cdxml/.cdx file to edit locally on this laptop.",
        )
    with db_session() as conn:
        exp = _fetch_exp_row(conn, exp_id)
    cd_path = config.resolve_data_relpath(exp.get("scheme_cdxml_path"))
    if not cd_path or not cd_path.exists():
        raise HTTPException(status_code=404, detail="No ChemDraw (.cdxml/.cdx) file is attached yet.")
    try:
        open_in_default_app(cd_path)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not launch ChemDraw: {exc}")
    return {"ok": True, "opened": cd_path.name, "mtime": cd_path.stat().st_mtime}


@router.get("/experiments/{exp_id}/scheme-status")
def scheme_status(exp_id: int, user: dict = Depends(get_current_user)) -> dict:
    """Lightweight poll endpoint to detect saved edits in ChemDraw or updated preview image."""
    with db_session() as conn:
        exp = _fetch_exp_row(conn, exp_id)
    img_path = config.resolve_data_relpath(exp.get("scheme_img_path"))
    cd_path = config.resolve_data_relpath(exp.get("scheme_cdxml_path"))
    return {
        "scheme_img_path": exp.get("scheme_img_path"),
        "scheme_img_mtime": img_path.stat().st_mtime if img_path and img_path.exists() else None,
        "scheme_cdxml_path": exp.get("scheme_cdxml_path"),
        "scheme_cdxml_name": cd_path.name if cd_path else None,
        "scheme_cdxml_mtime": cd_path.stat().st_mtime if cd_path and cd_path.exists() else None,
    }


@router.get("/experiments/{exp_id}/scheme-file/{kind}")
def get_scheme_file(exp_id: int, kind: str, user: dict = Depends(get_current_user)) -> FileResponse:
    with db_session() as conn:
        exp = _fetch_exp_row(conn, exp_id)
    col = {"image": "scheme_img_path", "cdxml": "scheme_cdxml_path"}.get(kind)
    if not col:
        raise HTTPException(status_code=400, detail="Invalid scheme file kind.")
    path = config.resolve_data_relpath(exp.get(col))
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="Scheme file not found.")
    media, _ = mimetypes.guess_type(path.name)
    return FileResponse(str(path), media_type=media or "application/octet-stream", filename=path.name)


@router.post("/experiments/{exp_id}/tlc-photo")
def upload_tlc_photo(
    exp_id: int,
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
) -> dict:
    """Upload a real photograph of the TLC plate."""
    with db_session() as conn:
        exp = _fetch_exp_row(conn, exp_id)
        assert_experiment_owner(exp, user)
        suffix = Path(file.filename or "tlc.jpg").suffix.lower()
        if suffix not in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
            raise HTTPException(status_code=400, detail="TLC photo must be an image (PNG, JPG, WEBP, BMP).")
        exp_dir = config.get_experiment_attachment_dir(exp["project_code"], exp["exp_code"])
        saved = _save_upload_file(file, exp_dir, prefix="tlc_photo_")
        existing = conn.execute("SELECT photo_path FROM tlc_plates WHERE exp_id = ?", (exp_id,)).fetchone()
        if existing and existing["photo_path"]:
            old = config.resolve_data_relpath(existing["photo_path"])
            if old and old.exists() and old != saved:
                old.unlink(missing_ok=True)
        rel = config.to_data_relpath(saved)
        if existing:
            conn.execute("UPDATE tlc_plates SET photo_path = ? WHERE exp_id = ?", (rel, exp_id))
        else:
            conn.execute(
                "INSERT INTO tlc_plates (exp_id, solvent_system, visualization, spots_json, photo_path, notes) VALUES (?, '', '', '[]', ?, '')",
                (exp_id, rel),
            )
        conn.execute("UPDATE experiments SET updated_at = ? WHERE id = ?", (utc_now_iso(), exp_id))
        log_audit(conn, exp_id, "TLC_PHOTO", user["id"], f"Uploaded TLC plate photo: {saved.name}")
    return {"photo_path": rel, "mtime": saved.stat().st_mtime}


@router.get("/experiments/{exp_id}/tlc-photo")
def get_tlc_photo(exp_id: int, user: dict = Depends(get_current_user)) -> FileResponse:
    with db_session() as conn:
        row = conn.execute("SELECT photo_path FROM tlc_plates WHERE exp_id = ?", (exp_id,)).fetchone()
    if not row or not row["photo_path"]:
        raise HTTPException(status_code=404, detail="No TLC photo attached.")
    path = config.resolve_data_relpath(row["photo_path"])
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="TLC photo file missing on disk.")
    media, _ = mimetypes.guess_type(path.name)
    return FileResponse(str(path), media_type=media or "image/jpeg", filename=path.name)


@router.post("/experiments/{exp_id}/attachments", status_code=status.HTTP_201_CREATED)
def upload_attachment(
    exp_id: int,
    file: UploadFile = File(...),
    label: str = Form(default=""),
    include_in_pdf: bool = Form(default=True),
    user: dict = Depends(get_current_user),
) -> dict:
    """Upload NMR/LCMS/HRMS PDF, spectrum image, or literature document."""
    with db_session() as conn:
        exp = _fetch_exp_row(conn, exp_id)
        assert_experiment_owner(exp, user)
        exp_dir = config.get_experiment_attachment_dir(exp["project_code"], exp["exp_code"])
        saved = _save_upload_file(file, exp_dir, prefix="att_")
        rel = config.to_data_relpath(saved)
        clean_label = label.strip() or Path(file.filename or saved.name).stem.replace("_", " ")
        now = utc_now_iso()
        cur = conn.execute(
            "INSERT INTO attachments (exp_id, label, file_path, include_in_pdf, created_at) VALUES (?, ?, ?, ?, ?)",
            (exp_id, clean_label, rel, 1 if include_in_pdf else 0, now),
        )
        att_id = int(cur.lastrowid)
        conn.execute("UPDATE experiments SET updated_at = ? WHERE id = ?", (now, exp_id))
        log_audit(conn, exp_id, "ATTACHMENT_ADDED", user["id"], f"Added attachment: {clean_label} ({saved.name})")
    return {
        "attachment": {
            "id": att_id,
            "exp_id": exp_id,
            "label": clean_label,
            "file_path": rel,
            "filename": saved.name,
            "include_in_pdf": include_in_pdf,
            "created_at": now,
        }
    }


@router.patch("/attachments/{att_id}")
def update_attachment(
    att_id: int,
    payload: AttachmentUpdateRequest,
    user: dict = Depends(get_current_user),
) -> dict:
    with db_session() as conn:
        att = conn.execute("SELECT * FROM attachments WHERE id = ?", (att_id,)).fetchone()
        if not att:
            raise HTTPException(status_code=404, detail="Attachment not found.")
        exp = _fetch_exp_row(conn, att["exp_id"])
        assert_experiment_owner(exp, user)
        label = payload.label.strip() if payload.label is not None else att["label"]
        include = (1 if payload.include_in_pdf else 0) if payload.include_in_pdf is not None else att["include_in_pdf"]
        conn.execute(
            "UPDATE attachments SET label = ?, include_in_pdf = ? WHERE id = ?",
            (label, include, att_id),
        )
        updated = dict(conn.execute("SELECT * FROM attachments WHERE id = ?", (att_id,)).fetchone())
    updated["include_in_pdf"] = bool(updated["include_in_pdf"])
    updated["filename"] = Path(updated["file_path"]).name
    return {"attachment": updated}


@router.delete("/attachments/{att_id}")
def delete_attachment(att_id: int, user: dict = Depends(get_current_user)) -> dict:
    with db_session() as conn:
        att = conn.execute("SELECT * FROM attachments WHERE id = ?", (att_id,)).fetchone()
        if not att:
            raise HTTPException(status_code=404, detail="Attachment not found.")
        exp = _fetch_exp_row(conn, att["exp_id"])
        assert_experiment_owner(exp, user)
        file_path = config.resolve_data_relpath(att["file_path"])
        conn.execute("DELETE FROM attachments WHERE id = ?", (att_id,))
        log_audit(conn, att["exp_id"], "ATTACHMENT_DELETED", user["id"], f"Removed attachment: {att['label']}")
    if file_path and file_path.exists():
        file_path.unlink(missing_ok=True)
    return {"ok": True}


@router.get("/attachments/{att_id}/file")
def download_attachment(att_id: int, user: dict = Depends(get_current_user)) -> FileResponse:
    with db_session() as conn:
        att = conn.execute("SELECT * FROM attachments WHERE id = ?", (att_id,)).fetchone()
    if not att:
        raise HTTPException(status_code=404, detail="Attachment not found.")
    path = config.resolve_data_relpath(att["file_path"])
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="Attachment file missing on disk.")
    media, _ = mimetypes.guess_type(path.name)
    return FileResponse(str(path), media_type=media or "application/octet-stream", filename=path.name, content_disposition_type="inline")


@router.post("/attachments/{att_id}/open")
def open_attachment_host(att_id: int, request: Request, user: dict = Depends(get_current_user)) -> dict:
    """Open an attachment in the OS default viewer on the host PC."""
    if not is_local_request(request):
        return {"opened_host": False, "fallback_url": f"/api/attachments/{att_id}/file"}
    with db_session() as conn:
        att = conn.execute("SELECT * FROM attachments WHERE id = ?", (att_id,)).fetchone()
    if not att:
        raise HTTPException(status_code=404, detail="Attachment not found.")
    path = config.resolve_data_relpath(att["file_path"])
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="Attachment file missing on disk.")
    try:
        open_in_default_app(path)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Failed to open attachment: {exc}")
    return {"opened_host": True, "filename": path.name}


@router.post("/experiments/{exp_id}/qc-review")
def submit_qc_review(
    exp_id: int,
    payload: QCReviewRequest,
    admin: dict = Depends(require_admin),
) -> dict:
    """Admin-only: add QC sign-off status & comment WITHOUT modifying experimental data."""
    now = utc_now_iso()
    with db_session() as conn:
        exp = _fetch_exp_row(conn, exp_id)
        conn.execute(
            """
            UPDATE experiments
            SET qc_status = ?, qc_comment = ?, qc_reviewer_id = ?, qc_reviewed_at = ?
            WHERE id = ?
            """,
            (payload.qc_status, payload.qc_comment.strip(), admin["id"], now, exp_id),
        )
        log_audit(
            conn,
            exp_id,
            "QC_REVIEW",
            admin["id"],
            f"QC status set to '{payload.qc_status}'"
            + (f" — {payload.qc_comment.strip()}" if payload.qc_comment.strip() else ""),
        )
        bundle = _fetch_experiment_bundle(conn, exp_id)
    bundle["is_owner"] = int(bundle["experiment"]["author_id"]) == int(admin["id"])
    return bundle


@router.post("/experiments/{exp_id}/reassign")
def reassign_ownership(
    exp_id: int,
    payload: ReassignOwnershipRequest,
    admin: dict = Depends(require_admin),
) -> dict:
    """Admin-only: reassign experiment ownership with mandatory reason logged in audit_log."""
    with db_session() as conn:
        exp = _fetch_exp_row(conn, exp_id)
        new_owner = conn.execute(
            "SELECT id, full_name, initials FROM users WHERE id = ? AND is_active = 1",
            (payload.new_author_id,),
        ).fetchone()
        if not new_owner:
            raise HTTPException(status_code=404, detail="Target chemist account not found or inactive.")
        if int(new_owner["id"]) == int(exp["author_id"]):
            raise HTTPException(status_code=400, detail="Experiment is already assigned to this chemist.")

        old_owner_name = exp["author_name"]
        conn.execute(
            "UPDATE experiments SET author_id = ? WHERE id = ?",
            (new_owner["id"], exp_id),
        )
        log_audit(
            conn,
            exp_id,
            "OWNERSHIP_REASSIGNED",
            admin["id"],
            f"Reassigned from {old_owner_name} to {new_owner['full_name']} ({new_owner['initials']}). Reason: {payload.reason.strip()}",
        )
        bundle = _fetch_experiment_bundle(conn, exp_id)
    bundle["is_owner"] = int(bundle["experiment"]["author_id"]) == int(admin["id"])
    return bundle


@router.get("/experiments/{exp_id}/export-pdf")
def export_experiment_pdf(exp_id: int, user: dict = Depends(get_current_user)) -> FileResponse:
    """Lazily import ReportLab/pypdf/Pillow, generate client-ready compiled PDF, and return it."""
    with db_session() as conn:
        bundle = _fetch_experiment_bundle(conn, exp_id)
        log_audit(conn, exp_id, "PDF_EXPORTED", user["id"], f"Exported client PDF for {bundle['experiment']['exp_code']}")

    # Lazy import inside handler keeps idle server RAM tiny
    from app.services.pdf_export import generate_experiment_pdf

    out_path, filename = generate_experiment_pdf(
        experiment=bundle["experiment"],
        reagents=bundle["reagents"],
        tlc=bundle["tlc"],
        inventory=bundle["inventory"],
        attachments=bundle["attachments"],
    )
    return FileResponse(
        path=str(out_path),
        media_type="application/pdf",
        filename=filename,
    )
