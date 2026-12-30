"""Hot-safe SQLite full backup and single-project LNB backup zip builders."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from app import config
from app.db import db_session, get_connection


def _timestamp_slug() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


def create_full_backup_zip() -> tuple[Path, str]:
    """Create a zip archive containing a WAL-safe snapshot of eln.db, attachments/, and exports/.

    Returns (temp_zip_path, download_filename). Caller should remove the temp zip after sending.
    """
    config.ensure_dirs()
    filename = f"LabELN_FullBackup_{_timestamp_slug()}.zip"
    tmp_dir = Path(tempfile.mkdtemp(prefix="labeln_backup_"))
    db_snapshot = tmp_dir / "eln.db"
    zip_path = tmp_dir / filename

    # Online SQLite backup safely captures committed WAL pages without blocking readers/writers
    src_conn = get_connection()
    dst_conn = sqlite3.connect(str(db_snapshot))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.write(db_snapshot, arcname="data/eln.db")
        if config.ATTACHMENTS_DIR.exists():
            for file_path in config.ATTACHMENTS_DIR.rglob("*"):
                if file_path.is_file():
                    arc = file_path.relative_to(config.BASE_DIR).as_posix()
                    zf.write(file_path, arcname=arc)
        if config.EXPORTS_DIR.exists():
            for file_path in config.EXPORTS_DIR.rglob("*"):
                if file_path.is_file():
                    arc = file_path.relative_to(config.BASE_DIR).as_posix()
                    zf.write(file_path, arcname=arc)
        manifest = {
            "backup_type": "full",
            "app_name": config.APP_NAME,
            "version": config.APP_VERSION,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))

    db_snapshot.unlink(missing_ok=True)
    return zip_path, filename


def create_project_backup_zip(project_id: int) -> tuple[Path, str]:
    """Create a zip archive with one project LNB's DB rows (JSON), attachments, and exports."""
    with db_session() as conn:
        project = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if not project:
            raise LookupError("Project LNB not found.")
        project_dict = dict(project)
        project_code = project_dict["code_prefix"]

        experiments = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM experiments WHERE project_id = ? ORDER BY exp_code ASC",
                (project_id,),
            ).fetchall()
        ]
        exp_ids = [e["id"] for e in experiments]

        reagents: list[dict] = []
        usage_logs: list[dict] = []
        tlc_plates: list[dict] = []
        attachments: list[dict] = []
        audit_logs: list[dict] = []

        if exp_ids:
            placeholders = ",".join("?" for _ in exp_ids)
            reagents = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM reagents WHERE exp_id IN ({placeholders}) ORDER BY exp_id, sort_order, id",
                    exp_ids,
                ).fetchall()
            ]
            usage_logs = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM material_usage_log WHERE source_exp_id IN ({placeholders}) OR target_exp_id IN ({placeholders})",
                    exp_ids + exp_ids,
                ).fetchall()
            ]
            tlc_plates = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM tlc_plates WHERE exp_id IN ({placeholders})",
                    exp_ids,
                ).fetchall()
            ]
            attachments = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM attachments WHERE exp_id IN ({placeholders})",
                    exp_ids,
                ).fetchall()
            ]
            audit_logs = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM audit_log WHERE exp_id IN ({placeholders}) ORDER BY timestamp ASC",
                    exp_ids,
                ).fetchall()
            ]

        user_ids = {e["author_id"] for e in experiments if e.get("author_id")}
        user_ids |= {e["qc_reviewer_id"] for e in experiments if e.get("qc_reviewer_id")}
        user_ids |= {a["performed_by"] for a in audit_logs if a.get("performed_by")}
        users_ref: list[dict] = []
        if user_ids:
            u_placeholders = ",".join("?" for _ in user_ids)
            users_ref = [
                dict(r)
                for r in conn.execute(
                    f"SELECT id, full_name, initials, role, created_at FROM users WHERE id IN ({u_placeholders})",
                    list(user_ids),
                ).fetchall()
            ]

    safe_code = config.safe_segment(project_code)
    filename = f"LabELN_Project_{safe_code}_{_timestamp_slug()}.zip"
    tmp_dir = Path(tempfile.mkdtemp(prefix="labeln_proj_backup_"))
    zip_path = tmp_dir / filename

    bundle = {
        "backup_type": "project_lnb",
        "app_name": config.APP_NAME,
        "version": config.APP_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "project": project_dict,
        "users_referenced": users_ref,
        "experiments": experiments,
        "reagents": reagents,
        "material_usage_log": usage_logs,
        "tlc_plates": tlc_plates,
        "attachments": attachments,
        "audit_log": audit_logs,
    }

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("project_data.json", json.dumps(bundle, indent=2))

        proj_att_dir = config.ATTACHMENTS_DIR / safe_code
        if proj_att_dir.exists():
            for file_path in proj_att_dir.rglob("*"):
                if file_path.is_file():
                    arc = file_path.relative_to(config.BASE_DIR).as_posix()
                    zf.write(file_path, arcname=arc)

        proj_exp_dir = config.EXPORTS_DIR / safe_code
        if proj_exp_dir.exists():
            for file_path in proj_exp_dir.rglob("*"):
                if file_path.is_file():
                    arc = file_path.relative_to(config.BASE_DIR).as_posix()
                    zf.write(file_path, arcname=arc)

    return zip_path, filename
