"""Agent artifact store (Layer C2/C6).

GET  /api/artifacts/{kind} - read one saved agent result (any current member)
PUT  /api/artifacts/{kind} - save one agent result (initiator / role A only)

Artifacts are opaque JSON objects keyed by (project, kind) where kind is one of
{strategy, report, hints}. This lets the frontend persist generated TS queries,
discovery reports and review hints so a refresh never re-burns LLM credits.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from . import auth, db

router = APIRouter(prefix="/api", tags=["artifacts"])

KINDS = ("strategy", "report", "hints")
MAX_PAYLOAD_BYTES = 200_000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _check_kind(kind: str) -> str:
    k = str(kind or "").strip().lower()
    if k not in KINDS:
        raise HTTPException(status_code=404, detail="Unknown artifact kind.")
    return k


class ArtifactBody(BaseModel):
    payload: Any = None


@router.get("/artifacts/{kind}")
def get_artifact(kind: str, request: Request, member: dict = Depends(auth.current_member)) -> dict:
    k = _check_kind(kind)
    conn = db.connect(request.app.state.db_path)
    try:
        row = conn.execute(
            "SELECT payload_json, updated_at FROM agent_artifacts WHERE project_id = ? AND kind = ?",
            (member["project_id"], k),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return {"kind": k, "payload": None, "updated_at": None}
    return {"kind": k, "payload": json.loads(row["payload_json"]), "updated_at": row["updated_at"]}


@router.put("/artifacts/{kind}")
def put_artifact(
    kind: str,
    body: ArtifactBody,
    request: Request,
    member: dict = Depends(auth.require_initiator),
) -> dict:
    k = _check_kind(kind)
    payload = body.payload
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="payload must be a JSON object.")
    encoded = json.dumps(payload, ensure_ascii=False)
    if len(encoded.encode("utf-8", errors="ignore")) > MAX_PAYLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Artifact payload is too large.")
    now = _now()
    conn = db.connect(request.app.state.db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO agent_artifacts (project_id, kind, payload_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(project_id, kind) DO UPDATE SET payload_json = excluded.payload_json, "
                "updated_at = excluded.updated_at",
                (member["project_id"], k, encoded, now, now),
            )
    finally:
        conn.close()
    return {"kind": k, "ok": True, "updated_at": now}
