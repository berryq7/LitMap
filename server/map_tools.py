"""Deterministic literature-map tools (Phase 2B-2-1).

Pure Python (stdlib only) analysis of the FIXED final included set:
author-keyword frequency, co-occurrence matrix, agglomerative clustering,
degree / betweenness centrality, year and journal distributions, plus DOI and
quote-receipt verification. All math and verification live here - never in the
LLM.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from . import parsing

MIN_QUOTE_LEN = 12
MAX_MATRIX_KEYWORDS = 40


# --------------------------------------------------------------------------- #
# Keywords and distributions
# --------------------------------------------------------------------------- #


def split_keywords(text: Any) -> List[str]:
    """Split an author_keywords string ('a; b; c') into clean lowercase terms."""
    out: List[str] = []
    for raw in re.split(r"[;；]", str(text or "")):
        kw = re.sub(r"\s+", " ", raw).strip().lower()
        if kw and kw not in out:
            out.append(kw)
    return out


def keyword_frequency(records: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """[{keyword, count}] sorted by count desc then keyword."""
    counts: Counter = Counter()
    for r in records:
        for kw in split_keywords(r.get("author_keywords")):
            counts[kw] += 1
    return [{"keyword": k, "count": c} for k, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


def year_distribution(records: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """[{year, count}] ascending; missing years grouped as 'Unknown' last."""
    counts: Counter = Counter()
    for r in records:
        y = r.get("year")
        try:
            key = str(int(y)) if y not in (None, "") else "Unknown"
        except (TypeError, ValueError):
            key = "Unknown"
        counts[key] += 1
    known = sorted([k for k in counts if k != "Unknown"], key=lambda s: int(s))
    out = [{"year": k, "count": counts[k]} for k in known]
    if "Unknown" in counts:
        out.append({"year": "Unknown", "count": counts["Unknown"]})
    return out


def journal_distribution(records: Sequence[Dict[str, Any]], top: int = 10) -> List[Dict[str, Any]]:
    """[{journal, count}] top journals by count, remaining aggregated as 'Other'."""
    counts: Counter = Counter()
    for r in records:
        j = re.sub(r"\s+", " ", str(r.get("journal") or "")).strip() or "Unknown"
        counts[j] += 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    head = [{"journal": k, "count": c} for k, c in ranked[:top]]
    rest = sum(c for _, c in ranked[top:])
    if rest:
        head.append({"journal": "Other", "count": rest})
    return head


# --------------------------------------------------------------------------- #
# Co-occurrence, clustering, centrality
# --------------------------------------------------------------------------- #


def select_matrix_keywords(freq: Sequence[Dict[str, Any]], max_keywords: int = MAX_MATRIX_KEYWORDS) -> List[str]:
    """Top keywords by count, returned in alphabetical order for a stable matrix."""
    top = [f["keyword"] for f in freq[:max_keywords]]
    return sorted(top)


def cooccurrence_matrix(records: Sequence[Dict[str, Any]], keywords: Sequence[str]) -> List[List[int]]:
    """Symmetric matrix: cell [i][j] = number of records containing both keywords."""
    index = {k: i for i, k in enumerate(keywords)}
    n = len(keywords)
    matrix = [[0] * n for _ in range(n)]
    for r in records:
        present = [index[k] for k in split_keywords(r.get("author_keywords")) if k in index]
        for i in present:
            for j in present:
                matrix[i][j] += 1
    return matrix


def _jaccard_distance(m: List[List[int]], i: int, j: int) -> float:
    both = m[i][j]
    union = m[i][i] + m[j][j] - both
    if union <= 0:
        return 1.0
    return 1.0 - (both / union)


def cluster_keywords(
    keywords: Sequence[str],
    matrix: List[List[int]],
    threshold: float = 0.85,
    max_clusters: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Deterministic agglomerative clustering (average linkage, Jaccard distance).

    Repeatedly merges the two clusters with the smallest average pairwise
    distance; ties break on the lower cluster indices. Merging stops when the
    best average distance exceeds `threshold` (or max_clusters is reached).
    """
    n = len(keywords)
    if n == 0:
        return []
    dist = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            d = _jaccard_distance(matrix, i, j)
            dist[i][j] = dist[j][i] = d

    clusters: List[List[int]] = [[i] for i in range(n)]

    def avg_distance(a: List[int], b: List[int]) -> float:
        total = 0.0
        for i in a:
            for j in b:
                total += dist[i][j]
        return total / (len(a) * len(b))

    while len(clusters) > 1:
        if max_clusters is not None and len(clusters) <= max_clusters:
            break
        best: Optional[Tuple[float, int, int]] = None
        for a in range(len(clusters)):
            for b in range(a + 1, len(clusters)):
                d = avg_distance(clusters[a], clusters[b])
                if best is None or d < best[0] or (d == best[0] and (a, b) < (best[1], best[2])):
                    best = (d, a, b)
        if best is None or best[0] > threshold:
            break
        _, a, b = best
        clusters[a] = clusters[a] + clusters[b]
        clusters.pop(b)

    out = []
    for members in sorted(clusters, key=lambda c: (-len(c), min(keywords[i] for i in c))):
        out.append({"keywords": sorted(keywords[i] for i in members), "size": len(members)})
    out.sort(key=lambda c: (-c["size"], c["keywords"][0]))
    for idx, c in enumerate(out, start=1):
        c["id"] = "C" + str(idx)
    return out


