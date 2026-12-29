"""Thematic-map group naming agent (Layer D).

The frontend clusters included records deterministically (TF-IDF, works offline).
When a backend key is configured, this agent gives each cluster a short thematic
name + one-line summary + verbatim evidence receipts. It only names/summarizes
groups the human already decided to Include - it never judges inclusion, never
writes labels/arbitration, and never computes human-AI agreement.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from . import map_tools
from .llm_client import LlmBudgetError, LlmClient, LlmError, LlmUnavailable
from .strategy_agent import extract_json

MAX_EVIDENCE_PER_THEME = 2
OFFLINE_MESSAGE = "离线模式：未生成分组命名，可稍后重试或提高 LITMAP_RATE_PER_MINUTE"

SYSTEM_PROMPT = """You are the LitMap thematic-map naming assistant. You receive several clusters of records that a human reviewer already decided to INCLUDE in a review. Each cluster is defined by the human's screening data.
Your only job is to give each cluster a short, specific thematic name and a one-line summary, plus at most 2 verbatim evidence receipts from that cluster.
Return ONLY one JSON object, with no markdown and no code fences, using exactly this shape:
{
  "themes": [
    {"id": "g0", "name": "short theme name", "summary": "one sentence", "evidence": [{"rec_id": "R001", "quote": "a VERBATIM sentence from that record"}]}
  ]
}
Hard rules:
- id must be one of the provided cluster ids.
- name must be short and grounded in the cluster's records; summary one sentence.
- rec_id must belong to that cluster; quote must be copied word-for-word from that record's title/abstract/author_keywords (at least 12 characters).
- Never state inclusion/exclusion, never add a decision/label/verdict/score, never invent record ids or quotes. If you cannot support a receipt, omit it."""

RETRY_PROMPT = (
    "Your JSON failed the verifier. Fix every issue and return ONLY the corrected JSON object "
    "with the same shape (themes). Problems found:\n{feedback}"
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def verify_themes(obj: Any, clusters: Sequence[Dict[str, Any]], records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Drop invalid themes/evidence; ok=False triggers the one retry."""
    by_id = {str(r.get("rec_id")): r for r in records}
    cluster_ids = {str(c.get("id")) for c in clusters}
    cluster_records = {str(c.get("id")): {str(x) for x in (c.get("record_ids") or [])} for c in clusters}
    issues: List[str] = []
    if not isinstance(obj, dict):
        return {"ok": False, "issues": ["Response must be a JSON object."], "themes": []}
    raw = obj.get("themes")
    if not isinstance(raw, list):
        issues.append("'themes' must be an array.")
        raw = []
    seen = set()
    good: List[Dict[str, Any]] = []
    warnings: List[str] = []
    for idx, t in enumerate(raw, start=1):
        if not isinstance(t, dict):
            issues.append(f"Theme {idx} is not an object.")
            continue
        tid = str(t.get("id") or "").strip()
        name = str(t.get("name") or "").strip()
        summary = str(t.get("summary") or "").strip()
        if tid not in cluster_ids:
            issues.append(f"Theme {idx} has unknown id '{tid or '?'}'.")
            continue
        if tid in seen:
            issues.append(f"Theme {idx} duplicates id '{tid}'.")
            continue
        if not name:
            issues.append(f"Theme {idx} needs a non-empty name.")
            continue
        seen.add(tid)
        ev_raw = t.get("evidence")
        if not isinstance(ev_raw, list):
            ev_raw = []
        good_ev = []
        for ev in ev_raw:
            if not isinstance(ev, dict):
                continue
            rid = str(ev.get("rec_id") or "").strip()
            if rid not in cluster_records.get(tid, set()):
                warnings.append(f"Theme {idx} evidence rec_id '{rid}' not in cluster.")
                continue
            quote = str(ev.get("quote") or "").strip()
            rec = by_id.get(rid)
            if not rec:
                continue
            if not map_tools.verify_receipt([rec], {"record_id": rid, "doi": rec.get("doi") or "", "quote": quote})["ok"]:
                warnings.append(f"Theme {idx} evidence quote is not verbatim: rec_id={rid}.")
                continue
            if len(good_ev) < MAX_EVIDENCE_PER_THEME:
                good_ev.append({"rec_id": rid, "quote": quote})
        good.append({"id": tid, "name": name, "summary": summary, "evidence": good_ev})
    return {"ok": len(issues) == 0, "issues": issues, "warnings": warnings, "themes": good}


