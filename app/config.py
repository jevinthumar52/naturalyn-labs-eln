"""Application configuration and directory management.

Supports running from source, from a PyInstaller-frozen LabELN.exe,
and with an isolated LAB_ELN_HOME directory for testing.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

APP_NAME = "NATURALYN LABS ELN"
APP_BRAND = "NATURALYN LABS"
APP_TAGLINE = "Innovating Nature's Molecules"
APP_VERSION = "1.1.0"

HOST = os.environ.get("LAB_ELN_HOST", "0.0.0.0")
PORT = int(os.environ.get("LAB_ELN_PORT", "8765"))


def _resolve_resource_dir() -> Path:
    """Locate bundled read-only assets (static HTML/CSS/JS)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def _is_dir_writable(path: Path) -> bool:
    """Check if a directory can be created and written to by the current user."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _resolve_data_root() -> Path:
    """Determine writable root folder for data/ and exports/."""
    env_home = os.environ.get("LAB_ELN_HOME")
    if env_home:
        return Path(env_home).resolve()

    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if _is_dir_writable(exe_dir / "data"):
            return exe_dir
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "NaturalynLabELN"
        return Path.home() / "NaturalynLabELN"

    return Path(__file__).resolve().parent.parent


RESOURCE_DIR = _resolve_resource_dir()
STATIC_DIR = RESOURCE_DIR / "static"

BASE_DIR = _resolve_data_root()
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "eln.db"
ATTACHMENTS_DIR = DATA_DIR / "attachments"
EXPORTS_DIR = BASE_DIR / "exports"
SECRET_KEY_PATH = DATA_DIR / ".secret_key"

MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # 100 MB safety cap per attachment


def ensure_dirs() -> None:
    """Create the required runtime folder structure."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ATTACHMENTS_DIR.mkdir(parents=True, exist_ok=True)
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)


_SAFE_SEGMENT_RE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_segment(value: str, fallback: str = "ITEM") -> str:
    """Sanitize a path segment such as project code or experiment code."""
    cleaned = _SAFE_SEGMENT_RE.sub("_", (value or "").strip()).strip("._-")
    return cleaned or fallback


def safe_filename(filename: str) -> str:
    """Sanitize an uploaded filename, preserving its extension."""
    name = Path(filename or "file").name
    stem = _SAFE_SEGMENT_RE.sub("_", Path(name).stem).strip("._-") or "file"
    suffix = re.sub(r"[^A-Za-z0-9.]+", "", Path(name).suffix.lower())[:16]
    return f"{stem[:80]}{suffix}"


def get_experiment_attachment_dir(project_code: str, exp_code: str) -> Path:
    """Return data/attachments/<PROJECT_CODE>/<EXP_CODE>/, creating it."""
    path = ATTACHMENTS_DIR / safe_segment(project_code) / safe_segment(exp_code)
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_project_export_dir(project_code: str) -> Path:
    """Return exports/<PROJECT_CODE>/, creating it."""
    path = EXPORTS_DIR / safe_segment(project_code)
    path.mkdir(parents=True, exist_ok=True)
    return path


def resolve_data_relpath(rel_path: str | None) -> Path | None:
    """Safely resolve a stored relative path under BASE_DIR, preventing traversal."""
    if not rel_path:
        return None
    candidate = (BASE_DIR / rel_path).resolve()
    try:
        candidate.relative_to(BASE_DIR.resolve())
    except ValueError:
        return None
    return candidate


def to_data_relpath(path: Path) -> str:
    """Store a POSIX-style path relative to BASE_DIR for portability."""
    return path.resolve().relative_to(BASE_DIR.resolve()).as_posix()
