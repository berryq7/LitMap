"""Project, shared pool and criteria endpoints (Phase 2A-3).

Permissions:
  initiator (role A): PATCH /api/project, PUT /api/criteria, POST /api/pool/import
  any member (A or B): GET /api/project, GET /api/criteria, GET /api/pool

The pool parser is server/parsing.py, a faithful port of web/js/core.js, so a
file imported through the API yields the exact same records, rec_ids,
duplicates report and pool fingerprint as the offline frontend.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from . import auth, db, final_set, parsing

router = APIRouter(prefix="/api", tags=["project"])

MAX_TEXT_BYTES = 20_000_000
MAX_LIST_ITEMS = 200
MAX_KEYWORD_LEN = 120


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _project_public(row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "revealed": bool(row["revealed"]),
    }


def _criteria_default() -> dict:
    return {
        "inclusion": "",
        "exclusion": "",
        "keywords": [],
        "exclusionReasons": [],
        "updated_at": None,
    }


def _criteria_public(row) -> dict:
    if not row:
        return _criteria_default()
    try:
        keywords = json.loads(row["keywords_json"])
    except (TypeError, ValueError):
        keywords = []
    try:
        reasons = json.loads(row["exclusion_reasons_json"])
    except (TypeError, ValueError):
        reasons = []
    return {
        "inclusion": row["inclusion"],
        "exclusion": row["exclusion"],
        "keywords": keywords if isinstance(keywords, list) else [],
        "exclusionReasons": reasons if isinstance(reasons, list) else [],
        "updated_at": row["updated_at"],
    }


def _pool_public(meta) -> dict:
    """Pool summary; mirrors core.importFile's validation object."""
    if not meta:
        return {
            "count": 0,
            "format": "",
            "filename": "",
            "imported_at": None,
            "validation": {
                "rawCount": 0,
                "uniqueCount": 0,
                "duplicates": 0,
                "missingAbstract": 0,
                "missingDoi": 0,
                "fingerprint": parsing.pool_fingerprint([]),
            },
        }
    return {
        "count": meta["unique_count"],
        "format": meta["format"],
        "filename": meta["filename"],
        "imported_at": meta["imported_at"],
        "validation": {
            "rawCount": meta["raw_count"],
            "uniqueCount": meta["unique_count"],
            "duplicates": meta["duplicate_count"],
            "missingAbstract": meta["missing_abstract"],
            "missingDoi": meta["missing_doi"],
            "fingerprint": meta["fingerprint"],
        },
    }


def _record_public(row) -> dict:
    return {
        "rec_id": row["rec_id"],
        "title": row["title"],
        "abstract": row["abstract"],
        "year": row["year"],
        "journal": row["journal"],
        "doi": row["doi"],
        "author_keywords": row["author_keywords"],
        "authors": row["authors"],
        "doc_type": row["doc_type"],
    }


def _load_criteria(conn, project_id: str) -> dict:
    row = conn.execute("SELECT * FROM criteria WHERE project_id = ?", (project_id,)).fetchone()
    return _criteria_public(row)


def _load_pool(conn, project_id: str) -> dict:
    meta = conn.execute("SELECT * FROM pool_meta WHERE project_id = ?", (project_id,)).fetchone()
    return _pool_public(meta)


@router.get("/project")
def get_project(request: Request, member: dict = Depends(auth.current_member)) -> dict:
    """Shared project view for both roles: info, criteria and pool summary."""
    conn = db.connect(request.app.state.db_path)
    try:
        project = conn.execute("SELECT * FROM projects WHERE id = ?", (member["project_id"],)).fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found.")
        criteria = _load_criteria(conn, member["project_id"])
        pool = _load_pool(conn, member["project_id"])
    finally:
        conn.close()
    return {"project": _project_public(project), "criteria": criteria, "pool": pool}


