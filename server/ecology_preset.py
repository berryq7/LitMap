"""Optional Ecology Preset Pack (Phase 2B-1-3).

An opt-in toggle (OFF by default) that gives the Research-Strategy Agent an
ecology controlled vocabulary, WoS WC= subject-limit templates and a bird
connectivity sample question. Nothing here is forced on other domains: when the
toggle is off the agent runs the same generic pipeline as any other topic.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

PRESET_ID = "ecology"

# Controlled vocabulary grouped by the "species x habitat x scale x method" slots.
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
}

# Web of Science subject categories (WC=) commonly used for ecology projects.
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

SAMPLE_QUESTION = (
    "How does the connectivity of urban green spaces affect bird diversity and "
    "community composition along urban-rural gradients?"
)


def is_enabled(preset: Optional[str]) -> bool:
    """The pack only applies when the caller explicitly turns it on."""
    return str(preset or "").strip().lower() == PRESET_ID


def wc_limit(categories: Optional[List[str]] = None) -> str:
    """WoS subject-area limit, e.g. WC=("Ecology" OR "Environmental Sciences")."""
    cats = [c for c in (WC_CATEGORIES if categories is None else categories) if str(c).strip()]
    if not cats:
        return ""
    return "WC=(" + " OR ".join('"' + str(c).replace('"', "") + '"' for c in cats) + ")"


def combined_query(ts: str, include_wc: bool = True, categories: Optional[List[str]] = None) -> str:
    """Final WoS query for copy-paste: TS=... [AND WC=(...)]."""
    ts = str(ts or "").strip()
    if not include_wc:
        return ts
    wc = wc_limit(categories)
    return (ts + " AND " + wc) if wc else ts


def public_info() -> Dict[str, Any]:
    """Metadata for the frontend toggle (safe, deterministic)."""
    return {
        "id": PRESET_ID,
        "label": "Ecology Preset Pack",
        "label_zh": "生态学预设包（可选）",
        "description": (
            "Optional ecology vocabulary, WoS WC= subject limit, species x habitat x scale x method "
            "templates and a bird-connectivity sample. Off by default; never applied to other domains."
        ),
        "default_enabled": False,
        "vocabulary": VOCABULARY,
        "wc_categories": WC_CATEGORIES,
        "wc_limit": wc_limit(),
        "templates": [
            {
                "id": t["id"],
                "label": t["label"],
                "slots": t["slots"],
                "ts": "TS=("
                + " AND ".join("(" + " OR ".join(g) + ")" for g in t["groups"])
                + ")",
            }
            for t in TEMPLATES
        ],
        "sample_question": SAMPLE_QUESTION,
    }


def vocabulary_terms() -> List[str]:
    """Flat list of controlled-vocabulary terms (without wildcards/quotes)."""
    out: List[str] = []
    for terms in VOCABULARY.values():
        for term in terms:
            cleaned = term.strip('"').replace("*", "").strip().lower()
            if cleaned and cleaned not in out:
                out.append(cleaned)
    return out
