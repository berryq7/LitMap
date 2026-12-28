"""Discovery Agent (Phase 2B-2-2).

Small model + strict JSON + deterministic tools + verifier + ONE retry.
The agent proposes research-gap / direction hypotheses from the final included
set; every direction MUST carry at least one evidence receipt
({record_id, doi, quote}) that verifies against the included set (DOI exists,
record id matches, quote is verbatim). Unverifiable directions / receipts are
removed deterministically - the LLM never gets to keep a hallucinated DOI.
The AI only discovers patterns and gaps; it never judges inclusion.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from . import map_tools
from .llm_client import LlmBudgetError, LlmClient, LlmError, LlmUnavailable
from .strategy_agent import extract_json

MAX_DIRECTIONS = 6
MAX_ABSTRACT_CHARS = 700
MAX_EVIDENCE_PER_DIRECTION = 4

# Generic filler phrases a direction must not lean on without a concrete,
# checkable anchor (record id / year / keyword / number). Directions whose
# gap/focus/rationale/evidence_span/next_step are all empty or filler are dropped.
GENERIC_FILLER = (
    "more research is needed", "further research", "future research", "future work",
    "further study", "understudied", "under-studied", "little is known",
    "not well understood", "poorly understood", "needs more", "more work",
    "requires further", "lacking", "scarcely", "insufficient evidence",
    "important to study", "needs to be studied", "more data is needed",
)


def _is_generic(text: str) -> bool:
    t = str(text or "").strip().lower()
    if not t:
        return True
    return any(phrase in t for phrase in GENERIC_FILLER)


SYSTEM_PROMPT = """You are the LitMap Discovery Agent. You receive the FINAL INCLUDED SET of a literature screening project (records already accepted by human screeners) plus deterministic keyword statistics.
Your job is pattern and research-gap discovery ONLY. Never state or imply inclusion/exclusion decisions.
Return ONLY one JSON object, with no markdown and no code fences, using exactly these keys:
{
  "summary": "2-3 sentence overview of the included evidence base",
  "directions": [
    {
      "title": "short research direction title",
      "gap": "the specific gap or open question",
      "focus": "ONE specific, answerable research question this direction addresses",
      "rationale": "why the included records support this direction - MUST name concrete record ids, years, journals, keywords or numbers",
      "evidence_span": "short phrase naming the years, journals or keywords actually present in the included set that support this direction",
      "next_step": "a concrete method or data to collect next (e.g. a specific field survey, model, dataset or comparison)",
      "suggested_query": "optional Web of Science TS=(...) query, or empty string",
      "evidence": [
        {"record_id": "R001", "doi": "the record's DOI exactly as given", "quote": "a VERBATIM sentence from that record's title, abstract or author keywords"}
      ]
    }
  ]
}
Hard rules:
- Every direction needs at least one evidence item.
- record_id must be an id from the provided catalogue, the DOI must be that record's DOI, and the quote must be copied word-for-word from that record (at least 12 characters).
- gap, focus, rationale and evidence_span must be specific and checkable: rationale and evidence_span must mention at least one concrete record id, year, journal, keyword or number from the provided data. Generic filler like "more research is needed" or "the field is understudied" is NOT acceptable and will be rejected.
- Never invent DOIs, record ids or quotes. If you cannot support a direction with a real receipt, omit the direction.
- Propose at most 6 directions, but prefer 2-4 concise ones. Prefer directions grounded in 2 or more included records. Keep the whole JSON compact: short fields, at most 1-2 evidence receipts per direction where possible (the JSON has a size limit).
- Write all human-readable fields (summary, title, gap, focus, rationale, evidence_span, next_step) in Simplified Chinese. The "quote" field MUST stay the exact original wording from the record (do not translate or paraphrase it)."""

RETRY_PROMPT = (
    "Your JSON failed the deterministic verifier. Fix every issue and return ONLY the corrected JSON object "
    "with the same keys (summary, directions). Problems found:\n{feedback}"
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def catalogue(records: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compact catalogue of the included set sent to the model."""
    out = []
    for r in records:
        abstract = str(r.get("abstract") or "")
        out.append(
            {
                "record_id": r.get("rec_id"),
                "title": r.get("title") or "",
                "year": r.get("year"),
                "journal": r.get("journal") or "",
                "doi": r.get("doi") or "",
                "author_keywords": r.get("author_keywords") or "",
                "abstract": abstract[:MAX_ABSTRACT_CHARS],
            }
        )
    return out


