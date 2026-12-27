"""Blind-screening labels, progress sync, reveal and adjudication (Phase 2A-4 + 2A-5).

Blinding is enforced here, server-side:
  - GET /api/labels/{role} returns 403 for the other role until the project is revealed.
  - GET /api/labels/all returns 403 until revealed.
  - GET /api/arbitration is readable by both members after reveal (read-only for B);
  - GET /api/export/final is readable by both members and requires reveal.

A label is keyed by (project_id, record_id, role); A and B never write the same
cell. Same-role conflicts resolve last-write-wins by the label's `at` timestamp.
Reveal happens automatically when both members lock, or when the initiator
calls POST /api/reveal. After reveal, labels are frozen.
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from . import auth, db, final_set, parsing

router = APIRouter(prefix="/api", tags=["screening"])

DECISIONS = ("Include", "Exclude", "Unclear")
ROLES = ("A", "B")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse_ts(value) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _norm_ts(value) -> str:
    dt = _parse_ts(value)
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z") if dt else _now()


def _labels_for(conn, project_id: str, role: str) -> dict:
    rows = conn.execute(
        "SELECT record_id, decision, reason, note, at FROM labels WHERE project_id = ? AND role = ?",
        (project_id, role),
    ).fetchall()
    return {
        r["record_id"]: {"decision": r["decision"], "reason": r["reason"], "note": r["note"], "at": r["at"]}
        for r in rows
    }


def _project_row(conn, project_id: str):
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Project not found.")
    return row


def _pool_summary(conn, project_id: str) -> dict:
    meta = conn.execute("SELECT * FROM pool_meta WHERE project_id = ?", (project_id,)).fetchone()
    if not meta:
        return {"count": 0, "fingerprint": parsing.pool_fingerprint([])}
    return {"count": meta["unique_count"], "fingerprint": meta["fingerprint"]}


def _arbitration_sig(conn, project_id: str) -> str:
    rows = conn.execute(
        "SELECT record_id, decision, by_name, reason, at FROM arbitration WHERE project_id = ? ORDER BY record_id",
        (project_id,),
    ).fetchall()
    src = "\n".join("|".join(str(r[k] or "") for k in ("record_id", "decision", "by_name", "reason", "at")) for r in rows)
    return hashlib.sha1(src.encode("utf-8")).hexdigest()[:16]


def _progress(conn, project_id: str) -> dict:
    project = _project_row(conn, project_id)
    total = conn.execute("SELECT COUNT(*) AS n FROM records WHERE project_id = ?", (project_id,)).fetchone()["n"]
    members = {m["role"]: m for m in conn.execute("SELECT * FROM members WHERE project_id = ?", (project_id,)).fetchall()}
    counts = {}
    for role in ROLES:
        counts[role] = conn.execute(
            "SELECT COUNT(*) AS n FROM labels WHERE project_id = ? AND role = ?", (project_id, role)
        ).fetchone()["n"]
    pool = _pool_summary(conn, project_id)
    return {
        "total": total,
        "labeled": counts,
        "locked": {role: bool(members[role]["locked"]) if role in members else False for role in ROLES},
        "revealed": bool(project["revealed"]),
        "revealed_at": project["revealed_at"],
        "pool_count": pool["count"],
        "pool_fingerprint": pool["fingerprint"],
        "updated_at": project["updated_at"],
        # who is in the room (drives the 2s poll so A notices when B joins)
        "member_names": {role: members[role]["nickname"] for role in ROLES if role in members},
        "arbitration_sig": _arbitration_sig(conn, project_id),
    }


def _do_reveal(conn, project_id: str) -> None:
    now = _now()
    conn.execute(
        "UPDATE projects SET revealed = 1, revealed_at = COALESCE(revealed_at, ?), updated_at = ? WHERE id = ?",
        (now, now, project_id),
    )


def _maybe_auto_reveal(conn, project_id: str) -> None:
    project = _project_row(conn, project_id)
    if project["revealed"]:
        return
    locked = conn.execute(
        "SELECT COUNT(*) AS n FROM members WHERE project_id = ? AND locked = 1", (project_id,)
    ).fetchone()["n"]
    members = conn.execute("SELECT COUNT(*) AS n FROM members WHERE project_id = ?", (project_id,)).fetchone()["n"]
    if members == 2 and locked == 2:
        _do_reveal(conn, project_id)


def _require_record(conn, project_id: str, record_id: str) -> None:
    row = conn.execute(
        "SELECT 1 FROM records WHERE project_id = ? AND rec_id = ?", (project_id, record_id)
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Record not found.")


# ---------- labels ----------


@router.get("/labels/mine")
def get_my_labels(request: Request, member: dict = Depends(auth.current_member)) -> dict:
    """Current member's own labels (own role only)."""
    conn = db.connect(request.app.state.db_path)
    try:
        project = _project_row(conn, member["project_id"])
        labels = _labels_for(conn, member["project_id"], member["role"])
        row = conn.execute(
            "SELECT locked FROM members WHERE id = ?", (member["id"],)
        ).fetchone()
    finally:
        conn.close()
    return {
        "role": member["role"],
        "labels": labels,
        "locked": bool(row["locked"]),
        "revealed": bool(project["revealed"]),
    }