def centrality(keywords: Sequence[str], matrix: List[List[int]]) -> List[Dict[str, Any]]:
    """Weighted degree + Brandes betweenness (unweighted graph of co-occurrence > 0)."""
    n = len(keywords)
    if n == 0:
        return []
    degree = [sum(matrix[i][j] for j in range(n) if j != i) for i in range(n)]
    denom = n - 1
    # adjacency (unweighted) for betweenness
    adj: List[List[int]] = [[j for j in range(n) if j != i and matrix[i][j] > 0] for i in range(n)]
    bc = [0.0] * n
    for s in range(n):
        stack: List[int] = []
        preds: List[List[int]] = [[] for _ in range(n)]
        sigma = [0.0] * n
        sigma[s] = 1.0
        dist = [-1] * n
        dist[s] = 0
        queue: List[int] = [s]
        qi = 0
        while qi < len(queue):
            v = queue[qi]
            qi += 1
            stack.append(v)
            for w in adj[v]:
                if dist[w] < 0:
                    dist[w] = dist[v] + 1
                    queue.append(w)
                if dist[w] == dist[v] + 1:
                    sigma[w] += sigma[v]
                    preds[w].append(v)
        delta = [0.0] * n
        while stack:
            w = stack.pop()
            for v in preds[w]:
                if sigma[w]:
                    delta[v] += (sigma[v] / sigma[w]) * (1.0 + delta[w])
            if w != s:
                bc[w] += delta[w]
    # each undirected pair is counted twice
    bc = [b / 2.0 for b in bc]
    rows = [
        {
            "keyword": keywords[i],
            "degree": degree[i],
            "degree_norm": round(degree[i] / denom, 6) if denom > 0 else 0.0,
            "betweenness": round(bc[i], 6),
        }
        for i in range(n)
    ]
    rows.sort(key=lambda r: (-r["degree"], -r["betweenness"], r["keyword"]))
    for idx, r in enumerate(rows, start=1):
        r["rank"] = idx
    return rows


# --------------------------------------------------------------------------- #
# DOI + quote receipt verification
# --------------------------------------------------------------------------- #


