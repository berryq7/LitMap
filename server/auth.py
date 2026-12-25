"""Token authentication helpers for member-scoped endpoints.

Clients send `Authorization: Bearer <token>`. Tokens are looked up by SHA-256
hash in the members table, so raw tokens are never stored in the database.
"""

from __future__ import annotations

from typing import Optional

from fastapi import Depends, Header, HTTPException, Request

from . import db, security


def _bearer(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip() or None


def _lookup_member(db_path, token: Optional[str]):
    if not token:
        return None
    conn = db.connect(db_path)
    try:
        row = conn.execute(
            "SELECT id, project_id, role, nickname, locked, locked_at, created_at FROM members WHERE token_hash = ?",
            (security.hash_token(token),),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def current_member(
    request: Request,
    authorization: Optional[str] = Header(default=None),
) -> dict:
    """FastAPI dependency: resolve the caller's member row from their token."""
    token = _bearer(authorization)
    member = _lookup_member(request.app.state.db_path, token)
    if not member:
        raise HTTPException(status_code=401, detail="Missing or invalid token.")
    return member


def require_initiator(member: dict = Depends(current_member)) -> dict:
    """FastAPI dependency: only the project initiator (Screener A) may proceed."""
    if member.get("role") != "A":
        raise HTTPException(status_code=403, detail="Initiator only.")
    return member
