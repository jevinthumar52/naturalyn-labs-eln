"""Lightweight local authentication, scrypt PIN hashing, and RBAC guards."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from fastapi import Depends, HTTPException, Request, status

from app import config
from app.db import db_session

SESSION_COOKIE_NAME = "labeln_session"
SESSION_TTL_SECONDS = 14 * 24 * 3600  # 14 days

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


def hash_pin(pin: str) -> str:
    """Hash a 4-6 digit PIN using stdlib hashlib.scrypt with a random salt."""
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(
        pin.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${dk.hex()}"


def verify_pin(pin: str, stored_hash: str) -> bool:
    """Verify a PIN against a stored scrypt hash in constant time."""
    try:
        scheme, n_s, r_s, p_s, salt_hex, hash_hex = stored_hash.split("$")
        if scheme != "scrypt":
            return False
        dk = hashlib.scrypt(
            pin.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(bytes.fromhex(hash_hex)),
        )
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


def _get_secret_key() -> bytes:
    """Load or generate a persistent local HMAC signing key."""
    config.ensure_dirs()
    if config.SECRET_KEY_PATH.exists():
        raw = config.SECRET_KEY_PATH.read_bytes().strip()
        if len(raw) >= 32:
            return raw
    key = secrets.token_bytes(32)
    config.SECRET_KEY_PATH.write_bytes(key)
    return key


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def create_session_token(user_id: int, role: str) -> str:
    """Create a compact HMAC-SHA256 signed session token."""
    payload = {
        "uid": int(user_id),
        "role": role,
        "exp": int(time.time()) + SESSION_TTL_SECONDS,
    }
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(_get_secret_key(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def decode_session_token(token: str) -> dict[str, Any] | None:
    """Verify signature and expiration of a session token."""
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        expected_sig = hmac.new(_get_secret_key(), payload_b64.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(_b64url_encode(expected_sig), sig_b64):
            return None
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def _extract_token(request: Request) -> str | None:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:].strip()
    return request.cookies.get(SESSION_COOKIE_NAME)


def get_current_user(request: Request) -> dict[str, Any]:
    """FastAPI dependency returning the authenticated active user."""
    token = _extract_token(request)
    payload = decode_session_token(token or "")
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in with your name/initials and PIN.",
        )

    user_id = payload.get("uid")
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, full_name, initials, role, is_active, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    if not row or not row["is_active"]:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found or deactivated.",
        )
    return dict(row)


def require_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    """FastAPI dependency restricting access to Admin users."""
    if user["role"] != "Admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges are required for this action.",
        )
    return user


def assert_experiment_owner(exp_row: dict[str, Any], user: dict[str, Any]) -> None:
    """Strictly enforce experiment write ownership (even for Admins)."""
    if int(exp_row["author_id"]) != int(user["id"]):
        owner_name = exp_row.get("author_name") or "another scientist"
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Read-Only: Created by {owner_name}.",
        )