def _offline(reason: str, trace: List[Dict[str, Any]], limited: str = "", attempts: int = 0) -> Dict[str, Any]:
    return {"source": "offline", "fallbackReason": reason, "message": OFFLINE_MESSAGE, "limited": limited,
            "generated_at": _now(), "themes": [], "verification": {"ok": True, "attempts": attempts, "corrected": False}, "trace": trace}


def run_themes_agent(
    client: LlmClient,
    clusters: Sequence[Dict[str, Any]],
    records: Sequence[Dict[str, Any]],
    actor: str = "anon",
    force_offline: bool = False,
) -> Dict[str, Any]:
    trace: List[Dict[str, Any]] = []
    if not clusters or not records:
        return _offline("No clusters or records to name.", trace)
    if force_offline:
        return _offline("Offline mode requested.", trace)
    if not client.settings.enabled:
        return _offline("Backend-hosted model is not configured.", trace)

    rec_by_id = {str(r.get("rec_id")): r for r in records}
    payload_clusters = []
    for c in clusters:
        ids = [str(x) for x in (c.get("record_ids") or [])]
        payload_clusters.append({
            "id": str(c.get("id")),
            "records": [
                {"rec_id": rid, "title": (rec_by_id.get(rid) or {}).get("title") or "",
                 "abstract": ((rec_by_id.get(rid) or {}).get("abstract") or "")[:400],
                 "author_keywords": (rec_by_id.get(rid) or {}).get("author_keywords") or ""}
                for rid in ids if rid in rec_by_id
            ],
        })
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps({"clusters": payload_clusters}, ensure_ascii=False)},
    ]

    attempts = 0
    corrected = False
    last_issues: List[str] = []
    for attempt in (1, 2):
        attempts = attempt
        try:
            resp = client.chat(messages, actor=actor, kind="themes", temperature=0.2, max_tokens=2600)
        except LlmBudgetError as exc:
            trace.append({"iteration": attempt, "stage": "call", "accepted": False, "issues": [exc.message], "limited": exc.code})
            return _offline(exc.message, trace, limited=exc.code, attempts=attempts)
        except LlmUnavailable as exc:
            return _offline(exc.message, trace, attempts=attempts)
        except LlmError as exc:
            trace.append({"iteration": attempt, "stage": "call", "accepted": False, "issues": [exc.message], "error": exc.code})
            last_issues = [exc.message]
            if attempt == 2:
                return _offline("LLM call failed: " + exc.message, trace, attempts=attempts)
            continue

        content = resp.get("content", "")
        obj, parse_err = extract_json(content)
        if obj is None:
            if resp.get("finish_reason") == "length":
                parse_err = (parse_err + " " if parse_err else "") + "Output was cut off by the max_tokens limit; return the same themes JSON more concisely."
            verification = {"ok": False, "issues": [parse_err], "themes": []}
        else:
            verification = verify_themes(obj, clusters, records)

        if verification["ok"]:
            trace.append({"iteration": attempt, "stage": "verify", "accepted": True, "issues": [], "model": resp.get("model")})
            return {
                "source": "llm", "generated_at": _now(), "model": resp.get("model", ""),
                "themes": verification["themes"],
                "verification": {"ok": True, "attempts": attempts, "corrected": corrected,
                                  "warnings": verification.get("warnings", [])},
                "trace": trace,
            }

        last_issues = verification["issues"]
        trace.append({"iteration": attempt, "stage": "verify", "accepted": False, "issues": list(last_issues),
                      "feedback": "\n".join("- " + i for i in last_issues[:10]), "model": resp.get("model")})
        if attempt == 1:
            corrected = True
            messages = messages + [
                {"role": "assistant", "content": content},
                {"role": "user", "content": RETRY_PROMPT.format(feedback="\n".join("- " + i for i in last_issues[:10]))},
            ]

    return _offline("Verifier rejected the theme names after one retry: " + "; ".join(last_issues[:3]), trace, attempts=attempts)
