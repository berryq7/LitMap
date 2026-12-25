"""Advisory AI review-hint endpoint (Layer B3).

POST /api/review/hints - initiator-only. Reads the shared criteria and the
project's own records, then returns advisory hints (never a decision, never a
write to labels/arbitration/projects/final set).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from . import auth, db, review_advisor

router = APIRouter(prefix="/api", tags=["review"])


class ReviewHintsBody(BaseModel):
    offline: bool = False


@router.post("/review/hints")
def review_hints(
    body: ReviewHintsBody,
    request: Request,
    member: dict = Depends(auth.require_initiator),
) -> dict:
    """Advisory review hints for the initiator's own project.

    Input is only the shared criteria plus this project's records; the endpoint
    never writes to labels, arbitration, projects or the final set, and never
    returns a decision or an agreement metric.
    """
    conn = db.connect(request.app.state.db_path)
    try:
        project = conn.execute(
            "SELECT id FROM projects WHERE id = ?", (member["project_id"],)
        ).fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found.")
        criteria = conn.execute(
            "SELECT inclusion, exclusion FROM criteria WHERE project_id = ?", (member["project_id"],)
        ).fetchone()
        rows = conn.execute(
            "SELECT rec_id, title, abstract, author_keywords FROM records WHERE project_id = ? ORDER BY seq, id",
            (member["project_id"],),
        ).fetchall()
    finally:
        conn.close()

    inclusion = criteria["inclusion"] if criteria else ""
    exclusion = criteria["exclusion"] if criteria else ""
    records = [dict(r) for r in rows]
    client = request.app.state.llm_client
    return review_advisor.run_review_advisor(
        client,
        inclusion,
        exclusion,
        records,
        actor="member:" + str(member["id"]),
        force_offline=bool(body.offline),
    )
