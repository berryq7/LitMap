"""Room and role endpoints (Phase 2A-2).

Flow:
  initiator POST /api/projects        -> project + 6-8 digit room code + owner token (role A)
  participant POST /api/rooms/join    -> body {code, nickname}; returns a participant token (role B)
  initiator POST /api/rooms/regenerate -> revoke the current code and issue a new one
  initiator POST /api/rooms/revoke     -> revoke the current code (room closes for new joins)

Raw tokens are returned once and never stored; only SHA-256 hashes are persisted.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from . import auth, db, security

router = APIRouter(prefix="/api", tags=["rooms"])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _clean_name(value: str, field: str, max_len: int, required: bool = True) -> str:
    s = str(value or "").strip()
    if required and not s:
        raise HTTPException(status_code=422, detail=f"{field} is required.")
    if len(s) > max_len:
        raise HTTPException(status_code=422, detail=f"{field} must be at most {max_len} characters.")
    return s


class CreateProjectBody(BaseModel):
    name: str = ""
    description: str = ""
    nickname: str = "Screener A"
    solo: bool = False


class JoinRoomBody(BaseModel):
    code: str = ""
    nickname: str = ""


def _project_public(row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "revealed": bool(row["revealed"]),
    }


@router.post("/projects", status_code=201)
def create_project(body: CreateProjectBody, request: Request) -> dict:
    db_path = request.app.state.db_path
    name = _clean_name(body.name, "Project name", 200)
    description = _clean_name(body.description, "Description", 2000, required=False)
    nickname = _clean_name(body.nickname, "Nickname", 40, required=False) or "Screener A"
    solo = bool(body.solo)
    now = _now()
    token = security.new_token()

    conn = db.connect(db_path)
    try:
        project_id = security.new_project_id()
        with conn:
            if solo:
                # Solo project: Screener A only, no room code, already revealed
                # (there is no partner to blind against). A can still invite a
                # partner later via the invite code, which re-blinds the project.
                conn.execute(
                    "INSERT INTO projects (id, name, description, owner_token_hash, created_at, updated_at, revealed, revealed_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                    (project_id, name, description, security.hash_token(token), now, now, now),
                )
            else:
                conn.execute(
                    "INSERT INTO projects (id, name, description, owner_token_hash, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (project_id, name, description, security.hash_token(token), now, now),
                )
            conn.execute(
                "INSERT INTO members (project_id, role, nickname, token_hash, created_at) VALUES (?, 'A', ?, ?, ?)",
                (project_id, nickname, security.hash_token(token), now),
            )
            code = None
            if not solo:
                code = security.generate_room_code(conn)
                conn.execute(
                    "INSERT INTO rooms (project_id, code, active, created_at) VALUES (?, ?, 1, ?)",
                    (project_id, code, now),
                )
        project = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    finally:
        conn.close()

    return {
        "project": _project_public(project),
        "role": "A",
        "member": {"role": "A", "nickname": nickname},
        "room": {"code": code},
        "token": token,
    }


@router.post("/rooms/join")
def join_room(body: JoinRoomBody, request: Request, response: Response) -> dict:
    limiter = getattr(request.app.state, "join_limiter", None)
    client_ip = request.client.host if request.client else "unknown"
    if limiter is not None:
        allowed, retry_after = limiter.allow(client_ip)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Too many join attempts. Please wait and try again.",
                headers={"Retry-After": str(retry_after)},
            )

    code = str(body.code or "").strip().replace(" ", "").replace("-", "")
    nickname = _clean_name(body.nickname, "Nickname", 40)
    if not security.is_valid_code_format(code):
        raise HTTPException(status_code=404, detail="Invalid or revoked room code.")

    db_path = request.app.state.db_path
    conn = db.connect(db_path)
    try:
        room = conn.execute(
            "SELECT * FROM rooms WHERE code = ? AND active = 1", (code,)
        ).fetchone()
        if not room:
            raise HTTPException(status_code=404, detail="Invalid or revoked room code.")
        project = conn.execute("SELECT * FROM projects WHERE id = ?", (room["project_id"],)).fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="Invalid or revoked room code.")
        existing = conn.execute(
            "SELECT id FROM members WHERE project_id = ? AND role = 'B'", (project["id"],)
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="This room already has a participant.")
        token = security.new_token()
        now = _now()
        # A solo project has revealed = 1 and no B member. When a partner joins,
        # genuine two-person blinding must start from scratch: re-blind the
        # project and clear any locks in the same transaction that inserts B.
        was_solo = bool(project["revealed"])
        try:
            with conn:
                conn.execute(
                    "INSERT INTO members (project_id, role, nickname, token_hash, created_at) VALUES (?, 'B', ?, ?, ?)",
                    (project["id"], nickname, security.hash_token(token), now),
                )
                if was_solo:
                    conn.execute(
                        "UPDATE projects SET revealed = 0, revealed_at = NULL, updated_at = ? WHERE id = ?",
                        (now, project["id"]),
                    )
                    conn.execute(
                        "UPDATE members SET locked = 0, locked_at = NULL WHERE project_id = ?",
                        (project["id"],),
                    )
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="This room already has a participant.")
        project = conn.execute("SELECT * FROM projects WHERE id = ?", (project["id"],)).fetchone()
    finally:
        conn.close()

    response.status_code = 200
    return {
        "project": _project_public(project),
        "role": "B",
        "member": {"role": "B", "nickname": nickname},
        "token": token,
    }


@router.get("/room")
def get_room(request: Request, member: dict = Depends(auth.require_initiator)) -> dict:
    """Initiator view: current active code, project info and member summary."""
    db_path = request.app.state.db_path
    conn = db.connect(db_path)
    try:
        project = conn.execute("SELECT * FROM projects WHERE id = ?", (member["project_id"],)).fetchone()
        room = conn.execute(
            "SELECT code, active, created_at FROM rooms WHERE project_id = ? AND active = 1 "
            "ORDER BY id DESC LIMIT 1",
            (member["project_id"],),
        ).fetchone()
        members = conn.execute(
            "SELECT role, nickname, locked, created_at, last_seen_at FROM members WHERE project_id = ? ORDER BY role",
            (member["project_id"],),
        ).fetchall()
    finally:
        conn.close()
    return {
        "project": _project_public(project),
        "room": {"code": room["code"], "active": True, "created_at": room["created_at"]} if room else {"code": None, "active": False},
        "members": [dict(m) for m in members],
    }


def _rotate_code(db_path, project_id: str) -> str:
    conn = db.connect(db_path)
    try:
        now = _now()
        new_code = security.generate_room_code(conn)
        with conn:
            conn.execute(
                "UPDATE rooms SET active = 0, revoked_at = ? WHERE project_id = ? AND active = 1",
                (now, project_id),
            )
            conn.execute(
                "INSERT INTO rooms (project_id, code, active, created_at) VALUES (?, ?, 1, ?)",
                (project_id, new_code, now),
            )
        return new_code
    finally:
        conn.close()


@router.post("/rooms/regenerate")
def regenerate_room_code(request: Request, member: dict = Depends(auth.require_initiator)) -> dict:
    code = _rotate_code(request.app.state.db_path, member["project_id"])
    return {"code": code}


@router.post("/rooms/revoke")
def revoke_room_code(request: Request, member: dict = Depends(auth.require_initiator)) -> dict:
    db_path = request.app.state.db_path
    conn = db.connect(db_path)
    try:
        with conn:
            conn.execute(
                "UPDATE rooms SET active = 0, revoked_at = ? WHERE project_id = ? AND active = 1",
                (_now(), member["project_id"]),
            )
    finally:
        conn.close()
    return {"ok": True, "code": None}
