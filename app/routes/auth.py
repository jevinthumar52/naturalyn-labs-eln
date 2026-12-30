"""Authentication, first-run Admin setup, and Admin user management routes."""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.db import db_session, utc_now_iso
from app.schemas import LoginRequest, SetupAdminRequest, UserCreateRequest, UserUpdateRequest
from app.security import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    create_session_token,
    get_current_user,
    hash_pin,
    require_admin,
    verify_pin,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        path="/",
    )


@router.get("/status")
def auth_status() -> dict:
    """Check whether initial Admin setup has been completed and return user picker list."""
    with db_session() as conn:
        count = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
        users = [
            {"id": r["id"], "full_name": r["full_name"], "initials": r["initials"], "role": r["role"]}
            for r in conn.execute(
                "SELECT id, full_name, initials, role FROM users WHERE is_active = 1 ORDER BY full_name ASC"
            ).fetchall()
        ]
    return {"needs_setup": count == 0, "user_count": count, "users": users}


@router.post("/setup", status_code=status.HTTP_201_CREATED)
def setup_initial_admin(payload: SetupAdminRequest, response: Response) -> dict:
    """Create the initial Admin account on first launch (only works when users table is empty)."""
    with db_session() as conn:
        count = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
        if count > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Initial setup has already been completed. Please sign in.",
            )
        now = utc_now_iso()
        cur = conn.execute(
            "INSERT INTO users (full_name, initials, pin_hash, role, is_active, created_at) VALUES (?, ?, ?, 'Admin', 1, ?)",
            (payload.full_name.strip(), payload.initials, hash_pin(payload.pin), now),
        )
        user_id = int(cur.lastrowid)
        user = {
            "id": user_id,
            "full_name": payload.full_name.strip(),
            "initials": payload.initials,
            "role": "Admin",
            "is_active": 1,
            "created_at": now,
        }

    token = create_session_token(user["id"], user["role"])
    _set_session_cookie(response, token)
    return {"user": user, "token": token}


@router.post("/login")
def login(payload: LoginRequest, response: Response) -> dict:
    """Sign in using Full Name or Initials + 4-6 digit PIN."""
    ident = payload.identifier.strip()
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT id, full_name, initials, pin_hash, role, is_active, created_at
            FROM users
            WHERE LOWER(initials) = LOWER(?) OR LOWER(full_name) = LOWER(?)
            LIMIT 1
            """,
            (ident, ident),
        ).fetchone()

    if not row or not row["is_active"] or not verify_pin(payload.pin, row["pin_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid name/initials or PIN.",
        )

    user = {
        "id": row["id"],
        "full_name": row["full_name"],
        "initials": row["initials"],
        "role": row["role"],
        "is_active": row["is_active"],
        "created_at": row["created_at"],
    }
    token = create_session_token(user["id"], user["role"])
    _set_session_cookie(response, token)
    return {"user": user, "token": token}


@router.post("/logout")
def logout(response: Response) -> dict:
    """Clear the session cookie."""
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: dict = Depends(get_current_user)) -> dict:
    return {"user": user}


@router.get("/users")
def list_users(user: dict = Depends(get_current_user)) -> dict:
    """List users (needed for author filters & Admin reassignment dropdown)."""
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT u.id, u.full_name, u.initials, u.role, u.is_active, u.created_at,
                   (SELECT COUNT(*) FROM experiments e WHERE e.author_id = u.id) AS experiment_count
            FROM users u
            ORDER BY u.is_active DESC, u.full_name ASC
            """
        ).fetchall()
    return {"users": [dict(r) for r in rows]}


@router.post("/users", status_code=status.HTTP_201_CREATED)
def create_user(payload: UserCreateRequest, admin: dict = Depends(require_admin)) -> dict:
    """Admin: create a new Chemist or Admin user account."""
    now = utc_now_iso()
    try:
        with db_session() as conn:
            cur = conn.execute(
                "INSERT INTO users (full_name, initials, pin_hash, role, is_active, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                (payload.full_name.strip(), payload.initials, hash_pin(payload.pin), payload.role, now),
            )
            uid = int(cur.lastrowid)
    except sqlite3.IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Initials '{payload.initials}' are already assigned to another user.",
        )
    return {
        "user": {
            "id": uid,
            "full_name": payload.full_name.strip(),
            "initials": payload.initials,
            "role": payload.role,
            "is_active": 1,
            "created_at": now,
            "experiment_count": 0,
        }
    }


@router.patch("/users/{user_id}")
def update_user(user_id: int, payload: UserUpdateRequest, admin: dict = Depends(require_admin)) -> dict:
    """Admin: update name, initials, role, PIN, or active status."""
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="User not found.")

        if payload.role == "Chemist" or payload.is_active is False:
            if existing["role"] == "Admin":
                other_admins = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM users WHERE role = 'Admin' AND is_active = 1 AND id != ?",
                    (user_id,),
                ).fetchone()["cnt"]
                if other_admins == 0:
                    raise HTTPException(
                        status_code=400,
                        detail="Cannot demote or deactivate the last active Admin account.",
                    )

        full_name = payload.full_name.strip() if payload.full_name is not None else existing["full_name"]
        initials = payload.initials if payload.initials is not None else existing["initials"]
        role = payload.role if payload.role is not None else existing["role"]
        is_active = (1 if payload.is_active else 0) if payload.is_active is not None else existing["is_active"]
        pin_hash = hash_pin(payload.pin) if payload.pin else existing["pin_hash"]

        try:
            conn.execute(
                "UPDATE users SET full_name = ?, initials = ?, role = ?, is_active = ?, pin_hash = ? WHERE id = ?",
                (full_name, initials, role, is_active, pin_hash, user_id),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail=f"Initials '{initials}' are already in use.")

        updated = conn.execute(
            "SELECT id, full_name, initials, role, is_active, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    return {"user": dict(updated)}
