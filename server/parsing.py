"""Python port of the WoS / CSV parsing logic in web/js/core.js.

Semantics (normalization, deduplication, record ids, pool fingerprint) are kept
identical to core.js so backend and offline frontend produce the same pool for
the same file. Parity is verified in server/tests/test_parity.py.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

FIELD_ALIASES = {
    "title": ["Title", "TI", "Article Title", "文献标题"],
    "year": ["Year", "PY", "Publication Year", "出版年"],
    "journal": ["Journal", "SO", "Source", "期刊"],
    "doi": ["DOI", "DI", "Digital Object Identifier"],
    "abstract": ["Abstract", "AB", "摘要"],
    "author_keywords": ["Author Keywords", "DE", "Keywords", "作者关键词"],
    "authors": ["Authors", "AU", "作者"],
    "doc_type": ["Document Type", "DT"],
}

CITATION_REPORT_RE = re.compile(
    r"Citation Report|Times Cited|Average per Item|Sum of the Times Cited", re.IGNORECASE
)
WOS_TAG_RE = re.compile(r"^[A-Z0-9]{2} ")
YEAR_RE = re.compile(r"^\d{4}$")

CITATION_REPORT_ERROR = (
    "This looks like a WoS Citation Report, not a record export. "
    "Export 'Plain Text, Full Record' instead."
)
RIS_ERROR = (
    "RIS is not supported yet. In Web of Science, choose 'Plain Text, Full Record' (.txt) "
    "— it has the most fields — or export CSV."
)
NO_RECORDS_ERROR = "No records found. Check the file format (WoS .txt or CSV)."


def normalize_doi(s) -> str:
    out = str(s or "").lower().strip()
    out = re.sub(r"^https?://(dx\.)?doi\.org/", "", out)
    out = re.sub(r"^doi:\s*", "", out)
    out = re.sub(r"\s+", "", out)
    return out


def normalize_title(s) -> str:
    out = str(s or "").lower()
    out = re.sub(r"[^a-z0-9 ]", " ", out)
    out = re.sub(r"\s+", " ", out)
    return out.strip()


def fnv1a(s: str) -> str:
    """32-bit FNV-1a over UTF-16 code units (matches JavaScript charCodeAt)."""
    h = 0x811C9DC5
    data = str(s).encode("utf-16-le")
    for i in range(0, len(data), 2):
        unit = data[i] | (data[i + 1] << 8)
        h ^= unit
        h = (h * 0x01000193) & 0xFFFFFFFF
    return format(h, "08x")


def record_fingerprint(record: dict) -> str:
    return normalize_doi(record.get("doi", "")) + "|" + normalize_title(record.get("title", ""))


def pool_fingerprint(records: List[dict]) -> str:
    key = "\n".join(sorted(record_fingerprint(r) for r in records))
    return fnv1a(key) + "-" + str(len(records))


def parse_wos_text(text) -> List[dict]:
    lines = str(text or "").replace("\r", "").split("\n")
    raw: List[dict] = []
    cur: Optional[dict] = None
    tag: Optional[str] = None

    for line in lines:
        if line.startswith("FN ") or line.startswith("VR ") or line == "":
            continue
        if line.startswith("ER"):
            if cur is not None:
                raw.append(cur)
            cur = None
            tag = None
            continue
        if line.startswith("EF"):
            break
        if len(line) >= 3 and line[0] == " " and line[1] == " " and line[2] == " ":
            if cur is not None and tag:
                cur[tag] = cur.get(tag, "") + " " + line[3:].strip()
        elif WOS_TAG_RE.match(line):
            tag = line[0:2]
            val = line[3:].strip()
            if tag == "PT":
                cur = {}
            if cur is not None:
                cur[tag] = (cur[tag] + " " + val) if cur.get(tag) else val

    out: List[dict] = []
    for r in raw:
        py = r.get("PY", "")
        out.append(
            {
                "title": r.get("TI", ""),
                "year": int(py) if YEAR_RE.match(py or "") else None,
                "journal": r.get("SO", ""),
                "doi": normalize_doi(r.get("DI", "")),
                "doc_type": r.get("DT", ""),
                "authors": r.get("AU", ""),
                "abstract": r.get("AB", ""),
                "author_keywords": r.get("DE", ""),
                "keywords_plus": r.get("ID", ""),
                "addresses": r.get("C1", ""),
            }
        )
    return out


def parse_csv(text) -> List[dict]:
    rows: List[List[str]] = []
    row: List[str] = []
    cell = ""
    quoted = False
    s = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    i = 0
    while i < len(s):
        ch = s[i]
        if quoted:
            if ch == '"' and i + 1 < len(s) and s[i + 1] == '"':
                cell += '"'
                i += 2
                continue
            if ch == '"':
                quoted = False
            else:
                cell += ch
        elif ch == '"':
            quoted = True
        elif ch == ",":
            row.append(cell)
            cell = ""
        elif ch == "\n":
            row.append(cell)
            rows.append(row)
            row = []
            cell = ""
        else:
            cell += ch
        i += 1
    if cell != "" or row:
        row.append(cell)
        rows.append(row)
    if not rows:
        return []
    head = []
    for h in rows[0]:
        h = h.strip()
        if h.startswith("﻿"):
            h = h[1:]
        head.append(h)
    out: List[dict] = []
    for r in rows[1:]:
        if not any((c or "").strip() != "" for c in r):
            continue
        o: Dict[str, str] = {}
        for idx, h in enumerate(head):
            o[h] = (r[idx] if idx < len(r) else "").strip()
        out.append(o)
    return out


def normalize_row(o: dict) -> dict:
    out: Dict[str, object] = {}
    for field, aliases in FIELD_ALIASES.items():
        out[field] = ""
        for a in aliases:
            if o.get(a) is not None and o.get(a) != "":
                out[field] = str(o[a])
                break
    year_str = str(out["year"]).strip()
    out["year"] = int(year_str) if YEAR_RE.match(year_str) else None
    out["doi"] = normalize_doi(out["doi"])
    return out


def is_citation_report(text) -> bool:
    return bool(CITATION_REPORT_RE.search(str(text or "")[:4000]))


def dedupe(records: List[dict]) -> Dict[str, object]:
    seen = set()
    unique: List[dict] = []
    duplicates = 0
    for r in records:
        d = normalize_doi(r.get("doi", ""))
        t = normalize_title(r.get("title", ""))
        key = d or (t if len(t) > 15 else "")
        if key and key in seen:
            duplicates += 1
            continue
        if key:
            seen.add(key)
        unique.append(r)
    return {"unique": unique, "duplicates": duplicates}


def import_file(name: str, text: str) -> dict:
    """Parse and deduplicate a WoS .txt or CSV file, mirroring core.importFile."""
    lower = str(name or "").lower()
    if is_citation_report(text):
        return {"error": CITATION_REPORT_ERROR}
    if lower.endswith(".ris"):
        return {"error": RIS_ERROR}
    if lower.endswith(".txt"):
        raw = parse_wos_text(text)
        fmt = "WoS Plain Text"
    else:
        raw = [normalize_row(r) for r in parse_csv(text)]
        fmt = "CSV"

    parsed = [r for r in raw if r.get("title") or r.get("doi")]
    if not parsed:
        return {"error": NO_RECORDS_ERROR}

    result = dedupe(parsed)
    unique = result["unique"]
    duplicates = result["duplicates"]
    numbered = []
    for idx, r in enumerate(unique):
        rec = dict(r)
        rec["rec_id"] = "R" + str(idx + 1).zfill(3)
        numbered.append(rec)
    return {
        "format": fmt,
        "records": numbered,
        "validation": {
            "rawCount": len(parsed),
            "uniqueCount": len(numbered),
            "duplicates": duplicates,
            "missingAbstract": sum(1 for r in numbered if not r.get("abstract")),
            "missingDoi": sum(1 for r in numbered if not r.get("doi")),
            "fingerprint": pool_fingerprint(numbered),
        },
    }
