"""Word (.docx) report export (Layer D).

GET /api/export/report.docx - initiator-only, requires reveal (same gate as
/export/final). Builds a professional Word report with python-docx.
"""

from __future__ import annotations

import json
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from . import auth, db, final_set, report_docx

router = APIRouter(prefix="/api", tags=["export"])


def _labels_for(conn, project_id: str, role: str) -> dict:
    rows = conn.execute(
        "SELECT record_id, decision, reason, note, at FROM labels WHERE project_id = ? AND role = ?",
        (project_id, role),
    ).fetchall()
    return {r["record_id"]: {"decision": r["decision"], "reason": r["reason"], "note": r["note"], "at": r["at"]} for r in rows}


def _arb_for(conn, project_id: str) -> dict:
    rows = conn.execute(
        "SELECT record_id, decision, reason FROM arbitration WHERE project_id = ?", (project_id,)
    ).fetchall()
    return {r["record_id"]: {"decision": r["decision"], "reason": r["reason"]} for r in rows}


@router.get("/export/report.docx")
def export_report_docx(request: Request, member: dict = Depends(auth.require_initiator)) -> Response:
    conn = db.connect(request.app.state.db_path)
    try:
        project = conn.execute("SELECT * FROM projects WHERE id = ?", (member["project_id"],)).fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found.")
        if not project["revealed"]:
            raise HTTPException(status_code=403, detail="Project is not revealed yet.")
        criteria = conn.execute("SELECT * FROM criteria WHERE project_id = ?", (member["project_id"],)).fetchone()
        pool = conn.execute("SELECT * FROM pool_meta WHERE project_id = ?", (member["project_id"],)).fetchone()
        records = conn.execute(
            "SELECT rec_id, title, abstract, year, journal, doi, author_keywords FROM records WHERE project_id = ? ORDER BY seq, id",
            (member["project_id"],),
        ).fetchall()
        labels_a = _labels_for(conn, member["project_id"], "A")
        labels_b = _labels_for(conn, member["project_id"], "B")
        arb = _arb_for(conn, member["project_id"])
        solo = not final_set.has_member_b(conn, member["project_id"])
        question = ""
        strategy_row = conn.execute(
            "SELECT payload_json FROM agent_artifacts WHERE project_id = ? AND kind = 'strategy'",
            (member["project_id"],),
        ).fetchone()
        if strategy_row:
            try:
                question = (json.loads(strategy_row["payload_json"]) or {}).get("question") or ""
            except (ValueError, TypeError):
                question = ""
    finally:
        conn.close()

    def final_dec(rid: str):
        if rid in arb:
            return arb[rid]["decision"], arb[rid].get("reason") or ""
        a = (labels_a.get(rid) or {}).get("decision", "")
        b = (labels_b.get(rid) or {}).get("decision", "")
        if solo:
            return a, (labels_a.get(rid) or {}).get("reason", "")
        if a and a == b:
            return a, (labels_a.get(rid) or {}).get("reason", "")
        return "", ""

    included, excluded, unclear = [], [], []
    for r in records:
        rid = r["rec_id"]
        dec, reason = final_dec(rid)
        item = {"rec_id": rid, "title": r["title"], "year": r["year"], "journal": r["journal"], "doi": r["doi"], "author_keywords": r["author_keywords"]}
        if dec == "Include":
            included.append(item)
        elif dec == "Exclude":
            excluded.append({**item, "reason": reason})
        elif dec == "Unclear":
            unclear.append(item)

    raw = pool["raw_count"] if pool else 0
    dedup = pool["unique_count"] if pool else 0
    dup = pool["duplicate_count"] if pool else 0
    summary = {
        "raw": raw,
        "deduped": dedup,
        "duplicates": dup,
        "screened_excluded": len(excluded),
        "assessed": max(0, dedup - len(excluded)),
        "included": len(included),
        "unclear": len(unclear),
    }
    criteria_public = {"inclusion": criteria["inclusion"] if criteria else "", "exclusion": criteria["exclusion"] if criteria else ""}
    body = report_docx.build_report_docx(project["name"], question, criteria_public, {"filename": pool["filename"] if pool else ""}, included, excluded, summary)

    filename = (project["name"] or "litmap") + "_report.docx"
    return Response(
        content=body,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