@router.get("/labels/all")
def get_all_labels(request: Request, member: dict = Depends(auth.current_member)) -> dict:
    """Both label sets; 403 until the project is revealed."""
    conn = db.connect(request.app.state.db_path)
    try:
        project = _project_row(conn, member["project_id"])
        if not project["revealed"]:
            raise HTTPException(status_code=403, detail="Labels are hidden until reveal.")
        labels = {role: _labels_for(conn, member["project_id"], role) for role in ROLES}
        revealed_at = project["revealed_at"]
    finally:
        conn.close()
    return {"revealed": True, "revealed_at": revealed_at, "labels": labels}


@router.get("/labels/{role}")
def get_role_labels(role: str, request: Request, member: dict = Depends(auth.current_member)) -> dict:
    """One role's labels. The other role's endpoint is 403 before reveal."""
    role = str(role or "").upper()
    if role not in ROLES:
        raise HTTPException(status_code=404, detail="Unknown role.")
    conn = db.connect(request.app.state.db_path)
    try:
        project = _project_row(conn, member["project_id"])
        if role != member["role"] and not project["revealed"]:
            raise HTTPException(status_code=403, detail="Labels of the other screener are hidden until reveal.")
        labels = _labels_for(conn, member["project_id"], role)
    finally:
        conn.close()
    return {"role": role, "labels": labels}


class LabelBody(BaseModel):
    decision: str = ""
    reason: str = ""
    note: str = ""
    at: Optional[str] = None


@router.put("/labels/{record_id}")
def put_label(
    record_id: str,
    body: LabelBody,
    request: Request,
    member: dict = Depends(auth.current_member),
) -> dict:
    """Write the caller's own label for one record. Last-write-wins by `at`."""
    decision = str(body.decision or "")
    if decision not in DECISIONS:
        raise HTTPException(status_code=422, detail="decision must be Include, Exclude or Unclear.")
    reason = str(body.reason or "")[:500]
    note = str(body.note or "")[:2000]
    incoming_at = _norm_ts(body.at) if body.at else _now()
    incoming_dt = _parse_ts(incoming_at)

    db_path = request.app.state.db_path
    conn = db.connect(db_path)
    try:
        project = _project_row(conn, member["project_id"])
        row = conn.execute("SELECT locked FROM members WHERE id = ?", (member["id"],)).fetchone()
        if project["revealed"] and final_set.has_member_b(conn, member["project_id"]):
            raise HTTPException(status_code=403, detail="Project is revealed; labels are frozen.")
        if row["locked"]:
            raise HTTPException(status_code=403, detail="You have locked your screening; unlock before editing.")
        _require_record(conn, member["project_id"], record_id)

        existing = conn.execute(
            "SELECT decision, reason, note, at FROM labels WHERE project_id = ? AND record_id = ? AND role = ?",
            (member["project_id"], record_id, member["role"]),
        ).fetchone()
        if existing:
            existing_dt = _parse_ts(existing["at"])
            if existing_dt and incoming_dt and incoming_dt < existing_dt:
                return {"applied": False, "label": dict(existing)}

        now = _now()
        with conn:
            conn.execute(
                "INSERT INTO labels (project_id, record_id, role, decision, reason, note, at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(project_id, record_id, role) DO UPDATE SET decision = excluded.decision, "
                "reason = excluded.reason, note = excluded.note, at = excluded.at, updated_at = excluded.updated_at",
                (member["project_id"], record_id, member["role"], decision, reason, note, incoming_at, now),
            )
        saved = conn.execute(
            "SELECT decision, reason, note, at FROM labels WHERE project_id = ? AND record_id = ? AND role = ?",
            (member["project_id"], record_id, member["role"]),
        ).fetchone()
    finally:
        conn.close()
    return {"applied": True, "label": dict(saved)}


