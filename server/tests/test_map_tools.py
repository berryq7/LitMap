"""Phase 2B-2-1 tests: deterministic map tools and DOI / receipt verification."""

from server import map_tools as M


def rec(rec_id, title, doi="", keywords="", year=2020, journal="J", abstract=""):
    return {
        "rec_id": rec_id, "title": title, "abstract": abstract, "year": year, "journal": journal,
        "doi": doi, "author_keywords": keywords, "final_decision": "Include", "arbitration_reason": "",
    }


RECORDS = [
    rec("R001", "Urban green space connectivity and birds", "10.1/a", "urban ecology; connectivity; birds", 2021, "Ecology Letters",
        "Higher patch connectivity supports higher native bird diversity in cities."),
    rec("R002", "Riparian forest fragmentation and avian communities", "https://doi.org/10.1/B", "riparian forest; fragmentation; birds; corridors", 2019, "Biological Conservation",
        "Isolation was a strong predictor of specialist bird loss."),
    rec("R003", "Connectivity metrics for park networks", "10.1/c", "connectivity; urban parks; graph theory", 2022, "Landscape and Urban Planning",
        "We review graph-theoretic approaches to quantify park connectivity."),
    rec("R004", "Green roofs as stepping stones", "10.1/d", "green roofs; connectivity; birds; stepping stones", None, "", "Roof connectivity predicted stopover duration."),
]


def test_split_keywords_normalizes_and_dedupes():
    assert M.split_keywords("Urban Ecology; connectivity；BIRDS; ; birds") == ["urban ecology", "connectivity", "birds"]
    assert M.split_keywords("") == []


def test_keyword_frequency_and_matrix_exact():
    freq = M.keyword_frequency(RECORDS)
    top = {f["keyword"]: f["count"] for f in freq}
    assert top == {
        "birds": 3, "connectivity": 3, "urban ecology": 1, "urban parks": 1, "graph theory": 1,
        "riparian forest": 1, "fragmentation": 1, "corridors": 1, "green roofs": 1, "stepping stones": 1,
    }
    # ties sort alphabetically
    assert [f["keyword"] for f in freq[:3]] == ["birds", "connectivity", "corridors"]
    kws = M.select_matrix_keywords(freq)
    assert kws == sorted(kws)
    m = M.cooccurrence_matrix(RECORDS, kws)
    idx = {k: i for i, k in enumerate(kws)}
    assert m[idx["birds"]][idx["birds"]] == 3
    assert m[idx["birds"]][idx["connectivity"]] == 2  # R001 + R004
    assert m[idx["connectivity"]][idx["birds"]] == 2
    assert m[idx["corridors"]][idx["birds"]] == 1
    assert m[idx["graph theory"]][idx["urban parks"]] == 1
    assert m[idx["graph theory"]][idx["birds"]] == 0


def test_select_matrix_keywords_caps_to_top_n_alphabetically():
    freq = [{"keyword": f"k{i:02d}", "count": 100 - i} for i in range(50)]
    picked = M.select_matrix_keywords(freq, max_keywords=5)
    assert picked == sorted([f["keyword"] for f in freq[:5]]) and len(picked) == 5


def test_clustering_is_deterministic_and_groups_related_terms():
    kws = ["birds", "connectivity", "corridors", "graph theory"]
    m = [
        [3, 2, 1, 0],
        [2, 3, 1, 1],
        [1, 1, 1, 0],
        [0, 1, 0, 1],
    ]
    a = M.cluster_keywords(kws, m, threshold=0.6)
    b = M.cluster_keywords(kws, m, threshold=0.6)
    assert a == b
    assert len(a) == 3  # birds+connectivity merge (sim 2/4), corridors and graph theory stay apart
    # a looser threshold pulls corridors into the birds/connectivity cluster
    assert len(M.cluster_keywords(kws, m, threshold=0.85)) == 2
    merged = [c for c in a if c["size"] == 2][0]
    assert merged["keywords"] == ["birds", "connectivity"]
    assert all(c["id"] == "C" + str(i + 1) for i, c in enumerate(a))
    assert [c["size"] for c in a] == sorted([c["size"] for c in a], reverse=True)

    # a stricter threshold merges nothing
    assert len(M.cluster_keywords(kws, m, threshold=0.1)) == 4
    # max_clusters limits the number of merges
    assert len(M.cluster_keywords(kws, m, threshold=0.99, max_clusters=2)) == 2


def test_clustering_handles_empty_and_singleton():
    assert M.cluster_keywords([], []) == []
    single = M.cluster_keywords(["bird"], [[1]])
    assert single == [{"keywords": ["bird"], "size": 1, "id": "C1"}]