def _record_index(records: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    return {str(r.get("rec_id") or ""): r for r in records}


def verify_doi(
    records: Sequence[Dict[str, Any]],
    doi: str,
    title: Optional[str] = None,
    record_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Every candidate DOI must exist in the included set and match title / id."""
    want = parsing.normalize_doi(doi)
    if not want:
        return {"ok": False, "reason": "missing_doi", "rec_id": "", "doi": ""}
    matches = [r for r in records if parsing.normalize_doi(r.get("doi")) == want]
    if not matches:
        return {"ok": False, "reason": "doi_not_in_included_set", "rec_id": "", "doi": want}
    rec = matches[0]
    if record_id and str(record_id) != str(rec.get("rec_id")):
        return {"ok": False, "reason": "record_id_mismatch", "rec_id": rec.get("rec_id", ""), "doi": want}
    if title is not None and str(title).strip():
        if parsing.normalize_title(title) != parsing.normalize_title(rec.get("title")):
            return {"ok": False, "reason": "title_mismatch", "rec_id": rec.get("rec_id", ""), "doi": want}
    return {"ok": True, "reason": "", "rec_id": rec.get("rec_id", ""), "doi": want}


def _norm_text(text: Any) -> str:
    s = str(text or "")
    # typographic punctuation / ligatures / odd spaces that LLM quotes often normalise differently
    for a, b in (("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'), ("\u201d", '"'),
                 ("\u2013", "-"), ("\u2014", "-"), ("\u2212", "-"),
                 ("\ufb01", "fi"), ("\ufb02", "fl"),
                 ("\u00a0", " "), ("\u2009", " "), ("\u200b", "")):
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip().lower()


def verify_receipt(records: Sequence[Dict[str, Any]], receipt: Dict[str, Any]) -> Dict[str, Any]:
    """A receipt needs a real included record + matching DOI + a verbatim quote."""
    rec_id = str(receipt.get("record_id") or receipt.get("rec_id") or "").strip()
    doi = str(receipt.get("doi") or "").strip()
    quote = str(receipt.get("quote") or "").strip()
    index = _record_index(records)
    if rec_id not in index:
        return {"ok": False, "reason": "record_not_in_included_set", "record_id": rec_id, "doi": doi}
    rec = index[rec_id]
    doi_check = verify_doi(records, doi, title=None, record_id=rec_id)
    if not doi_check["ok"]:
        return {"ok": False, "reason": doi_check["reason"], "record_id": rec_id, "doi": doi}
    haystack = _norm_text(" ".join([str(rec.get("title") or ""), str(rec.get("abstract") or ""), str(rec.get("author_keywords") or "")]))
    norm_quote = _norm_text(quote)
    if len(norm_quote) < MIN_QUOTE_LEN:
        return {"ok": False, "reason": "quote_too_short", "record_id": rec_id, "doi": doi}
    if norm_quote not in haystack:
        # punctuation / spacing style differs (commas, quotes, dashes...) → still accept if the words match
        loose_quote = re.sub(r"[\W_]+", "", norm_quote)
        loose_hay = re.sub(r"[\W_]+", "", haystack)
        if len(loose_quote) < MIN_QUOTE_LEN or loose_quote not in loose_hay:
            return {"ok": False, "reason": "quote_not_verbatim", "record_id": rec_id, "doi": doi}
    return {"ok": True, "reason": "", "record_id": rec_id, "doi": doi, "quote": quote}


# --------------------------------------------------------------------------- #
# Full deterministic map
# --------------------------------------------------------------------------- #


def build_map(records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute every deterministic map artifact from the final included set."""
    freq = keyword_frequency(records)
    keywords = select_matrix_keywords(freq)
    matrix = cooccurrence_matrix(records, keywords)
    clusters = cluster_keywords(keywords, matrix)
    cent = centrality(keywords, matrix)
    # annotate cluster ids / degree on the frequency list for the frontend
    cluster_of = {}
    for c in clusters:
        for kw in c["keywords"]:
            cluster_of[kw] = c["id"]
    deg_of = {r["keyword"]: r["degree"] for r in cent}
    nodes = []
    for f in freq:
        if f["keyword"] in cluster_of:
            nodes.append({"keyword": f["keyword"], "count": f["count"], "cluster": cluster_of[f["keyword"]], "degree": deg_of.get(f["keyword"], 0)})
    for f in freq:
        if f["keyword"] not in cluster_of:
            nodes.append({"keyword": f["keyword"], "count": f["count"], "cluster": "", "degree": 0})
    return {
        "included_count": len(records),
        "keyword_frequency": freq,
        "cooccurrence": {"keywords": keywords, "matrix": matrix},
        "clusters": clusters,
        "centrality": cent,
        "years": year_distribution(records),
        "journals": journal_distribution(records),
        "nodes": nodes,
    }
