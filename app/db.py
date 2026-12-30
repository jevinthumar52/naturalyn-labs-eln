"""SQLite (WAL mode) database management and atomic ID generation."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from app import config


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format (seconds precision)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _configure_connection(conn: sqlite3.Connection) -> None:
    """Apply WAL mode, foreign keys, and multi-user concurrency pragmas."""
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 10000;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    conn.execute("PRAGMA cache_size = -8000;")  # ~8 MB page cache for low RAM


def get_connection(autocommit: bool = False) -> sqlite3.Connection:
    """Open a configured SQLite connection."""
    config.ensure_dirs()
    isolation = None if autocommit else ""
    conn = sqlite3.connect(
        str(config.DB_PATH),
        timeout=15.0,
        isolation_level=isolation,
        check_same_thread=False,
    )
    _configure_connection(conn)
    return conn


@contextmanager
def db_session(autocommit: bool = False) -> Iterator[sqlite3.Connection]:
    """Context manager yielding a SQLite connection and closing it cleanly."""
    conn = get_connection(autocommit=autocommit)
    try:
        yield conn
        if not autocommit:
            conn.commit()
    except Exception:
        if not autocommit:
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name   TEXT NOT NULL,
    initials    TEXT NOT NULL,
    pin_hash    TEXT NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('Chemist', 'Admin')) DEFAULT 'Chemist',
    is_active   INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL,
    UNIQUE(initials)
);

CREATE TABLE IF NOT EXISTS projects (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    code_prefix TEXT NOT NULL UNIQUE,
    client_name TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL CHECK (status IN ('Active', 'Archived')) DEFAULT 'Active',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS experiments (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id        INTEGER NOT NULL,
    exp_type          TEXT NOT NULL CHECK (exp_type IN ('T', 'INT')),
    target_no         TEXT NOT NULL,
    step_code         TEXT NOT NULL,
    page_no           INTEGER NOT NULL,
    exp_code          TEXT NOT NULL UNIQUE,
    title             TEXT NOT NULL DEFAULT '',
    author_id         INTEGER NOT NULL,
    status            TEXT NOT NULL DEFAULT 'In Progress',
    scheme_img_path   TEXT,
    scheme_cdxml_path TEXT,
    procedure         TEXT NOT NULL DEFAULT '',
    observation       TEXT NOT NULL DEFAULT '',
    workup            TEXT NOT NULL DEFAULT '',
    purification      TEXT NOT NULL DEFAULT '',
    output_name       TEXT NOT NULL DEFAULT '',
    output_mw         REAL,
    output_qty_g      REAL,
    output_qty_unit   TEXT NOT NULL DEFAULT 'g',
    output_yield_pct  REAL,
    nmr_1h            TEXT NOT NULL DEFAULT '',
    nmr_13c           TEXT NOT NULL DEFAULT '',
    lcms              TEXT NOT NULL DEFAULT '',
    mp_bp             TEXT NOT NULL DEFAULT '',
    ir_notes          TEXT NOT NULL DEFAULT '',
    conclusion        TEXT NOT NULL DEFAULT '',
    qc_status         TEXT NOT NULL DEFAULT 'Pending Review',
    qc_comment        TEXT NOT NULL DEFAULT '',
    qc_reviewer_id    INTEGER,
    qc_reviewed_at    TEXT,
    era_level         TEXT NOT NULL CHECK (era_level IN ('LOW', 'HIGH')) DEFAULT 'LOW',
    era_notes         TEXT NOT NULL DEFAULT '',
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    FOREIGN KEY (project_id)     REFERENCES projects(id) ON DELETE RESTRICT,
    FOREIGN KEY (author_id)      REFERENCES users(id)    ON DELETE RESTRICT,
    FOREIGN KEY (qc_reviewer_id) REFERENCES users(id)    ON DELETE SET NULL,
    UNIQUE(project_id, exp_type, target_no, step_code, page_no)
);

CREATE TABLE IF NOT EXISTS reagents (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    exp_id         INTEGER NOT NULL,
    chemical_name  TEXT NOT NULL DEFAULT '',
    role           TEXT NOT NULL DEFAULT 'Reagent',
    is_limiting    INTEGER NOT NULL DEFAULT 0,
    qty_value      REAL,
    qty_unit       TEXT NOT NULL DEFAULT 'g',
    density        REAL,
    mw             REAL,
    mmol           REAL,
    eq             REAL,
    source_type    TEXT NOT NULL CHECK (source_type IN ('commercial', 'internal_exp')) DEFAULT 'commercial',
    source_exp_id  INTEGER,
    source_text    TEXT NOT NULL DEFAULT '',
    calc_mode      TEXT NOT NULL DEFAULT 'mw',
    conc_value     REAL,
    sort_order     INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (exp_id)        REFERENCES experiments(id) ON DELETE CASCADE,
    FOREIGN KEY (source_exp_id) REFERENCES experiments(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS material_usage_log (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    source_exp_id INTEGER NOT NULL,
    target_exp_id INTEGER NOT NULL,
    used_qty_g    REAL NOT NULL DEFAULT 0.0,
    updated_at    TEXT NOT NULL,
    FOREIGN KEY (source_exp_id) REFERENCES experiments(id) ON DELETE RESTRICT,
    FOREIGN KEY (target_exp_id) REFERENCES experiments(id) ON DELETE CASCADE,
    UNIQUE(source_exp_id, target_exp_id)
);

CREATE TABLE IF NOT EXISTS tlc_plates (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    exp_id          INTEGER NOT NULL UNIQUE,
    solvent_system  TEXT NOT NULL DEFAULT '',
    visualization   TEXT NOT NULL DEFAULT '',
    spots_json      TEXT NOT NULL DEFAULT '[]',
    photo_path      TEXT,
    canvas_img_path TEXT,
    notes           TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (exp_id) REFERENCES experiments(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS attachments (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    exp_id         INTEGER NOT NULL,
    label          TEXT NOT NULL DEFAULT '',
    file_path      TEXT NOT NULL,
    include_in_pdf INTEGER NOT NULL DEFAULT 1,
    created_at     TEXT NOT NULL,
    FOREIGN KEY (exp_id) REFERENCES experiments(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    exp_id       INTEGER,
    action       TEXT NOT NULL,
    performed_by INTEGER,
    details      TEXT NOT NULL DEFAULT '',
    timestamp    TEXT NOT NULL,
    FOREIGN KEY (exp_id)       REFERENCES experiments(id) ON DELETE CASCADE,
    FOREIGN KEY (performed_by) REFERENCES users(id)       ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_experiments_project ON experiments(project_id);
CREATE INDEX IF NOT EXISTS idx_experiments_author ON experiments(author_id);
CREATE INDEX IF NOT EXISTS idx_experiments_series ON experiments(project_id, exp_type, target_no, step_code);
CREATE INDEX IF NOT EXISTS idx_reagents_exp ON reagents(exp_id);
CREATE INDEX IF NOT EXISTS idx_reagents_source_exp ON reagents(source_exp_id);
CREATE INDEX IF NOT EXISTS idx_usage_source ON material_usage_log(source_exp_id);
CREATE INDEX IF NOT EXISTS idx_usage_target ON material_usage_log(target_exp_id);
CREATE INDEX IF NOT EXISTS idx_attachments_exp ON attachments(exp_id);
CREATE INDEX IF NOT EXISTS idx_audit_exp ON audit_log(exp_id);
"""


