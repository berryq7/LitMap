"""Python port of the Web of Science TS= helpers in web/js/core.js (Phase 2B-1).

Matches checkTsSyntax() and generateTsOffline() exactly so the backend
Research-Strategy Agent verifies queries with the same rules the frontend uses.
Parity is verified by server/tests/test_ts_syntax.py against a fixture produced
by running the real core.js in headless Chrome.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

STOPWORDS = {
    "the", "a", "an", "of", "in", "on", "for", "and", "or", "to", "with", "how",
    "does", "do", "is", "are", "what", "effect", "impact", "relationship",
}
ALLOWED_TAGS = ["TS=", "TI=", "AB=", "AK="]
OFFLINE_NOTE = (
    "Offline template: keyword-level draft only. Review concepts, add synonyms and controlled "
    "vocabulary in Web of Science, and check the hit count before exporting."
)


def generate_ts_offline(question: str) -> Dict[str, Any]:
    """Keyword-level draft query; same output as core.generateTsOffline(question)."""
    q = str(question or "").strip()
    cleaned = re.sub(r"[^a-z0-9\s-]", " ", q.lower())
    words = [w for w in re.split(r"\s+", cleaned) if len(w) > 3 and w not in STOPWORDS]
    uniq: List[str] = []
    for w in words:
        if w not in uniq:
            uniq.append(w)
    uniq = uniq[:6]
    concepts = uniq if uniq else ["ecology", "biodiversity"]
    half = (len(concepts) + 1) // 2  # Math.ceil(n / 2)
    group_a = concepts[:half]
    group_b = concepts[half:]

    def grp(xs: List[str]) -> str:
        return "(" + " OR ".join(x + "*" for x in xs) + ")"

    ts = "TS=(" + grp(group_a) + " AND " + grp(group_b) + ")" if group_b else "TS=" + grp(group_a)
    return {
        "concepts": list(concepts),
        "synonyms": [[c] for c in concepts],
        "ts": ts,
        "note": OFFLINE_NOTE,
    }


def check_ts_syntax(ts: str) -> Dict[str, Any]:
    """Strict WoS TS= syntax check; identical issues to core.checkTsSyntax(ts)."""
    s = str(ts or "").strip()
    issues: List[str] = []
    if not re.match(r"^TS\s*=", s):
        issues.append("Start with TS= (Web of Science Topic Search).")

    def balanced(open_ch: str, close_ch: str) -> bool:
        depth = 0
        for ch in s:
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
            if depth < 0:
                return False
        return depth == 0

    if not balanced("(", ")"):
        issues.append("Parentheses are not balanced.")
    if s.count('"') % 2 != 0:
        issues.append("Quotes are not balanced.")

    for tag in re.findall(r"\b[A-Z]{2}=", s):
        if tag not in ALLOWED_TAGS:
            issues.append("Check field tag " + tag + " (common: TS, TI, AB, AK).")
    if re.search(r"\bNEAR\b", s) and not re.search(r"\bNEAR/[0-9]+\b", s):
        issues.append("NEAR should specify proximity, e.g. NEAR/5.")

    # Top-level groups (AND/OR/NOT outside parentheses/quotes): either the whole
    # expression sits in ONE outer pair of parentheses (WoS standard double parens,
    # e.g. TS=((A OR B) AND (C OR D))), OR every top-level group carries its own tag.
    segs: List[str] = []
    depth = 0
    in_q = False
    start = 0
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == '"':
            in_q = not in_q
            i += 1
            continue
        if in_q:
            i += 1
            continue
        if ch == "(":
            depth += 1
            i += 1
            continue
        if ch == ")":
            depth -= 1
            i += 1
            continue
        if depth == 0 and re.match(r"[A-Za-z]", ch) and (i == 0 or not re.match(r"[A-Za-z0-9_]", s[i - 1])):
            m = re.match(r"(?i)(AND|OR|NOT)\b", s[i:])
            if m:
                segs.append(s[start:i])
                i += len(m.group(0)) - 1
                start = i + 1
        i += 1
    segs.append(s[start:])

    untagged = None
    for seg in segs:
        if seg.strip() and not re.match(r"^\s*[A-Z]{2,4}\s*=", seg):
            untagged = seg
            break
    if untagged is not None:
        issues.append(
            "Wrap the whole expression in an outer pair of parentheses (WoS standard), e.g. "
            "TS=((A OR B) AND (C OR D)), or repeat TS= before every group. Untagged group: "
            + untagged.strip()[:36]
        )

    # Exact quotes disable WoS lemmatization; all-quoted with no truncation loses plurals
    exact = re.findall(r'"[^"]+"', s)
    if len(exact) >= 4 and "*" not in s:
        issues.append(
            'Exact quotes disable WoS stemming: all-quoted with no * truncation may miss plurals '
            '(e.g. "bird community" misses "bird communities").'
        )
    return {"ok": len(issues) == 0, "issues": issues}