@router.delete("/labels/{record_id}")
def delete_label(record_id: str, request: Request, member: dict = Depends(auth.current_member)) -> dict:
    """Remove the caller's own label (used by undo)."""
    conn = db.connect(request.app.state.db_path)
    try:
        project = _project_row(conn, member["project_id"])
        row = conn.execute("SELECT locked FROM members WHERE id = ?", (member["id"],)).fetchone()
        if project["revealed"] and final_set.has_member_b(conn, member["project_id"]):
            raise HTTPException(status_code=403, detail="Project is revealed; labels are frozen.")
        if row["locked"]:
            raise HTTPException(status_code=403, detail="You have locked your screening; unlock before editing.")
        with conn:
            conn.execute(
                "DELETE FROM labels WHERE project_id = ? AND record_id = ? AND role = ?",
                (member["project_id"], record_id, member["role"]),
            )
    finally:
        conn.close()
    return {"ok": True}


# ---------- progress, lock, reveal ----------


@router.get("/progress")
def get_progress(request: Request, member: dict = Depends(auth.current_member)) -> dict:
    """Shared progress: per-role counts, lock state and reveal state."""
    conn = db.connect(request.app.state.db_path)
    try:
        return _progress(conn, member["project_id"])
    finally:
        conn.close()


class LockBody(BaseModel):
    locked: bool = True
    role: Optional[str] = None


@router.post("/lock")
def set_lock(body: LockBody, request: Request, member: dict = Depends(auth.current_member)) -> dict:
    """Lock/unlock a role. Members manage their own role; the initiator may manage either."""
    target = (body.role or member["role"]).upper()
    if target not in ROLES:
        raise HTTPException(status_code=422, detail="role must be A or B.")
    if target != member["role"] and member["role"] != "A":
        raise HTTPException(status_code=403, detail="Initiator only.")
    conn = db.connect(request.app.state.db_path)
    try:
        project = _project_row(conn, member["project_id"])
        if project["revealed"] and body.locked:
            raise HTTPException(status_code=409, detail="Project is already revealed.")
        now = _now()
        with conn:
            conn.execute(
                "UPDATE members SET locked = ?, locked_at = ? WHERE project_id = ? AND role = ?",
                (1 if body.locked else 0, now if body.locked else None, member["project_id"], target),
            )
            if body.locked:
                _maybe_auto_reveal(conn, member["project_id"])
        return _progress(conn, member["project_id"])
    finally:
        conn.close()


@router.post("/reveal")
def reveal(request: Request, member: dict = Depends(auth.require_initiator)) -> dict:
    """Initiator unblind: reveal both label sets immediately."""
    conn = db.connect(request.app.state.db_path)
    try:
        with conn:
            _do_reveal(conn, member["project_id"])
        progress = _progress(conn, member["project_id"])
        labels = {role: _labels_for(conn, member["project_id"], role) for role in ROLES}
        project = _project_row(conn, member["project_id"])
    finally:
        conn.close()
    return {"revealed": True, "revealed_at": project["revealed_at"], "progress": progress, "labels": labels}