def verify_report(obj: Dict[str, Any], records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Deterministically verify a proposed report and drop unverifiable content."""
    issues: List[str] = []
    if not isinstance(obj, dict):
        return {
            "ok": False, "issues": ["Report must be a JSON object."], "directions": [],
            "metrics": {"proposed": 0, "verified": 0, "rejected": 0, "verified_rate_pct": 0.0,
                        "hallucination_rate_pct": 0.0, "receipts_proposed": 0, "receipts_verified": 0, "receipts_rejected": 0},
        }
    summary = obj.get("summary")
    if not isinstance(summary, str):
        issues.append("'summary' must be a string.")
        summary = ""
    raw_dirs = obj.get("directions")
    if not isinstance(raw_dirs, list):
        issues.append("'directions' must be an array.")
        raw_dirs = []

    proposed = 0
    verified_dirs: List[Dict[str, Any]] = []
    receipts_proposed = 0
    receipts_verified = 0
    receipts_rejected = 0
    for idx, d in enumerate(raw_dirs, start=1):
        proposed += 1
        if not isinstance(d, dict):
            issues.append(f"Direction {idx} is not an object.")
            continue
        title = str(d.get("title") or "").strip()
        gap = str(d.get("gap") or "").strip()
        rationale = str(d.get("rationale") or "").strip()
        focus = str(d.get("focus") or "").strip()
        evidence_span = str(d.get("evidence_span") or "").strip()
        next_step = str(d.get("next_step") or "").strip()
        if not title or not gap:
            issues.append(f"Direction {idx} needs non-empty 'title' and 'gap'.")
        if all(_is_generic(x) for x in (gap, focus, rationale, evidence_span, next_step)):
            issues.append(f"Direction {idx} is generic filler (no checkable focus/rationale/evidence span); rejected.")
            continue
        ev_raw = d.get("evidence")
        if not isinstance(ev_raw, list):
            ev_raw = []
        receipts_proposed += len(ev_raw)
        good_ev: List[Dict[str, str]] = []
        for ev in ev_raw:
            if not isinstance(ev, dict):
                receipts_rejected += 1
                continue
            receipt = {
                "record_id": str(ev.get("record_id") or ev.get("rec_id") or "").strip(),
                "doi": str(ev.get("doi") or "").strip(),
                "quote": str(ev.get("quote") or "").strip(),
            }
            check = map_tools.verify_receipt(records, receipt)
            if check["ok"]:
                receipts_verified += 1
                if len(good_ev) < MAX_EVIDENCE_PER_DIRECTION:
                    good_ev.append({"record_id": check["record_id"], "doi": check["doi"], "quote": receipt["quote"]})
            else:
                receipts_rejected += 1
                issues.append(f"Direction {idx} evidence rejected ({check['reason']}): record_id={receipt['record_id'] or '?'}")
        if not ev_raw:
            issues.append(f"Direction {idx} has no evidence receipts.")
        if not good_ev:
            issues.append(f"Direction {idx} has no verifiable DOI/quote receipt and was removed.")
            continue
        seen = set()
        deduped = []
        for ev in good_ev:
            key = (ev["record_id"], ev["quote"])
            if key not in seen:
                seen.add(key)
                deduped.append(ev)
        verified_dirs.append(
            {
                "title": title,
                "gap": gap,
                "focus": focus,
                "rationale": rationale,
                "evidence_span": evidence_span,
                "next_step": next_step,
                "suggested_query": str(d.get("suggested_query") or "").strip(),
                "evidence": deduped,
            }
        )

    if len(raw_dirs) > MAX_DIRECTIONS:
        issues.append(f"At most {MAX_DIRECTIONS} directions allowed; kept the first {MAX_DIRECTIONS}.")
        verified_dirs = verified_dirs[:MAX_DIRECTIONS]

    rejected = proposed - len(verified_dirs)
    rate = (len(verified_dirs) / proposed * 100.0) if proposed else 0.0
    metrics = {
        "proposed": proposed,
        "verified": len(verified_dirs),
        "rejected": rejected,
        "verified_rate_pct": round(rate, 1),
        "hallucination_rate_pct": round(100.0 - rate, 1) if proposed else 0.0,
        "receipts_proposed": receipts_proposed,
        "receipts_verified": receipts_verified,
        "receipts_rejected": receipts_rejected,
    }
    return {"ok": len(issues) == 0, "issues": issues, "directions": verified_dirs, "summary": summary.strip(), "metrics": metrics}


def _offline(
    records: Sequence[Dict[str, Any]],
    map_data: Dict[str, Any],
    reason: str,
    trace: List[Dict[str, Any]],
    attempts: int = 0,
    limited: str = "",
) -> Dict[str, Any]:
    return {
        "source": "offline",
        "fallbackReason": reason,
        "limited": limited,
        "generated_at": _now(),
        "model": "",
        "included_count": len(records),
        "summary": "",
        "directions": [],
        "metrics": {
            "proposed": 0, "verified": 0, "rejected": 0, "verified_rate_pct": 0.0,
            "hallucination_rate_pct": 0.0, "receipts_proposed": 0, "receipts_verified": 0,
            "receipts_rejected": 0, "attempts": attempts, "corrected": False,
        },
        "map": map_data,
        "trace": trace,
    }


def run_discovery_agent(
    client: LlmClient,
    records: Sequence[Dict[str, Any]],
    map_data: Dict[str, Any],
    actor: str = "anon",
    force_offline: bool = False,
) -> Dict[str, Any]:
    """Included set -> verified DOI-cited direction report (plus the deterministic map)."""
    trace: List[Dict[str, Any]] = []
    if not records:
        return _offline(records, map_data, "The final included set is empty; nothing to discover.", trace)
    if force_offline:
        return _offline(records, map_data, "Offline mode requested; deterministic map only.", trace)
    if not client.settings.enabled:
        return _offline(records, map_data, "Backend-hosted model is not configured; deterministic map only.", trace)

    tool_summary = {
        "included_count": len(records),
        "top_keywords": [f["keyword"] for f in map_data.get("keyword_frequency", [])[:15]],
        "clusters": [c["keywords"] for c in map_data.get("clusters", [])][:6],
        "top_central_keywords": [c["keyword"] for c in map_data.get("centrality", [])[:8]],
        "years": map_data.get("years", []),
        "journals": map_data.get("journals", []),
    }
    user_payload = {"included_records": catalogue(records), "deterministic_map_summary": tool_summary}
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
    ]

    attempts = 0
    corrected = False
    last_issues: List[str] = []
    last_verification = None
    for attempt in (1, 2):
        attempts = attempt
        try:
            resp = client.chat(messages, actor=actor, kind="discovery", temperature=0.3, max_tokens=4096)
        except LlmBudgetError as exc:
            trace.append({"iteration": attempt, "stage": "call", "accepted": False, "issues": [exc.message], "limited": exc.code})
            return _offline(records, map_data, exc.message, trace, attempts, limited=exc.code)
        except LlmUnavailable as exc:
            return _offline(records, map_data, exc.message, trace, attempts)
        except LlmError as exc:
            trace.append({"iteration": attempt, "stage": "call", "accepted": False, "issues": [exc.message], "error": exc.code})
            last_issues = [exc.message]
            if attempt == 2:
                return _offline(records, map_data, "LLM call failed: " + exc.message, trace, attempts)
            continue

        content = resp.get("content", "")
        obj, parse_err = extract_json(content)
        if obj is None and str(resp.get("finish_reason") or "") == "length":
            parse_err += (" The reply was cut off by the output limit (finish_reason=length). "
                          "On retry be more concise: at most 3 directions, shorter fields.")
        if obj is None:
            verification = {
                "ok": False, "issues": [parse_err], "directions": [],
                "metrics": {"proposed": 0, "verified": 0, "rejected": 0, "verified_rate_pct": 0.0,
                            "hallucination_rate_pct": 0.0, "receipts_proposed": 0, "receipts_verified": 0, "receipts_rejected": 0},
            }
        else:
            verification = verify_report(obj, records)
        last_verification = verification

        if verification["ok"]:
            trace.append(
                {
                    "iteration": attempt, "stage": "verify", "accepted": True, "issues": [],
                    "model": resp.get("model"), "metrics": verification["metrics"],
                }
            )
            metrics = dict(verification["metrics"])
            metrics["attempts"] = attempts
            metrics["corrected"] = corrected
            return {
                "source": "llm",
                "generated_at": _now(),
                "model": resp.get("model", ""),
                "included_count": len(records),
                "summary": verification.get("summary", ""),
                "directions": verification["directions"],
                "metrics": metrics,
                "map": map_data,
                "trace": trace,
            }

        last_issues = verification["issues"]
        trace.append(
            {
                "iteration": attempt, "stage": "verify", "accepted": False, "issues": list(last_issues),
                "feedback": "\n".join("- " + i for i in last_issues[:10]),
                "model": resp.get("model"), "metrics": verification["metrics"],
            }
        )
        if attempt == 1:
            corrected = True
            messages = messages + [
                {"role": "assistant", "content": content},
                {"role": "user", "content": RETRY_PROMPT.format(feedback="\n".join("- " + i for i in last_issues[:10]))},
            ]

    # Graceful degradation: after the retry we may still have some verified directions.
    # Keeping them (with a clear "partial" flag) is far more useful than throwing the whole report away.
    if last_verification and last_verification.get("directions"):
        metrics = dict(last_verification.get("metrics") or {})
        metrics["attempts"] = attempts
        metrics["corrected"] = corrected
        model = ""
        for tr in reversed(trace):
            if tr.get("model"):
                model = tr["model"]
                break
        return {
            "source": "llm",
            "partial": True,
            "partialReason": "模型两次输出都没有完全通过确定性校验；已保留通过校验的 " + str(metrics.get("verified", 0)) +
                             " 条方向，剔除 " + str(metrics.get("rejected", 0)) + " 条。可点「重新生成方向报告」再试一次。",
            "generated_at": _now(),
            "model": model,
            "included_count": len(records),
            "summary": last_verification.get("summary", ""),
            "directions": last_verification["directions"],
            "metrics": metrics,
            "map": map_data,
            "trace": trace,
        }

    reason = "Verifier rejected the discovery report after one self-correction retry: " + "; ".join(last_issues[:3])
    return _offline(records, map_data, reason, trace, attempts)
