"""Research-Strategy Agent (Phase 2B-1-2).

Strict JSON output + deterministic verifier + ONE self-correction retry.
The LLM only proposes concepts, synonyms and a TS= query; all syntax and term
grounding checks run in Python (server/ts_syntax.py, a port of core.js).
Only the research question (and optional ecology preset terms) is sent to the
model. When no key is configured, the cap is hit, or the model fails twice, the
deterministic offline template is returned instead.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from . import ecology_preset, ts_syntax
from .llm_client import LlmBudgetError, LlmClient, LlmError, LlmUnavailable

MAX_QUESTION_LEN = 2000

SYSTEM_PROMPT = """You are the LitMap Research-Strategy Agent. You help a researcher turn ONE research question into a Web of Science Topic Search query.
Return ONLY one JSON object, with no markdown, no code fences and no extra text, using exactly these keys:
{
  "concepts": ["concept 1", "concept 2"],
  "synonyms": {"concept 1": ["synonym a", "synonym b"], "concept 2": ["synonym c"]},
  "ts": "TS=...",
  "note": "one short sentence of search advice"
}
Rules for "ts" (Web of Science syntax):
1. Start with exactly one TS= followed by an OUTER pair of parentheses around the whole Boolean expression.
2. Put synonyms of ONE concept inside one parenthesized group joined by OR; join DIFFERENT concepts with AND. Standard form: TS=((A OR B) AND (C OR D)).
3. Use double quotes for multi-word phrases and * for truncation (e.g. "bird*", "urban green space*").
4. Keep 2 to 4 concepts. Do not add a field tag other than TS= inside the expression. Do not use bare NEAR without a number (use NEAR/5).
5. Use only terms that come from the research question, your synonyms, or the preset vocabulary. Never invent unrelated domains. The preset vocabulary is an unverified candidate list (editorial_suggestion), not a validated controlled vocabulary.
The JSON "synonyms" keys must be exactly the strings in "concepts".
6. Write concepts, synonyms and the TS= query in ENGLISH (Web of Science is an English-language index). If the research question is in Chinese (or another language), translate its core concepts into English search terms; do not put Chinese characters in concepts or TS=."""

RETRY_PROMPT = (
    "Your JSON failed the deterministic verifier. Fix every issue and return ONLY the corrected JSON object "
    "with the same keys (concepts, synonyms, ts, note). Verifier feedback:\n{feedback}"
)


# --------------------------------------------------------------------------- #
# Strict JSON parsing
# --------------------------------------------------------------------------- #


def extract_json(text: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """Parse strict JSON, tolerating only a surrounding code fence."""
    raw = str(text or "").strip()
    if not raw:
        return None, "Empty model response."
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        start, end = raw.find("{"), raw.rfind("}")
        if start != -1 and end > start:
            try:
                obj = json.loads(raw[start : end + 1])
            except json.JSONDecodeError as exc:
                return None, "Model response is not valid JSON: " + str(exc)[:120]
        else:
            return None, "Model response does not contain a JSON object."
    if not isinstance(obj, dict):
        return None, "Model response must be a JSON object."
    return obj, ""


# --------------------------------------------------------------------------- #
# Deterministic verifier
# --------------------------------------------------------------------------- #


def _norm(term: str) -> str:
    s = str(term or "").strip().lower()
    s = s.strip('"').replace("*", "").strip()
    return re.sub(r"\s+", " ", s)


def clean_concept(term: str) -> str:
    """Normalize one human-facing concept/synonym for keyword matching.

    Strips surrounding markdown bold / quotes / backticks, removes WoS '*'
    truncation and '$', and collapses whitespace. Case is preserved. The '*'
    wildcard stays ONLY inside the TS query itself (ts / combinedQuery).
    """
    s = str(term or "").strip()
    s = re.sub(r"^\*{1,2}|\*{1,2}$", "", s).strip()
    s = re.sub(r"^[\"'`]+|[\"'`]+$", "", s).strip()
    s = s.replace("*", "").replace("$", "")
    return re.sub(r"\s+", " ", s).strip()


def clean_concepts(terms: Any) -> List[str]:
    """Clean a list of concept/synonym terms; drop empty, <2 char and duplicates."""
    seen = set()
    out: List[str] = []
    for t in terms or []:
        s = clean_concept(t)
        if not s or len(s) < 2 or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def _terms_in_ts(ts: str) -> List[str]:
    """Quoted phrases plus bare wildcard tokens used inside the TS expression."""
    quoted = re.findall(r'"([^"]+)"', ts)
    outside = re.sub(r'"[^"]*"', " ", ts)
    bare = re.findall(r"(?<![A-Za-z0-9_])([A-Za-z][A-Za-z0-9\-]*\*)(?![A-Za-z0-9_])", outside)
    out: List[str] = []
    for t in quoted + bare:
        if t and t not in out:
            out.append(t)
    return out


def _question_words(question: str) -> List[str]:
    words = re.findall(r"[a-z0-9\-]+", str(question or "").lower())
    return [w for w in words if len(w) > 2]


def allowed_terms(question: str, concepts: List[str], synonyms: Any, preset_enabled: bool) -> List[str]:
    """Vocabulary the query may draw on: question words, concepts, synonyms, preset terms."""
    terms: List[str] = []
    terms.extend(_question_words(question))
    for c in concepts:
        terms.append(_norm(c))
    if isinstance(synonyms, dict):
        for vals in synonyms.values():
            if isinstance(vals, list):
                for v in vals:
                    if isinstance(v, str):
                        terms.append(_norm(v))
    elif isinstance(synonyms, list):
        for vals in synonyms:
            if isinstance(vals, list):
                for v in vals:
                    if isinstance(v, str):
                        terms.append(_norm(v))
    if preset_enabled:
        terms.extend(ecology_preset.vocabulary_terms())
    seen: List[str] = []
    for t in terms:
        if t and t not in seen:
            seen.append(t)
    return seen


def normalize_synonyms(concepts: List[str], synonyms: Any) -> Dict[str, List[str]]:
    """Return a concept -> list-of-terms map (accepts dict or list-of-lists input)."""
    out: Dict[str, List[str]] = {c: [] for c in concepts}
    if isinstance(synonyms, dict):
        for c in concepts:
            vals = synonyms.get(c)
            if isinstance(vals, list):
                out[c] = [str(v).strip() for v in vals if str(v).strip()]
    elif isinstance(synonyms, list):
        for c, vals in zip(concepts, synonyms):
            if isinstance(vals, list):
                out[c] = [str(v).strip() for v in vals if str(v).strip()]
    return out


def verify_structure(obj: Dict[str, Any]) -> List[str]:
    issues: List[str] = []
    concepts = obj.get("concepts")
    if not isinstance(concepts, list) or not concepts or not all(isinstance(c, str) and c.strip() for c in concepts):
        issues.append("'concepts' must be a non-empty array of strings.")
        concepts = []
    elif len(concepts) > 6:
        issues.append("'concepts' should contain at most 6 items.")
    syn = obj.get("synonyms")
    if not isinstance(syn, (dict, list)):
        issues.append("'synonyms' must map each concept to an array of synonyms.")
    elif isinstance(syn, dict):
        missing = [c for c in concepts if c not in syn]
        if missing:
            issues.append("'synonyms' is missing concept keys: " + ", ".join(missing[:4]))
    if not isinstance(obj.get("ts"), str) or not obj.get("ts", "").strip():
        issues.append("'ts' must be a non-empty string.")
    if "note" in obj and not isinstance(obj.get("note"), str):
        issues.append("'note' must be a string.")
    return issues


def verify_strategy(obj: Dict[str, Any], question: str, preset_enabled: bool) -> Dict[str, Any]:
    """Deterministic verification: structure + TS syntax + term grounding."""
    structure_issues = verify_structure(obj)
    concepts = [c.strip() for c in obj.get("concepts", []) if isinstance(c, str) and c.strip()] if isinstance(obj.get("concepts"), list) else []
    ts = obj.get("ts") if isinstance(obj.get("ts"), str) else ""
    syntax = ts_syntax.check_ts_syntax(ts)

    syn_map = normalize_synonyms(concepts, obj.get("synonyms"))
    allowed = allowed_terms(question, concepts, syn_map, preset_enabled)

    ungrounded: List[str] = []
    for term in _terms_in_ts(ts):
        n = _norm(term)
        if not n:
            continue
        ok = False
        for a in allowed:
            if not a:
                continue
            # grounded when one side is a prefix of the other (handles wildcards / plurals)
            if a == n or a.startswith(n) or n.startswith(a):
                ok = True
                break
        if not ok and n not in str(question or "").lower():
            ungrounded.append(term)

    missing_concepts = []
    ts_lower = ts.lower()
    for c in concepts:
        variants = [c] + syn_map.get(c, [])
        found = False
        for v in variants:
            nv = _norm(v)
            if nv and (nv in ts_lower or nv.split(" ")[0] in ts_lower):
                found = True
                break
        if not found:
            missing_concepts.append(c)

    grounding_issues: List[str] = []
    if ungrounded:
        grounding_issues.append(
            "These TS terms are not grounded in the question, concepts, synonyms or preset vocabulary: "
            + ", ".join(ungrounded[:8])
        )
    if missing_concepts:
        grounding_issues.append(
            "These concepts do not appear in the TS query (use the concept or one of its synonyms): "
            + ", ".join(missing_concepts[:6])
        )
    if not concepts:
        grounding_issues.append("No concepts to ground the query against.")

    # WoS is an English-language index: Chinese terms are useless as highlight words/query terms.
    syn_terms = [x for vs in syn_map.values() for x in vs]
    cjk = [x for x in (concepts + syn_terms + _terms_in_ts(ts)) if re.search(r"[\u3400-\u9fff]", str(x))]
    if cjk:
        grounding_issues.append(
            "Search terms must be English (found CJK terms: " + ", ".join(cjk[:6]) + "). Translate the question's core concepts into English search terms."
        )

    all_issues = structure_issues + syntax["issues"] + grounding_issues
    return {
        "ok": len(all_issues) == 0,
        "structure": {"ok": len(structure_issues) == 0, "issues": structure_issues},
        "syntax": {"ok": syntax["ok"], "issues": syntax["issues"]},
        "grounding": {"ok": len(grounding_issues) == 0, "issues": grounding_issues, "ungrounded": ungrounded},
        "issues": all_issues,
    }


def feedback_text(verification: Dict[str, Any]) -> str:
    lines = ["- " + i for i in verification.get("issues", [])[:10]]
    return "\n".join(lines) if lines else "- (no issues reported)"


def quality_report(ts: str) -> Dict[str, Any]:
    """Deterministic pre-flight quality estimate (NOT a live WoS hit count)."""
    s = str(ts or "")
    quoted = re.findall(r'"[^"]+"', s)
    groups = len(re.findall(r"\(", s))
    terms = len(_terms_in_ts(s))
    wildcards = s.count("*")
    has_and = bool(re.search(r"\bAND\b", s))
    has_or = bool(re.search(r"\bOR\b", s))
    if terms <= 2:
        breadth = "narrow"
    elif terms <= 10:
        breadth = "balanced"
    else:
        breadth = "broad"
    return {
        "terms": terms,
        "quoted_phrases": len(quoted),
        "groups": groups,
        "wildcards": wildcards,
        "has_and": has_and,
        "has_or": has_or,
        "breadth": breadth,
        "note": "Deterministic pre-flight estimate only; run the query in Web of Science for real hit counts.",
    }


# --------------------------------------------------------------------------- #
# Agent loop
# --------------------------------------------------------------------------- #


def _offline_result(question: str, preset: Optional[str], reason: str, trace: List[Dict[str, Any]], limited: str = "", wc_enabled: bool = False) -> Dict[str, Any]:
    base = ts_syntax.generate_ts_offline(question)
    concepts = [clean_concept(c) for c in base["concepts"]]
    eco = ecology_preset.is_enabled(preset)
    wc_on = bool(eco and wc_enabled)
    wc = ecology_preset.wc_limit() if wc_on else ""
    return {
        "question": question,
        "preset": preset if eco else None,
        "source": "offline",
        "fallbackReason": reason,
        "limited": limited,
        "concepts": concepts,
        "synonyms": [clean_concepts(list(x)) for x in base["synonyms"]],
        "synonymMap": {c: [c] for c in concepts},
        "ts": base["ts"],
        "wcLimit": wc,
        "wcEnabled": wc_on,
        "broadQuery": base["ts"],
        "limitedQuery": ecology_preset.combined_query(base["ts"], True) if wc_on else "",
        "combinedQuery": ecology_preset.combined_query(base["ts"], wc_on),
        "query_metadata": ecology_preset.query_metadata(base["ts"], eco, wc_on),
        "tsCheck": ts_syntax.check_ts_syntax(base["ts"]),
        "note": base["note"],
        "quality": quality_report(base["ts"]),
        "verification": {
            "ok": ts_syntax.check_ts_syntax(base["ts"])["ok"],
            "syntax": ts_syntax.check_ts_syntax(base["ts"]),
            "grounding": {"ok": True, "issues": [], "ungrounded": []},
            "structure": {"ok": True, "issues": []},
            "attempts": 0,
            "corrected": False,
        },
        "trace": trace,
    }


def _preset_block(preset: Optional[str]) -> Optional[Dict[str, Any]]:
    if not ecology_preset.is_enabled(preset):
        return None
    info = ecology_preset.public_info()
    return {
        "id": info["id"],
        "version": info["version"],
        "vocabulary": info["vocabulary"],
        "vocabulary_modules": info["vocabulary_modules"],
        "wc_limit": info["wc_limit"],
        "templates": [t["ts"] for t in info["templates"]],
        "hint": (
            "The preset vocabulary is an unverified candidate list (editorial_suggestion), not a validated "
            "controlled vocabulary. Use it only as synonym suggestions where relevant to the research question. "
            "WC= is an optional subject-area scope limit, NOT a topic term: do not put WC= inside the TS= query."
        ),
    }


def run_strategy_agent(
    client: LlmClient,
    question: str,
    preset: Optional[str] = None,
    actor: str = "anon",
    force_offline: bool = False,
    wc_limit: bool = False,
) -> Dict[str, Any]:
    """Question (+ optional preset) -> verified TS query with an iteration trace.

    wc_limit=True appends the optional WoS subject-area scope limit (WC=) to
    the copy-paste query.  It is OFF by default; TS= remains the topic query.
    """
    q = str(question or "").strip()[:MAX_QUESTION_LEN]
    eco = ecology_preset.is_enabled(preset)
    wc_on = bool(eco and wc_limit)
    trace: List[Dict[str, Any]] = []

    if force_offline:
        return _offline_result(q, preset, "Offline template requested.", trace, wc_enabled=wc_on)
    if not client.settings.enabled:
        return _offline_result(q, preset, "Backend-hosted model is not configured; using the offline template.", trace, wc_enabled=wc_on)

    preset_block = _preset_block(preset)
    user_payload: Dict[str, Any] = {"research_question": q}
    if preset_block:
        user_payload["preset"] = preset_block
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
    ]

    last_issues: List[str] = []
    attempts = 0
    corrected = False
    for attempt in (1, 2):
        attempts = attempt
        try:
            resp = client.chat(messages, actor=actor, kind="strategy", temperature=0.2, max_tokens=1200)
        except LlmBudgetError as exc:
            trace.append({"iteration": attempt, "stage": "call", "accepted": False, "issues": [exc.message], "limited": exc.code})
            return _offline_result(q, preset, exc.message, trace, limited=exc.code, wc_enabled=wc_on)
        except LlmUnavailable as exc:
            return _offline_result(q, preset, exc.message, trace, wc_enabled=wc_on)
        except LlmError as exc:
            trace.append({"iteration": attempt, "stage": "call", "accepted": False, "issues": [exc.message], "error": exc.code})
            last_issues = [exc.message]
            if attempt == 2:
                return _offline_result(q, preset, "LLM call failed: " + exc.message, trace, wc_enabled=wc_on)
            continue

        content = resp.get("content", "")
        obj, parse_err = extract_json(content)
        if obj is None:
            verification = {
                "ok": False,
                "structure": {"ok": False, "issues": [parse_err]},
                "syntax": {"ok": False, "issues": []},
                "grounding": {"ok": False, "issues": [], "ungrounded": []},
                "issues": [parse_err],
            }
            obj = {}
        else:
            verification = verify_strategy(obj, q, eco)

        if verification["ok"]:
            raw_concepts = [str(c).strip() for c in obj.get("concepts", [])]
            syn_map = normalize_synonyms(raw_concepts, obj.get("synonyms"))
            concepts = [clean_concept(c) for c in raw_concepts]
            synonym_map = {clean_concept(c): clean_concepts(syn_map.get(c, [])) for c in raw_concepts}
            ts = obj["ts"].strip()
            wc = ecology_preset.wc_limit() if wc_on else ""
            trace.append(
                {
                    "iteration": attempt,
                    "stage": "verify",
                    "accepted": True,
                    "issues": [],
                    "model": resp.get("model"),
                    "tokens_in": resp.get("tokens_in"),
                    "tokens_out": resp.get("tokens_out"),
                }
            )
            return {
                "question": q,
                "preset": preset if eco else None,
                "source": "llm",
                "concepts": concepts,
                "synonyms": [synonym_map.get(c, []) for c in concepts],
                "synonymMap": synonym_map,
                "ts": ts,
                "wcLimit": wc,
                "wcEnabled": wc_on,
                "broadQuery": ts,
                "limitedQuery": ecology_preset.combined_query(ts, True) if wc_on else "",
                "combinedQuery": ecology_preset.combined_query(ts, wc_on),
                "query_metadata": ecology_preset.query_metadata(ts, eco, wc_on),
                "tsCheck": ts_syntax.check_ts_syntax(ts),
                "note": obj.get("note", "") if isinstance(obj.get("note"), str) else "",
                "quality": quality_report(ts),
                "verification": {
                    "ok": True,
                    "syntax": verification["syntax"],
                    "grounding": verification["grounding"],
                    "structure": verification["structure"],
                    "attempts": attempts,
                    "corrected": corrected,
                },
                "trace": trace,
            }

        last_issues = verification["issues"]
        trace.append(
            {
                "iteration": attempt,
                "stage": "verify",
                "accepted": False,
                "issues": list(last_issues),
                "feedback": feedback_text(verification),
                "model": resp.get("model"),
            }
        )
        if attempt == 1:
            corrected = True
            messages = messages + [
                {"role": "assistant", "content": content},
                {"role": "user", "content": RETRY_PROMPT.format(feedback=feedback_text(verification))},
            ]

    reason = "Verifier rejected the model output after one self-correction retry: " + "; ".join(last_issues[:3])
    return _offline_result(q, preset, reason, trace, wc_enabled=wc_on)
