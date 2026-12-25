"""Advisory review-hint advisor (Layer B3).

The AI never acts as a third screener, never auto-labels, never computes
human-AI agreement. For a SOLO project (no partner joined yet) it proposes a
short list of records "worth another look", grounded in the shared criteria and
the record text. The output carries NO decision field and never writes to
labels, arbitration, projects or the final included set.

Pattern follows strategy_agent.py / discovery_agent.py: strict JSON output +
deterministic verifier + ONE self-correction retry, then an actionable offline
fallback.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from .llm_client import LlmBudgetError, LlmClient, LlmError, LlmUnavailable
from .strategy_agent import extract_json

MAX_HINTS = 8
MAX_ABSTRACT_CHARS = 400

OFFLINE_MESSAGE = "离线模式：未生成复核提醒，可稍后重试或提高 LITMAP_RATE_PER_MINUTE"

SYSTEM_PROMPT = """You are the LitMap review-hint advisor. A single human screener has already screened every record of a solo literature review. Your only job is to point out records that may be worth a second look, grounded in the inclusion/exclusion criteria and the record's own text.
Return ONLY one JSON object, with no markdown, no code fences and no extra text, using exactly this shape:
{
  "hints": [
    {"rec_id": "R001", "reason": "one short sentence, grounded in the criteria and this record's text"}
  ]
}
Hard rules:
- rec_id must be an id from the provided records list.
- reason must be non-empty and grounded in the criteria and the record's title/abstract/author_keywords.
- Do NOT include a decision: no Include / Exclude / Unclear value, no "decision", "label" or "verdict" key, no score and no agreement metric.
- At most 8 hints. If nothing stands out, return an empty hints array."""

RETRY_PROMPT = (
    "Your JSON failed the deterministic verifier. Fix every issue and return ONLY the corrected JSON object "
    "with the same shape (hints). Verifier feedback:\n{feedback}"
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def catalogue(records: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compact catalogue of the project's records sent to the model.

    Only rec_id, title, truncated abstract and author_keywords are sent - never
    the API key and never another project's data.
    """
    out = []
    for r in records:
        abstract = str(r.get("abstract") or "")
        out.append(
            {
                "rec_id": r.get("rec_id"),
                "title": r.get("title") or "",
                "abstract": abstract[:MAX_ABSTRACT_CHARS],
                "author_keywords": r.get("author_keywords") or "",
            }
        )
    return out


DECISION_KEYS = ("decision", "label", "verdict")


def verify_hints(obj: Any, known_ids: Sequence[str]) -> Dict[str, Any]:
    """Deterministically drop invalid hints and reject decision-like content.

    Drops hints with an unknown rec_id, a duplicate rec_id, an empty reason, or
    any decision-like key. Returns ok=False (which triggers the one retry) when
    anything was dropped or malformed.
    """
    issues: List[str] = []
    if not isinstance(obj, dict):
        return {"ok": False, "issues": ["Response must be a JSON object."], "hints": []}
    raw = obj.get("hints")
    if not isinstance(raw, list):
        issues.append("'hints' must be an array.")
        raw = []

    known = set(known_ids)
    seen = set()
    good: List[Dict[str, str]] = []
    for idx, h in enumerate(raw, start=1):
        if not isinstance(h, dict):
            issues.append(f"Hint {idx} is not an object.")
            continue
        rid = str(h.get("rec_id") or "").strip()
        reason = str(h.get("reason") or "").strip()
        if rid not in known:
            issues.append(f"Hint {idx} has unknown rec_id '{rid or '?'}'.")
            continue
        if rid in seen:
            issues.append(f"Hint {idx} duplicates rec_id '{rid}'.")
            continue
        if not reason:
            issues.append(f"Hint {idx} has an empty reason.")
            continue
        bad = [k for k in DECISION_KEYS if k in h]
        if bad:
            issues.append(f"Hint {idx} carries decision-like key(s): {', '.join(bad)}.")
            continue
        seen.add(rid)
        good.append({"rec_id": rid, "reason": reason[:400]})

    if len(good) > MAX_HINTS:
        issues.append(f"At most {MAX_HINTS} hints allowed; kept the first {MAX_HINTS}.")
        good = good[:MAX_HINTS]

    return {"ok": len(issues) == 0, "issues": issues, "hints": good}


def _offline(
    reason: str,
    trace: List[Dict[str, Any]],
    limited: str = "",
    attempts: int = 0,
) -> Dict[str, Any]:
    return {
        "source": "offline",
        "fallbackReason": reason,
        "message": OFFLINE_MESSAGE,
        "limited": limited,
        "generated_at": _now(),
        "model": "",
        "hints": [],
        "verification": {"ok": True, "attempts": attempts, "corrected": False},
        "trace": trace,
    }


def run_review_advisor(
    client: LlmClient,
    inclusion: str,
    exclusion: str,
    records: Sequence[Dict[str, Any]],
    actor: str = "anon",
    force_offline: bool = False,
) -> Dict[str, Any]:
    """Criteria + records -> verified advisory review hints (never a decision)."""
    trace: List[Dict[str, Any]] = []
    if not records:
        return _offline("项目还没有文献记录，无需复核提醒。", trace)
    if force_offline:
        return _offline("Offline mode requested.", trace)
    if not client.settings.enabled:
        return _offline("Backend-hosted model is not configured.", trace)

    known_ids = [str(r.get("rec_id")) for r in records]
    user_payload: Dict[str, Any] = {
        "inclusion_criteria": str(inclusion or ""),
        "exclusion_criteria": str(exclusion or ""),
        "records": catalogue(records),
    }
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
    ]

    attempts = 0
    corrected = False
    last_issues: List[str] = []
    for attempt in (1, 2):
        attempts = attempt
        try:
            resp = client.chat(messages, actor=actor, kind="review", temperature=0.2, max_tokens=1000)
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
            verification = {"ok": False, "issues": [parse_err], "hints": []}
        else:
            verification = verify_hints(obj, known_ids)

        if verification["ok"]:
            trace.append(
                {
                    "iteration": attempt,
                    "stage": "verify",
                    "accepted": True,
                    "issues": [],
                    "model": resp.get("model"),
                }
            )
            return {
                "source": "llm",
                "generated_at": _now(),
                "model": resp.get("model", ""),
                "hints": verification["hints"],
                "verification": {"ok": True, "attempts": attempts, "corrected": corrected},
                "trace": trace,
            }

        last_issues = verification["issues"]
        trace.append(
            {
                "iteration": attempt,
                "stage": "verify",
                "accepted": False,
                "issues": list(last_issues),
                "feedback": "\n".join("- " + i for i in last_issues[:10]),
                "model": resp.get("model"),
            }
        )
        if attempt == 1:
            corrected = True
            messages = messages + [
                {"role": "assistant", "content": content},
                {"role": "user", "content": RETRY_PROMPT.format(feedback="\n".join("- " + i for i in last_issues[:10]))},
            ]

    reason = "Verifier rejected the review hints after one self-correction retry: " + "; ".join(last_issues[:3])
    return _offline(reason, trace, attempts=attempts)