def test_centrality_degree_and_betweenness():
    kws = ["a", "b", "c"]
    m = [
        [2, 1, 1],
        [1, 2, 0],
        [1, 0, 1],
    ]
    rows = M.centrality(kws, m)
    by = {r["keyword"]: r for r in rows}
    assert by["a"]["degree"] == 2 and by["a"]["degree_norm"] == 1.0
    assert by["b"]["degree"] == 1 and by["c"]["degree"] == 1
    # a lies on the only path between b and c
    assert by["a"]["betweenness"] == 1.0
    assert by["b"]["betweenness"] == 0.0
    assert rows[0]["keyword"] == "a" and rows[0]["rank"] == 1
    assert M.centrality([], []) == []


def test_year_and_journal_distributions():
    years = M.year_distribution(RECORDS)
    assert years == [{"year": "2019", "count": 1}, {"year": "2021", "count": 1}, {"year": "2022", "count": 1}, {"year": "Unknown", "count": 1}]
    journals = M.journal_distribution(RECORDS, top=2)
    assert journals[0] == {"journal": "Biological Conservation", "count": 1}
    assert journals[-1]["journal"] == "Other" and journals[-1]["count"] == 2
    assert M.journal_distribution([rec("R1", "t", journal="")]) == [{"journal": "Unknown", "count": 1}]


def test_verify_doi_accepts_and_rejects():
    ok = M.verify_doi(RECORDS, "https://doi.org/10.1/A", title="Urban green space connectivity and birds", record_id="R001")
    assert ok["ok"] is True and ok["rec_id"] == "R001"
    assert M.verify_doi(RECORDS, "10.1/B")["ok"] is True  # case/prefix normalization
    assert M.verify_doi(RECORDS, "10.9/zzz") == {"ok": False, "reason": "doi_not_in_included_set", "rec_id": "", "doi": "10.9/zzz"}
    assert M.verify_doi(RECORDS, "")["reason"] == "missing_doi"
    assert M.verify_doi(RECORDS, "10.1/a", record_id="R002")["reason"] == "record_id_mismatch"
    assert M.verify_doi(RECORDS, "10.1/a", title="A different paper")["reason"] == "title_mismatch"


def test_verify_receipt_integrity():
    good = {"record_id": "R001", "doi": "10.1/a", "quote": "higher patch connectivity supports higher native bird diversity"}
    res = M.verify_receipt(RECORDS, good)
    assert res["ok"] is True and res["record_id"] == "R001"
    # whitespace / case tolerant
    assert M.verify_receipt(RECORDS, dict(good, quote="HIGHER  patch connectivity   supports"))["ok"] is True
    # quote from another record is not verbatim for this one
    assert M.verify_receipt(RECORDS, dict(good, quote="Isolation was a strong predictor of specialist bird loss."))["reason"] == "quote_not_verbatim"
    # hallucinated id / doi / short quote
    assert M.verify_receipt(RECORDS, dict(good, record_id="R999"))["reason"] == "record_not_in_included_set"
    assert M.verify_receipt(RECORDS, dict(good, doi="10.1/c"))["reason"] == "record_id_mismatch"
    assert M.verify_receipt(RECORDS, dict(good, quote="bird"))["reason"] == "quote_too_short"
    assert M.verify_receipt(RECORDS, {"record_id": "R004", "doi": "10.1/d", "quote": "Roof connectivity predicted stopover"})["ok"] is True


def test_verify_receipt_tolerates_punctuation_style_only():
    quote = "Higher patch connectivity, supports higher native bird diversity in cities."
    assert M.verify_receipt(RECORDS, {"record_id": "R001", "doi": "10.1/a", "quote": quote})["ok"] is True
    changed = "Higher patch connectivity supports higher native bird richness in cities."
    assert M.verify_receipt(RECORDS, {"record_id": "R001", "doi": "10.1/a", "quote": changed})["reason"] == "quote_not_verbatim"


def test_build_map_shape_and_counts():
    data = M.build_map(RECORDS)
    assert data["included_count"] == 4
    assert set(data.keys()) >= {"included_count", "keyword_frequency", "cooccurrence", "clusters", "centrality", "years", "journals", "nodes"}
    assert len(data["cooccurrence"]["keywords"]) == len(data["cooccurrence"]["matrix"])
    assert all(len(row) == len(data["cooccurrence"]["matrix"]) for row in data["cooccurrence"]["matrix"])
    assert data["nodes"][0]["keyword"] == "birds" and data["nodes"][0]["count"] == 3
    assert sum(c["size"] for c in data["clusters"]) == len(data["cooccurrence"]["keywords"])
    assert M.build_map(RECORDS) == data  # fully deterministic
    empty = M.build_map([])
    assert empty["included_count"] == 0 and empty["clusters"] == [] and empty["years"] == []