def _run_migrations(conn: sqlite3.Connection) -> None:
    """Safely add newer columns to existing eln.db files without losing data."""
    exp_cols = {r["name"] for r in conn.execute("PRAGMA table_info(experiments)").fetchall()}
    if "era_level" not in exp_cols:
        conn.execute("ALTER TABLE experiments ADD COLUMN era_level TEXT NOT NULL DEFAULT 'LOW'")
    if "era_notes" not in exp_cols:
        conn.execute("ALTER TABLE experiments ADD COLUMN era_notes TEXT NOT NULL DEFAULT ''")

    rg_cols = {r["name"] for r in conn.execute("PRAGMA table_info(reagents)").fetchall()}
    if "calc_mode" not in rg_cols:
        conn.execute("ALTER TABLE reagents ADD COLUMN calc_mode TEXT NOT NULL DEFAULT 'mw'")
    if "conc_value" not in rg_cols:
        conn.execute("ALTER TABLE reagents ADD COLUMN conc_value REAL")


def init_db() -> None:
    """Initialize database directory, enable WAL mode, and create all tables."""
    config.ensure_dirs()
    with db_session() as conn:
        mode = conn.execute("PRAGMA journal_mode = WAL;").fetchone()
        _ = mode  # WAL persisted at database header level
        conn.executescript(SCHEMA_SQL)
        _run_migrations(conn)


