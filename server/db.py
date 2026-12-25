"""SQLite helpers and schema for the LitMap Phase 2A collaborative backend.

Uses only the Python standard library (sqlite3). One SQLite file stores every
table needed by the two-person blind-screening workflow:

  projects    - one screening project owned by the initiator (Screener A)
  rooms       - numeric invite codes linked to a project
  members     - A/B members of a project with hashed role tokens and lock state
  records     - the shared literature pool (title, abstract, metadata)
  criteria    - shared screening criteria / highlight keywords
  labels      - one row per (project, record, role); A and B never share a cell
  arbitration - initiator-only adjudication records
  llm_usage   - one row per backend-hosted LLM call (daily caps, rate accounting)

The final included-set contract fields (rec_id, title, abstract, year, journal,
doi, author_keywords, final_decision, arbitration_reason) all have a home here.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Optional

SCHEMA_VERSION = 3

DEFAULT_DB_RELATIVE = Path("server") / "data" / "litmap.db"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS projects (
    id                TEXT PRIMARY KEY,
    name              TEXT NOT NULL,
    description       TEXT NOT NULL DEFAULT '',
    owner_token_hash  TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    revealed          INTEGER NOT NULL DEFAULT 0,
    revealed_at       TEXT
);

CREATE TABLE IF NOT EXISTS rooms (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    code        TEXT NOT NULL UNIQUE,
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL,
    revoked_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_rooms_project ON rooms(project_id);

CREATE TABLE IF NOT EXISTS members (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id    TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    role          TEXT NOT NULL CHECK (role IN ('A', 'B')),
    nickname      TEXT NOT NULL,
    token_hash    TEXT NOT NULL UNIQUE,
    created_at    TEXT NOT NULL,
    last_seen_at  TEXT,
    locked        INTEGER NOT NULL DEFAULT 0,
    locked_at     TEXT,
    UNIQUE (project_id, role)
);

CREATE TABLE IF NOT EXISTS records (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id       TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    rec_id           TEXT NOT NULL,
    seq              INTEGER NOT NULL DEFAULT 0,
    title            TEXT NOT NULL DEFAULT '',
    abstract         TEXT NOT NULL DEFAULT '',
    year             INTEGER,
    journal          TEXT NOT NULL DEFAULT '',
    doi              TEXT NOT NULL DEFAULT '',
    author_keywords  TEXT NOT NULL DEFAULT '',
    authors          TEXT NOT NULL DEFAULT '',
    doc_type         TEXT NOT NULL DEFAULT '',
    fingerprint      TEXT NOT NULL DEFAULT '',
    UNIQUE (project_id, rec_id)
);
CREATE INDEX IF NOT EXISTS idx_records_project ON records(project_id, seq);

CREATE TABLE IF NOT EXISTS pool_meta (
    project_id       TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    format           TEXT NOT NULL DEFAULT '',
    filename         TEXT NOT NULL DEFAULT '',
    raw_count        INTEGER NOT NULL DEFAULT 0,
    unique_count     INTEGER NOT NULL DEFAULT 0,
    duplicate_count  INTEGER NOT NULL DEFAULT 0,
    missing_abstract INTEGER NOT NULL DEFAULT 0,
    missing_doi      INTEGER NOT NULL DEFAULT 0,
    fingerprint      TEXT NOT NULL DEFAULT '',
    imported_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS criteria (
    project_id            TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    inclusion             TEXT NOT NULL DEFAULT '',
    exclusion             TEXT NOT NULL DEFAULT '',
    keywords_json         TEXT NOT NULL DEFAULT '[]',
    exclusion_reasons_json TEXT NOT NULL DEFAULT '[]',
    updated_at            TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS labels (
    project_id  TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    record_id   TEXT NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('A', 'B')),
    decision    TEXT NOT NULL CHECK (decision IN ('Include', 'Exclude', 'Unclear')),
    reason      TEXT NOT NULL DEFAULT '',
    note        TEXT NOT NULL DEFAULT '',
    at          TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (project_id, record_id, role)
);
CREATE INDEX IF NOT EXISTS idx_labels_project_role ON labels(project_id, role);

CREATE TABLE IF NOT EXISTS arbitration (
    project_id  TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    record_id   TEXT NOT NULL,
    decision    TEXT NOT NULL CHECK (decision IN ('Include', 'Exclude', 'Unclear')),
    by_member_id INTEGER REFERENCES members(id),
    by_name     TEXT NOT NULL DEFAULT '',
    reason      TEXT NOT NULL DEFAULT '',
    at          TEXT NOT NULL,
    PRIMARY KEY (project_id, record_id)
);

CREATE TABLE IF NOT EXISTS llm_usage (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    day         TEXT NOT NULL,
    at          TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'strategy',
    provider    TEXT NOT NULL DEFAULT '',
    model       TEXT NOT NULL DEFAULT '',
    tokens_in   INTEGER NOT NULL DEFAULT 0,
    tokens_out  INTEGER NOT NULL DEFAULT 0,
    spend_usd   REAL NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'pending',
    error       TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_llm_usage_day ON llm_usage(day);

CREATE TABLE IF NOT EXISTS agent_artifacts (
    project_id   TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    PRIMARY KEY (project_id, kind)
);
"""

EXPECTED_TABLES = ("projects", "rooms", "members", "records", "pool_meta", "criteria", "labels", "arbitration", "llm_usage", "agent_artifacts")


def project_root() -> Path:
    """Repository root (the folder that contains web/ and LitMap.html)."""
    return Path(__file__).resolve().parent.parent


def default_db_path() -> Path:
    """Database path; override with the LITMAP_DB_PATH environment variable."""
    env = os.environ.get("LITMAP_DB_PATH")
    if env:
        return Path(env).expanduser()
    return project_root() / DEFAULT_DB_RELATIVE


def connect(db_path: Path | str) -> sqlite3.Connection:
    """Open a SQLite connection with foreign keys enabled and Row access."""
    path = Path(db_path)
    if str(db_path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Optional[Path | str] = None) -> Path:
    """Create the database file and all tables if they do not exist yet."""
    path = Path(db_path) if db_path is not None else default_db_path()
    conn = connect(path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    finally:
        conn.close()
    return path


def list_tables(db_path: Path | str) -> list:
    """Return user table names (used by tests and diagnostics)."""
    conn = connect(db_path)
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        return [r["name"] for r in rows]
    finally:
        conn.close()


def ping(db_path: Path | str) -> bool:
    """Return True when the database answers a trivial query."""
    try:
        conn = connect(db_path)
        try:
            conn.execute("SELECT 1").fetchone()
            return True
        finally:
            conn.close()
    except sqlite3.Error:
        return False
