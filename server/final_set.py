"""The fixed final included-set contract (Phase 2B-2-1).

Single place that resolves the human final decisions into the exported included
records. The Discovery Agent and the map tools consume exactly this set; the
contract fields never change:
    rec_id, title, abstract, year, journal, doi, author_keywords,
    final_decision, arbitration_reason
"""

from __future__ import annotations

from typing import Any, Dict, List

CONTRACT_FIELDS = (
    "rec_id",
    "title",
    "abstract",
    "year",
    "journal",
    "doi",
    "author_keywords",
    "final_decision",
    "arbitration_reason",
)


def _labels_for(conn, project_id: str, role: str) -> Dict[str, Dict[str, Any]]:
    rows = conn.execute(
        "SELECT record_id, decision, reason, note, at FROM labels WHERE project_id = ? AND role = ?",
        (project_id, role),
    ).fetchall()
    return {
        r["record_id"]: {"decision": r["decision"], "reason": r["reason"], "note": r["note"], "at": r["at"]}
        for r in rows
    }


def _arbitration_for(conn, project_id: str) -> Dict[str, Dict[str, Any]]:
    rows = conn.execute(
        "SELECT record_id, decision, by_name, reason, at FROM arbitration WHERE project_id = ?",
        (project_id,),
    ).fetchall()
    return {
        r["record_id"]: {"decision": r["decision"], "by": r["by_name"], "reason": r["reason"], "at": r["at"]}
        for r in rows
    }


def has_member_b(conn, project_id: str) -> bool:
    """True when a B screener member row exists for this project.

    This is the single signal that distinguishes a solo (Screener A only)
    project from a genuine two-person A/B project. It gates the solo final-set
    branch and the import-time reveal reset so a solo project's reveal state is
    never silently downgraded.
    """
    return (
        conn.execute(
            "SELECT 1 FROM members WHERE project_id = ? AND role = 'B'", (project_id,)
        ).fetchone()
        is not None
    )


def final_included_records(conn, project_id: str) -> List[Dict[str, Any]]:
    """Resolve human decisions into the final included set.

    Final decision = arbitration if present, else the shared A/B decision when
    both agree. For a SOLO project (no B member row) the initiator's own
    decision is final. Only records whose final decision is Include are
    returned.
    """
    labels_a = _labels_for(conn, project_id, "A")
    labels_b = _labels_for(conn, project_id, "B")
    arb = _arbitration_for(conn, project_id)
    solo = not has_member_b(conn, project_id)
    rows = conn.execute(
        "SELECT rec_id, title, abstract, year, journal, doi, author_keywords "
        "FROM records WHERE project_id = ? ORDER BY seq, id",
        (project_id,),
    ).fetchall()

    out: List[Dict[str, Any]] = []
    for r in rows:
        rid = r["rec_id"]
        a = (labels_a.get(rid) or {}).get("decision", "")
        b = (labels_b.get(rid) or {}).get("decision", "")
        arb_row = arb.get(rid)
        if arb_row:
            final = arb_row["decision"]
        elif solo:
            # Solo project: the single screener's decision is final. A's label
            # alone may never be final in a two-person project (see `elif a and a == b`).
            final = a
        elif a and a == b:
            final = a
        else:
            final = ""
        if final != "Include":
            continue
        out.append(
            {
                "rec_id": rid,
                "title": r["title"],
                "abstract": r["abstract"],
                "year": r["year"],
                "journal": r["journal"],
                "doi": r["doi"],
                "author_keywords": r["author_keywords"],
                "final_decision": "Include",
                "arbitration_reason": arb_row["reason"] if arb_row else "",
            }
        )
    return out