def format_exp_code(
    project_prefix: str, exp_type: str, target_no: str, step_code: str, page_no: int
) -> str:
    """Format strict hierarchy: <PROJECT>-<TYPE>-<TARGET>-<STEP>-<PAGE>."""
    return f"{project_prefix.upper()}-{exp_type.upper()}-{target_no}-{step_code.upper()}-{page_no:03d}"


def get_next_page_no(conn: sqlite3.Connection, project_id: int) -> int:
    """Return the next sequential page number across the entire Project LNB."""
    row = conn.execute(
        "SELECT COALESCE(MAX(page_no), 0) AS max_page FROM experiments WHERE project_id = ?",
        (project_id,),
    ).fetchone()
    return int(row["max_page"]) + 1


def create_experiment_atomic(
    project_id: int,
    exp_type: str,
    target_no: str,
    step_code: str,
    title: str,
    author_id: int,
) -> dict:
    """Atomically allocate MAX(page_no) + 1 across the Project LNB and insert.

    Uses SQLite BEGIN IMMEDIATE so concurrent chemists on office Wi-Fi
    never receive duplicate page numbers or duplicate experiment IDs.
    """
    now = utc_now_iso()
    conn = get_connection(autocommit=True)
    try:
        conn.execute("BEGIN IMMEDIATE")
        project = conn.execute(
            "SELECT id, code_prefix, status FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
        if not project:
            conn.execute("ROLLBACK")
            raise LookupError("Project LNB not found.")
        if project["status"] != "Active":
            conn.execute("ROLLBACK")
            raise ValueError("Cannot create experiments in an archived project LNB.")

        next_page = get_next_page_no(conn, project_id)
        if next_page > 999:
            conn.execute("ROLLBACK")
            raise ValueError("Page sequence limit (999) reached for this Project LNB.")

        exp_code = format_exp_code(project["code_prefix"], exp_type, target_no, step_code, next_page)
        # Double-safety guard ensuring full EXP_CODE never repeats
        while conn.execute("SELECT 1 FROM experiments WHERE exp_code = ?", (exp_code,)).fetchone():
            next_page += 1
            if next_page > 999:
                conn.execute("ROLLBACK")
                raise ValueError("Page sequence limit (999) reached for this Project LNB.")
            exp_code = format_exp_code(project["code_prefix"], exp_type, target_no, step_code, next_page)

        cur = conn.execute(
            """
            INSERT INTO experiments (
                project_id, exp_type, target_no, step_code, page_no, exp_code,
                title, author_id, status, qc_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'In Progress', 'Pending Review', ?, ?)
            """,
            (project_id, exp_type, target_no, step_code, next_page, exp_code, title.strip(), author_id, now, now),
        )
        exp_id = int(cur.lastrowid)

        conn.execute(
            "INSERT INTO tlc_plates (exp_id, solvent_system, visualization, spots_json, notes) VALUES (?, '', '', '[]', '')",
            (exp_id,),
        )
        conn.execute(
            "INSERT INTO audit_log (exp_id, action, performed_by, details, timestamp) VALUES (?, 'CREATED', ?, ?, ?)",
            (exp_id, author_id, f"Created experiment {exp_code}", now),
        )
        conn.execute("COMMIT")

        # Ensure attachment folder exists on disk immediately
        config.get_experiment_attachment_dir(project["code_prefix"], exp_code)

        created = conn.execute(
            """
            SELECT e.*, p.name AS project_name, p.code_prefix AS project_code,
                   u.full_name AS author_name, u.initials AS author_initials
            FROM experiments e
            JOIN projects p ON p.id = e.project_id
            JOIN users u ON u.id = e.author_id
            WHERE e.id = ?
            """,
            (exp_id,),
        ).fetchone()
        return dict(created)
    except Exception:
        try:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


def log_audit(
    conn: sqlite3.Connection,
    exp_id: int | None,
    action: str,
    performed_by: int | None,
    details: str,
) -> None:
    """Append an audit trail record within the caller's connection/transaction."""
    conn.execute(
        "INSERT INTO audit_log (exp_id, action, performed_by, details, timestamp) VALUES (?, ?, ?, ?, ?)",
        (exp_id, action, performed_by, details, utc_now_iso()),
    )
