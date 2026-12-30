"""Project LNB CRUD, archiving, and backup download routes."""

from __future__ import annotations

import shutil
import sqlite3

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.responses import FileResponse

from app.db import db_session, get_next_page_no, utc_now_iso
from app.schemas import ProjectCreateRequest, ProjectUpdateRequest
from app.security import get_current_user, require_admin
from app.services.backup import create_full_backup_zip, create_project_backup_zip

router = APIRouter(prefix="/api", tags=["projects"])


def _cleanup_temp_zip(path_str: str) -> None:
    from pathlib import Path

    p = Path(path_str)
    try:
        if p.parent.name.startswith("labeln_"):
            shutil.rmtree(p.parent, ignore_errors=True)
        else:
            p.unlink(missing_ok=True)
    except OSError:
        pass


@router.get("/projects")
def list_projects(user: dict = Depends(get_current_user)) -> dict:
    """List all project LNBs with live experiment counts."""
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT p.*,
                   (SELECT COUNT(*) FROM experiments e WHERE e.project_id = p.id) AS experiment_count,
                   (SELECT COUNT(*) FROM experiments e WHERE e.project_id = p.id AND e.qc_status = 'Approved') AS approved_count
            FROM projects p
            ORDER BY CASE WHEN p.status = 'Active' THEN 0 ELSE 1 END, p.created_at DESC
            """
        ).fetchall()
    return {"projects": [dict(r) for r in rows]}


@router.post("/projects", status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreateRequest, admin: dict = Depends(require_admin)) -> dict:
    """Create a new Project LNB (Admin only)."""
    now = utc_now_iso()
    try:
        with db_session() as conn:
            cur = conn.execute(
                """
                INSERT INTO projects (name, code_prefix, client_name, description, status, created_at)
                VALUES (?, ?, ?, ?, 'Active', ?)
                """,
                (
                    payload.name.strip(),
                    payload.code_prefix,
                    payload.client_name.strip(),
                    payload.description.strip(),
                    now,
                ),
            )
            pid = int(cur.lastrowid)
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
    except sqlite3.IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Project code '{payload.code_prefix}' already exists.",
        )
    data = dict(row)
    data["experiment_count"] = 0
    data["approved_count"] = 0
    return {"project": data}


@router.get("/projects/{project_id}/next-page")
def get_project_next_page(project_id: int, user: dict = Depends(get_current_user)) -> dict:
    """Return the next auto-incremented page number in this Project LNB."""
    with db_session() as conn:
        proj = conn.execute("SELECT id, code_prefix FROM projects WHERE id = ?", (project_id,)).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail="Project LNB not found.")
        next_page = get_next_page_no(conn, project_id)
    return {
        "project_id": project_id,
        "code_prefix": proj["code_prefix"],
        "next_page": next_page,
        "next_page_str": f"{next_page:03d}",
    }


@router.get("/projects/{project_id}")
def get_project(project_id: int, user: dict = Depends(get_current_user)) -> dict:
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT p.*,
                   (SELECT COUNT(*) FROM experiments e WHERE e.project_id = p.id) AS experiment_count
            FROM projects p
            WHERE p.id = ?
            """,
            (project_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Project LNB not found.")
    return {"project": dict(row)}


@router.patch("/projects/{project_id}")
def update_project(
    project_id: int,
    payload: ProjectUpdateRequest,
    admin: dict = Depends(require_admin),
) -> dict:
    """Update project metadata or archive/unarchive (Admin only)."""
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Project LNB not found.")

        name = payload.name.strip() if payload.name is not None else existing["name"]
        client_name = payload.client_name.strip() if payload.client_name is not None else existing["client_name"]
        description = payload.description.strip() if payload.description is not None else existing["description"]
        proj_status = payload.status if payload.status is not None else existing["status"]

        conn.execute(
            "UPDATE projects SET name = ?, client_name = ?, description = ?, status = ? WHERE id = ?",
            (name, client_name, description, proj_status, project_id),
        )
        updated = conn.execute(
            """
            SELECT p.*,
                   (SELECT COUNT(*) FROM experiments e WHERE e.project_id = p.id) AS experiment_count
            FROM projects p
            WHERE p.id = ?
            """,
            (project_id,),
        ).fetchone()
    return {"project": dict(updated)}


@router.get("/projects/{project_id}/backup")
def backup_project(
    project_id: int,
    background_tasks: BackgroundTasks,
    user: dict = Depends(get_current_user),
) -> FileResponse:
    """Download a zip backup of one project's DB rows, attachments, and exports."""
    try:
        zip_path, filename = create_project_backup_zip(project_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    background_tasks.add_task(_cleanup_temp_zip, str(zip_path))
    return FileResponse(
        path=str(zip_path),
        media_type="application/zip",
        filename=filename,
    )


@router.get("/backups/full")
def backup_full_system(
    background_tasks: BackgroundTasks,
    user: dict = Depends(get_current_user),
) -> FileResponse:
    """Download a full WAL-safe backup of eln.db, all attachments, and exports."""
    zip_path, filename = create_full_backup_zip()
    background_tasks.add_task(_cleanup_temp_zip, str(zip_path))
    return FileResponse(
        path=str(zip_path),
        media_type="application/zip",
        filename=filename,
    )