class UpdateProjectBody(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None


@router.patch("/project")
def update_project(
    body: UpdateProjectBody,
    request: Request,
    member: dict = Depends(auth.require_initiator),
) -> dict:
    """Initiator-only: rename and/or re-describe the project."""
    updates = {}
    if body.name is not None:
        name = str(body.name).strip()
        if not name:
            raise HTTPException(status_code=422, detail="Project name is required.")
        if len(name) > 200:
            raise HTTPException(status_code=422, detail="Project name must be at most 200 characters.")
        updates["name"] = name
    if body.description is not None:
        description = str(body.description).strip()
        if len(description) > 2000:
            raise HTTPException(status_code=422, detail="Description must be at most 2000 characters.")
        updates["description"] = description
    if not updates:
        raise HTTPException(status_code=422, detail="Nothing to update.")

    conn = db.connect(request.app.state.db_path)
    try:
        assignments = ", ".join(f"{k} = ?" for k in updates)
        with conn:
            conn.execute(
                f"UPDATE projects SET {assignments}, updated_at = ? WHERE id = ?",
                (*updates.values(), _now(), member["project_id"]),
            )
        project = conn.execute("SELECT * FROM projects WHERE id = ?", (member["project_id"],)).fetchone()
    finally:
        conn.close()
    return {"project": _project_public(project)}


@router.get("/criteria")
def get_criteria(request: Request, member: dict = Depends(auth.current_member)) -> dict:
    """Shared screening criteria, readable by both roles."""
    conn = db.connect(request.app.state.db_path)
    try:
        criteria = _load_criteria(conn, member["project_id"])
    finally:
        conn.close()
    return {"criteria": criteria}


class CriteriaBody(BaseModel):
    inclusion: str = ""
    exclusion: str = ""
    keywords: List[str] = []
    exclusionReasons: List[str] = []


def _clean_list(values: List[str], field: str) -> List[str]:
    if len(values) > MAX_LIST_ITEMS:
        raise HTTPException(status_code=422, detail=f"{field} must have at most {MAX_LIST_ITEMS} items.")
    out: List[str] = []
    for v in values:
        s = str(v or "").strip()
        if not s:
            continue
        if len(s) > MAX_KEYWORD_LEN:
            raise HTTPException(
                status_code=422, detail=f"Each item in {field} must be at most {MAX_KEYWORD_LEN} characters."
            )
        out.append(s)
    return out


@router.put("/criteria")
def put_criteria(
    body: CriteriaBody,
    request: Request,
    member: dict = Depends(auth.require_initiator),
) -> dict:
    """Initiator-only: replace the shared screening criteria."""
    inclusion = str(body.inclusion or "")
    exclusion = str(body.exclusion or "")
    if len(inclusion) > 5000 or len(exclusion) > 5000:
        raise HTTPException(status_code=422, detail="Inclusion/exclusion text must be at most 5000 characters.")
    keywords = _clean_list(body.keywords, "keywords")
    reasons = _clean_list(body.exclusionReasons, "exclusionReasons")
    now = _now()

    conn = db.connect(request.app.state.db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO criteria (project_id, inclusion, exclusion, keywords_json, exclusion_reasons_json, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(project_id) DO UPDATE SET inclusion = excluded.inclusion, "
                "exclusion = excluded.exclusion, keywords_json = excluded.keywords_json, "
                "exclusion_reasons_json = excluded.exclusion_reasons_json, updated_at = excluded.updated_at",
                (member["project_id"], inclusion, exclusion,
                 json.dumps(keywords, ensure_ascii=False), json.dumps(reasons, ensure_ascii=False), now),
            )
            conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now, member["project_id"]))
        criteria = _load_criteria(conn, member["project_id"])
    finally:
        conn.close()
    return {"criteria": criteria}


@router.get("/pool")
def get_pool(request: Request, member: dict = Depends(auth.current_member)) -> dict:
    """Shared literature pool, readable by both roles."""
    conn = db.connect(request.app.state.db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM records WHERE project_id = ? ORDER BY seq, id", (member["project_id"],)
        ).fetchall()
        pool = _load_pool(conn, member["project_id"])
    finally:
        conn.close()
    return {"records": [_record_public(r) for r in rows], "pool": pool}