@router.post("/unreveal")
def unreveal(request: Request, member: dict = Depends(auth.require_initiator)) -> dict:
    """Initiator re-blind: un-reveal and unfreeze labels.

    This is the deliberate unfreeze path: it re-blinds the two label sets and
    unlocks both members so screening can be revised, then the project can be
    revealed again. It only unfreezes labels; it can never restore blindness
    (both sides have already seen each other's judgments).
    """
    conn = db.connect(request.app.state.db_path)
    try:
        with conn:
            now = _now()
            conn.execute(
                "UPDATE projects SET revealed = 0, revealed_at = NULL, updated_at = ? WHERE id = ?",
                (now, member["project_id"]),
            )
            conn.execute(
                "UPDATE members SET locked = 0, locked_at = NULL WHERE project_id = ?",
                (member["project_id"],),
            )
        progress = _progress(conn, member["project_id"])
        labels = {role: _labels_for(conn, member["project_id"], role) for role in ROLES}
    finally:
        conn.close()
    return {"revealed": False, "progress": progress, "labels": labels}


# ---------- adjudication (initiator only, after reveal) ----------


def _arbitration_public(conn, project_id: str) -> dict:
    rows = conn.execute(
        "SELECT record_id, decision, by_name, reason, at FROM arbitration WHERE project_id = ?",
        (project_id,),
    ).fetchall()
    return {
        r["record_id"]: {"decision": r["decision"], "by": r["by_name"], "reason": r["reason"], "at": r["at"]}
        for r in rows
    }


def _require_revealed(project) -> None:
    if not project["revealed"]:
        raise HTTPException(status_code=403, detail="Project is not revealed yet.")


@router.get("/arbitration")
def get_arbitration(request: Request, member: dict = Depends(auth.current_member)) -> dict:
    conn = db.connect(request.app.state.db_path)
    try:
        project = _project_row(conn, member["project_id"])
        _require_revealed(project)
        arbitration = _arbitration_public(conn, member["project_id"])
    finally:
        conn.close()
    return {"arbitration": arbitration}


class ArbitrationBody(BaseModel):
    decision: str = ""
    reason: str = ""


@router.put("/arbitration/{record_id}")
def put_arbitration(
    record_id: str,
    body: ArbitrationBody,
    request: Request,
    member: dict = Depends(auth.require_initiator),
) -> dict:
    decision = str(body.decision or "")
    if decision not in DECISIONS:
        raise HTTPException(status_code=422, detail="decision must be Include, Exclude or Unclear.")
    reason = str(body.reason or "")[:2000]
    conn = db.connect(request.app.state.db_path)
    try:
        project = _project_row(conn, member["project_id"])
        _require_revealed(project)
        _require_record(conn, member["project_id"], record_id)
        now = _now()
        with conn:
            conn.execute(
                "INSERT INTO arbitration (project_id, record_id, decision, by_member_id, by_name, reason, at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(project_id, record_id) DO UPDATE SET decision = excluded.decision, "
                "by_member_id = excluded.by_member_id, by_name = excluded.by_name, "
                "reason = excluded.reason, at = excluded.at",
                (member["project_id"], record_id, decision, member["id"], member["nickname"], reason, now),
            )
        row = conn.execute(
            "SELECT record_id, decision, by_name, reason, at FROM arbitration WHERE project_id = ? AND record_id = ?",
            (member["project_id"], record_id),
        ).fetchone()
    finally:
        conn.close()
    return {"arbitration": {"decision": row["decision"], "by": row["by_name"], "reason": row["reason"], "at": row["at"]}}


# ---------- final included set (fixed data contract) ----------


@router.get("/export/final")
def export_final(request: Request, member: dict = Depends(auth.current_member)) -> dict:
    """Final included set, one object per included record, contract fields only.

    Final decision = arbitration if present, else the shared A/B decision when
    both agree. Records with no resolved Include decision are left out.
    """
    conn = db.connect(request.app.state.db_path)
    try:
        project = _project_row(conn, member["project_id"])
        _require_revealed(project)
        out = final_set.final_included_records(conn, member["project_id"])
    finally:
        conn.close()
    return {"count": len(out), "records": out}
