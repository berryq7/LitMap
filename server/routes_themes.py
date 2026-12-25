"""Thematic-map group naming endpoint (Layer D).

POST /api/map/themes - initiator-only. The frontend sends its deterministic
clusters (id + record_ids); the backend names/summarizes each cluster via the
hosted model and returns verbatim evidence receipts. Never a decision, never a
write to labels/arbitration/projects/final set.
"""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from . import auth, db, themes_agent

router = APIRouter(prefix="/api", tags=["map"])


class ClusterItem(BaseModel):
    id: str = ""
    record_ids: List[str] = []


class ThemesBody(BaseModel):
    clusters: List[ClusterItem] = []
    offline: bool = False


@router.post("/map/themes")
def map_themes(
    body: ThemesBody,
    request: Request,
    member: dict = Depends(auth.require_initiator),
) -> dict:
    conn = db.connect(request.app.state.db_path)
    try:
        project = conn.execute("SELECT id FROM projects WHERE id = ?", (member["project_id"],)).fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found.")
        rows = conn.execute(
            "SELECT rec_id, title, abstract, year, journal, doi, author_keywords FROM records WHERE project_id = ? ORDER BY seq, id",
            (member["project_id"],),
        ).fetchall()
    finally:
        conn.close()

    records = [dict(r) for r in rows]
    clusters = [{"id": c.id, "record_ids": c.record_ids} for c in body.clusters]
    client = request.app.state.llm_client
    return themes_agent.run_themes_agent(
        client, clusters, records, actor="member:" + str(member["id"]), force_offline=bool(body.offline)
    )
