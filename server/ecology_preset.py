"""Optional Ecology Preset Pack (Phase 2B-1-3) — an auditable search draft.

NOT a validated controlled vocabulary. This pack is an opt-in helper (OFF by
default): candidate terms, TS= templates, and an *optional* WoS subject-area
(WC=) scope limit.

Term statuses
  official_syntax           Clarivate's documented field syntax (TS=, WC=,
                            Boolean operators). Syntax, not a vocabulary term.
  authoritative_vocabulary  candidate term checked against an authority
                            vocabulary (MeSH / AGROVOC / IUCN ...).  No term in
                            this build claims this status yet.
  editorial_suggestion      editorially proposed candidate term, NOT checked
                            against any external vocabulary (this build: all).

Terms labelled editorial_suggestion are candidates only: before using them,
check them against known relevant papers and live Web of Science hit counts.
Do not present this pack as a validated thesaurus.

References below are the references supplied with the design brief; listing
them is not a claim that any term has been verified against them.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

PRESET_ID = "ecology"
PRESET_VERSION = "0.2.0"
LAST_REVIEWED = "2026-12-28"

TERM_STATUS_LEGEND: Dict[str, str] = {
    "official_syntax": "Clarivate 官方字段语法（TS=、WC= 等），不是词表术语",
    "authoritative_vocabulary": "已对照 MeSH / AGROVOC / IUCN 等权威词表核验的候选词（本轮 0 条）",
    "editorial_suggestion": "编辑建议候选词：未对照任何外部词表核验",
}

SOURCES: List[Dict[str, str]] = [
    {
        "id": "clarivate-field-tags",
        "title": "Clarivate — Web of Science Search Field Tags",
        "url": "https://webofscience.help.clarivate.com/en-us/Content/wos-core-collection/woscc-search-field-tags.htm",
        "kind": "official_syntax",
    },
    {
        "id": "clarivate-operators",
        "title": "Clarivate — Search Operators",
        "url": "https://webofscience.help.clarivate.com/en-us/Content/search-operators.html",
        "kind": "official_syntax",
    },
    {
        "id": "nlm-mesh",
        "title": "NLM MeSH Browser",
        "url": "https://meshb.nlm.nih.gov/",
        "kind": "authoritative_vocabulary_candidate",
    },
    {
        "id": "fao-agrovoc",
        "title": "FAO AGROVOC",
        "url": "https://agrovoc.fao.org/browse/agrovoc/en/",
        "kind": "authoritative_vocabulary_candidate",
    },
    {
        "id": "iucn-connectivity",
        "title": "IUCN Ecological Connectivity Guidelines",
        "url": "https://doi.org/10.2305/IUCN.CH.2020.PAG.30.en",
        "kind": "guideline",
    },
    {
        "id": "prisma-s",
        "title": "PRISMA-S",
        "url": "https://doi.org/10.1186/s13750-021-00230-0",
        "kind": "reporting_guideline",
    },
    {
        "id": "pullin-stewart-2006",
        "title": "Pullin & Stewart — Conservation systematic review guidelines",
        "url": "https://doi.org/10.1111/j.1523-1739.2006.00485.x",
        "kind": "guideline",
    },
    {
        "id": "haddaway-2016",
        "title": "Haddaway et al. — environmental systematic review methodology",
        "url": "https://doi.org/10.1186/s13750-016-0059-4",
        "kind": "guideline",
    },
]

LIMITATIONS: List[str] = [
    "这是可审计的检索草稿，不是经过系统化验证的受控词表；所有词条 status=editorial_suggestion、confidence=low。",
    "未逐条对照 MeSH / AGROVOC / IUCN 词表；authoritative_vocabulary 类目本轮为空。",
    "未在 Web of Science 实测命中数；请用 3–5 篇已知相关文献和 WoS 命中数人工复核。",
    "WC= 是 Clarivate 的 Web of Science 学科分类范围限制，不是主题词；默认不加入检索式，需用户显式开启。",
    "TS= 检索标题 / 摘要 / 作者关键词等 WoS 主题字段，不等于全文检索。",
]

VOCABULARY_MODULES: List[Dict[str, str]] = [
    {"id": "species", "label": "物种", "label_en": "species"},
    {"id": "habitat", "label": "生境", "label_en": "habitat"},
    {"id": "connectivity", "label": "连通性", "label_en": "connectivity"},
    {"id": "scale", "label": "尺度", "label_en": "scale"},
    {"id": "method", "label": "方法", "label_en": "method"},
    {"id": "outcome_exposure", "label": "结局 / 暴露", "label_en": "outcome / exposure"},
]

# Candidate vocabulary (ALL editorial_suggestion in this build; see TERM_STATUS).
VOCABULARY: Dict[str, List[str]] = {
    "species": [
        "bird*", "avian", "songbird*", "waterbird*", "raptor*", "bird species",
        "wildlife", "bird communit*",
    ],
    "habitat": [
        "urban green space*", "green infrastructure", "park*", "green roof*",
        "forest*", "wetland*", "riparian", "hedgerow*", "habitat patch*", "corridor*",
    ],
    "connectivity": [
        "connectivity", "functional connectivity", "structural connectivity",
        "landscape connectivity", "permeability", "stepping stone*", "dispersal",
    ],
    "scale": [
        "landscape scale", "city scale", "regional", "local", "multi-scale",
    ],
    "method": [
        "graph theory", "circuit theory", "least-cost path", "telemetry",
        "occupancy model*", "citizen science", "point count*", "transect*",
    ],
    "outcome_exposure": [
        "species richness", "species diversity", "biodiversity", "abundance",
        "community composition", "functional diversity", "occupancy",
        "extinction risk", "population trend*", "reproductive success",
    ],
}

# Term status defaults for this build.
TERM_STATUS = "editorial_suggestion"
TERM_CONFIDENCE = "low"

# Web of Science subject categories (WC=). Optional scope limit — NEVER merged
# into the TS= topic query by default.
WC_CATEGORIES: List[str] = [
    "Ecology",
    "Environmental Sciences",
    "Biodiversity Conservation",
    "Ornithology",
    "Urban Studies",
]

# Query templates: one concept group per slot -> TS=((A OR B) AND (C OR D) AND ...).
TEMPLATES: List[Dict[str, Any]] = [
    {
        "id": "connectivity-habitat",
        "label": "species x habitat x connectivity x method",
        "slots": ["species", "habitat", "connectivity", "method"],
        "groups": [
            ['"bird*"', '"avian"', '"bird species"'],
            ['"urban green space*"', '"green infrastructure"', '"park*"'],
            ['"connectivity"', '"functional connectivity"', '"corridor*"'],
            ['"graph theory"', '"least-cost path"', '"telemetry"'],
        ],
    },
    {
        "id": "scale-gradient",
        "label": "species x habitat x scale",
        "slots": ["species", "habitat", "scale"],
        "groups": [
            ['"bird*"', '"avian"', '"bird communit*"'],
            ['"urban green space*"', '"green roof*"', '"wetland*"'],
            ['"landscape scale"', '"city scale"', '"multi-scale"'],
        ],
    },
]

# Official Clarivate syntax notes (NOT vocabulary terms; see TERM_STATUS_LEGEND).
OFFICIAL_SYNTAX_RULES: List[Dict[str, str]] = [
    {"token": "TS=(", "status": "official_syntax",
     "note": "Topic search field (title / abstract / author keywords in WoS Core Collection); the main query."},
    {"token": "WC=(", "status": "official_syntax",
     "note": "Web of Science Categories — a subject-area scope limit, NOT a topic term. Optional and off by default."},
    {"token": "AND / OR / NOT", "status": "official_syntax", "note": "Boolean operators."},
    {"token": "*", "status": "official_syntax", "note": "Truncation, e.g. bird*."},
    {"token": "\"...\"", "status": "official_syntax", "note": "Exact phrase search; disables stemming for the quoted phrase."},
    {"token": "NEAR/n", "status": "official_syntax", "note": "Proximity operator; always specify n."},
]

SAMPLE_QUESTION = (
    "How does the connectivity of urban green spaces affect bird diversity and "
    "community composition along urban-rural gradients?"
)


def is_enabled(preset: Optional[str]) -> bool:
    """The pack only applies when the caller explicitly turns it on."""
    return str(preset or "").strip().lower() == PRESET_ID


def wc_limit(categories: Optional[List[str]] = None) -> str:
    """WoS subject-area limit, e.g. WC=("Ecology" OR "Environmental Sciences").

    This is a scope limit, not a topic term; callers must only append it when
    the user explicitly enables it.
    """
    cats = [c for c in (WC_CATEGORIES if categories is None else categories) if str(c).strip()]
    if not cats:
        return ""
    return "WC=(" + " OR ".join('"' + str(c).replace('"', "") + '"' for c in cats) + ")"


def combined_query(ts: str, include_wc: bool = False, categories: Optional[List[str]] = None) -> str:
    """Final WoS query for copy-paste: TS=... [AND WC=(...)] (WC is opt-in)."""
    ts = str(ts or "").strip()
    if not include_wc:
        return ts
    wc = wc_limit(categories)
    return (ts + " AND " + wc) if wc else ts


def wc_syntax_check(wc: Optional[str] = None) -> Dict[str, Any]:
    """Structural check of the optional WC= scope-limit clause (not a TS query)."""
    s = str(wc_limit() if wc is None else wc).strip()
    issues: List[str] = []
    if not s:
        return {"ok": False, "issues": ["WC clause is empty."]}
    m = re.match(r"^WC\s*=\s*\((.*)\)$", s)
    if not m:
        issues.append('WC= must look like WC=("Ecology" OR "Environmental Sciences").')
    else:
        inner = m.group(1)
        if "(" in inner or ")" in inner:
            issues.append("WC= expects one flat OR list of WoS Categories without nested parentheses.")
        if inner.count('"') % 2 != 0:
            issues.append("Quotes in the WC= clause are not balanced.")
        parts = [p.strip() for p in re.split(r"\bOR\b", inner) if p.strip()]
        if not parts:
            issues.append("WC= clause has no category.")
        for p in parts:
            if not (p.startswith('"') and p.endswith('"')) and " " in p:
                issues.append("Multi-word WC categories must be quoted: " + p[:40])
    return {"ok": not issues, "issues": issues}


def check_combined_query(combined: str) -> Dict[str, Any]:
    """Validate the optional TS= AND WC= query: TS with the TS checker + WC structure."""
    from . import ts_syntax  # local import to avoid an import cycle

    s = str(combined or "").strip()
    idx = s.find(" AND WC=")
    if idx < 0:
        res = ts_syntax.check_ts_syntax(s)
        return {"ok": bool(res.get("ok")), "issues": list(res.get("issues", [])), "has_wc": False}
    ts_part = s[:idx].strip()
    wc_part = s[idx + len(" AND "):].strip()
    ts_res = ts_syntax.check_ts_syntax(ts_part)
    wc_res = wc_syntax_check(wc_part)
    issues = list(ts_res.get("issues", [])) + list(wc_res.get("issues", []))
    return {"ok": (not issues), "issues": issues, "has_wc": True}


def term_records() -> List[Dict[str, Any]]:
    """Flat, auditable list of candidate terms with module + status + confidence."""
    out: List[Dict[str, Any]] = []
    for mod in VOCABULARY_MODULES:
        for term in VOCABULARY.get(mod["id"], []):
            out.append({
                "term": term,
                "module": mod["id"],
                "status": TERM_STATUS,
                "confidence": TERM_CONFIDENCE,
            })
    return out


def query_metadata(
    ts: str,
    preset_enabled: bool,
    wc_enabled: bool = False,
) -> Dict[str, Any]:
    """Provenance metadata for a generated query (safe to store/export)."""
    wc = wc_limit() if (preset_enabled and wc_enabled) else ""
    ts = str(ts or "").strip()
    return {
        "database": "Web of Science",
        "collection": "Web of Science Core Collection",
        "query": ts,
        "wc_limit": wc,
        "wc_enabled": bool(preset_enabled and wc_enabled),
        "preset_version": PRESET_VERSION if preset_enabled else None,
        "sources": [
            {"id": s["id"], "title": s["title"], "url": s["url"], "kind": s["kind"]}
            for s in (SOURCES if preset_enabled else [])
        ],
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "limitations": list(LIMITATIONS) if preset_enabled else [
            "未启用生态学预设；这是一条通用的 TS= 主题检索式。",
        ],
        "broad_query": ts,
        "limited_query": (ts + " AND " + wc) if wc else "",
    }


def public_info() -> Dict[str, Any]:
    """Metadata for the frontend toggle (safe, deterministic)."""
    return {
        "id": PRESET_ID,
        "label": "Ecology Preset Pack",
        "label_zh": "生态学预设包（可选）",
        "description": (
            "Optional ecology search draft: candidate vocabulary (species / habitat / connectivity / "
            "scale / method / outcome-exposure), TS= templates, and an optional, explicitly enabled "
            "WoS WC= scope limit. Not a validated controlled vocabulary. Off by default."
        ),
        "default_enabled": False,
        "version": PRESET_VERSION,
        "last_reviewed": LAST_REVIEWED,
        "sources": SOURCES,
        "term_status_legend": TERM_STATUS_LEGEND,
        "terms": term_records(),
        "vocabulary_modules": VOCABULARY_MODULES,
        "vocabulary": VOCABULARY,
        "wc_categories": WC_CATEGORIES,
        "wc_limit": wc_limit(),
        "wc_default": False,
        "templates": [
            {
                "id": t["id"],
                "label": t["label"],
                "slots": t["slots"],
                "status": TERM_STATUS,
                "ts": "TS=("
                + " AND ".join("(" + " OR ".join(g) + ")" for g in t["groups"])
                + ")",
            }
            for t in TEMPLATES
        ],
        "syntax_rules": OFFICIAL_SYNTAX_RULES,
        "limitations": LIMITATIONS,
        "validation_note": (
            "候选词未经系统化词表验证。请用 3–5 篇已知相关文献与 WoS 命中数人工复核；"
            "WC= 是范围限制、不是主题词，默认不加入检索式。"
        ),
        "sample_question": SAMPLE_QUESTION,
    }


def vocabulary_terms() -> List[str]:
    """Flat list of candidate terms (without wildcards/quotes)."""
    out: List[str] = []
    for terms in VOCABULARY.values():
        for term in terms:
            cleaned = term.strip('"').replace("*", "").strip().lower()
            if cleaned and cleaned not in out:
                out.append(cleaned)
    return out