class ImportPoolBody(BaseModel):
    filename: str = ""
    text: str = ""


@router.post("/pool/import")
def import_pool(
    body: ImportPoolBody,
    request: Request,
    member: dict = Depends(auth.require_initiator),
) -> dict:
    """Initiator-only: replace the shared pool from a WoS .txt or CSV file.

    Mirrors the frontend import: parsing, dedup, rec_ids and fingerprint come
    from parsing.import_file. Replacing the pool clears labels and arbitration
    and resets reveal/lock state, since old labels no longer refer to the pool.
    """
    text = str(body.text or "")
    if len(text.encode("utf-8", errors="ignore")) > MAX_TEXT_BYTES:
        raise HTTPException(status_code=413, detail="File is too large.")
    if not text.strip():
        raise HTTPException(status_code=422, detail="File is empty.")
    filename = str(body.filename or "").strip().replace("\\", "/").split("/")[-1][:200]

    result = parsing.import_file(filename, text)
    if result.get("error"):
        raise HTTPException(status_code=422, detail=result["error"])

    records = result["records"]
    validation = result["validation"]
    now = _now()
    project_id = member["project_id"]

    conn = db.connect(request.app.state.db_path)
    try:
        # A solo project (Screener A only) stays revealed across pool re-imports:
        # there is no partner to blind against, and re-blinding would block the
        # map/report path. A two-person project still re-blinds as before.
        solo = not final_set.has_member_b(conn, project_id)
        with conn:
            conn.execute("DELETE FROM labels WHERE project_id = ?", (project_id,))
            conn.execute("DELETE FROM arbitration WHERE project_id = ?", (project_id,))
            conn.execute("DELETE FROM records WHERE project_id = ?", (project_id,))
            conn.executemany(
                "INSERT INTO records (project_id, rec_id, seq, title, abstract, year, journal, doi, "
                "author_keywords, authors, doc_type, fingerprint) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        project_id, rec["rec_id"], idx,
                        rec.get("title", ""), rec.get("abstract", ""), rec.get("year"),
                        rec.get("journal", ""), rec.get("doi", ""), rec.get("author_keywords", ""),
                        rec.get("authors", ""), rec.get("doc_type", ""),
                        parsing.record_fingerprint(rec),
                    )
                    for idx, rec in enumerate(records)
                ],
            )
            conn.execute(
                "INSERT INTO pool_meta (project_id, format, filename, raw_count, unique_count, "
                "duplicate_count, missing_abstract, missing_doi, fingerprint, imported_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(project_id) DO UPDATE SET format = excluded.format, filename = excluded.filename, "
                "raw_count = excluded.raw_count, unique_count = excluded.unique_count, "
                "duplicate_count = excluded.duplicate_count, missing_abstract = excluded.missing_abstract, "
                "missing_doi = excluded.missing_doi, fingerprint = excluded.fingerprint, "
                "imported_at = excluded.imported_at",
                (
                    project_id, result["format"], filename, validation["rawCount"], validation["uniqueCount"],
                    validation["duplicates"], validation["missingAbstract"], validation["missingDoi"],
                    validation["fingerprint"], now,
                ),
            )
            conn.execute(
                "UPDATE members SET locked = 0, locked_at = NULL WHERE project_id = ?", (project_id,)
            )
            if solo:
                conn.execute(
                    "UPDATE projects SET revealed = 1, revealed_at = ?, updated_at = ? WHERE id = ?",
                    (now, now, project_id),
                )
            else:
                conn.execute(
                    "UPDATE projects SET revealed = 0, revealed_at = NULL, updated_at = ? WHERE id = ?",
                    (now, project_id),
                )
        rows = conn.execute(
            "SELECT * FROM records WHERE project_id = ? ORDER BY seq, id", (project_id,)
        ).fetchall()
        pool = _load_pool(conn, project_id)
    finally:
        conn.close()
    return {"records": [_record_public(r) for r in rows], "pool": pool}
