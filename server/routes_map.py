"""Literature-map / discovery endpoints (Phase 2B-2).

GET  /api/map/data     - deterministic map of the final included set
POST /api/map/discover - Discovery Agent report (DOI-verified directions)

Both require a revealed project; any member may call them (B gets read access after reveal).
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from . import auth, db, discovery_agent, final_set, map_tools

router = APIRouter(prefix="/api", tags=["map"])


def _included_or_403(request: Request, member: dict):
    conn = db.connect(request.app.state.db_path)
    try:
        project = conn.execute("SELECT * FROM projects WHERE id = ?", (member["project_id"],)).fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found.")
        if not project["revealed"]:
            raise HTTPException(status_code=403, detail="Project is not revealed yet.")
        return final_set.final_included_records(conn, member["project_id"])
    finally:
        conn.close()


@router.get("/map/data")
def map_data(request: Request, member: dict = Depends(auth.current_member)) -> dict:
    records = _included_or_403(request, member)
    return {"included_count": len(records), "map": map_tools.build_map(records)}


class DiscoverBody(BaseModel):
    offline: Optional[bool] = False


@router.post("/map/discover")
def map_discover(body: DiscoverBody, request: Request, member: dict = Depends(auth.current_member)) -> dict:
    records = _included_or_403(request, member)
    data = map_tools.build_map(records)
    client = request.app.state.llm_client
    return discovery_agent.run_discovery_agent(
        client,
        records,
        data,
        actor="member:" + str(member["id"]),
        force_offline=bool(body.offline),
    )
