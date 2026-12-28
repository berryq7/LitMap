"""Phase 2B-2-2 tests: Discovery Agent verifier, retry, metrics, endpoints."""

import json

from fastapi.testclient import TestClient

from server import discovery_agent, map_tools
from server.keyvault import Settings
from server.llm_client import LlmClient
from server.main import create_app

FAKE_KEY = "sk-test-0123456789abcdef"

RECORDS = [
    {
        "rec_id": "R001", "title": "Urban green space connectivity and birds",
        "abstract": "Higher patch connectivity supports higher native bird diversity in cities.",
        "year": 2021, "journal": "Ecology Letters", "doi": "10.1/a",
        "author_keywords": "urban ecology; connectivity; birds", "final_decision": "Include", "arbitration_reason": "",
    },
    {
        "rec_id": "R002", "title": "Riparian forest fragmentation and avian communities",
        "abstract": "Isolation was a strong predictor of specialist bird loss.",
        "year": 2019, "journal": "Biological Conservation", "doi": "10.1/b",
        "author_keywords": "riparian forest; fragmentation; birds", "final_decision": "Include", "arbitration_reason": "",
    },
    {
        "rec_id": "R003", "title": "Connectivity metrics for park networks",
        "abstract": "Few studies validate connectivity metrics against actual bird movement data.",
        "year": 2022, "journal": "Landscape and Urban Planning", "doi": "10.1/c",
        "author_keywords": "connectivity; urban parks; graph theory", "final_decision": "Include", "arbitration_reason": "",
    },
]
MAP = map_tools.build_map(RECORDS)


def good_report():
    return {
        "summary": "Included studies link connectivity to bird diversity in cities.",
        "directions": [
            {
                "title": "Validate functional connectivity against movement data",
                "gap": "Few studies validate connectivity metrics against movement data.",
                "rationale": "R003 explicitly names this gap while R001 links connectivity to diversity.",
                "suggested_query": "TS=(connectivity AND bird*)",
                "evidence": [
                    {"record_id": "R003", "doi": "10.1/c", "quote": "Few studies validate connectivity metrics against actual bird movement data."},
                    {"record_id": "R001", "doi": "10.1/a", "quote": "Higher patch connectivity supports higher native bird diversity"},
                ],
            }
        ],
    }


def hallucinated_report():
    rep = good_report()
    rep["directions"] = rep["directions"] + [
        {
            "title": "Quantum foam in cities", "gap": "Invented", "rationale": "Invented",
            "evidence": [{"record_id": "R999", "doi": "10.9/fake", "quote": "A fabricated quote that is long enough."}],
        },
        {
            "title": "Mixed direction", "gap": "Real gap", "rationale": "Partly fabricated",
            "evidence": [
                {"record_id": "R002", "doi": "10.9/fake", "quote": "Isolation was a strong predictor of specialist bird loss."},
                {"record_id": "R002", "doi": "10.1/b", "quote": "Isolation was a strong predictor of specialist bird loss."},
            ],
        },
    ]
    return rep


class ScriptedTransport:
    def __init__(self, contents):
        self.contents = list(contents)
        self.calls = []

    def __call__(self, url, headers, payload, timeout):
        self.calls.append(json.loads(json.dumps(payload)))
        content = self.contents.pop(0) if self.contents else "{}"
        return {"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 50, "completion_tokens": 40}}


def _client(db_path, contents, **kw):
    base = dict(provider="deepseek", base_url="https://example.invalid/v1", model="deepseek-chat",
                daily_call_cap=20, daily_spend_cap=5.0, rate_per_minute=20, timeout_seconds=5,
                price_in_per_1k=0.001, price_out_per_1k=0.002, api_key=FAKE_KEY)
    base.update(kw)
    transport = ScriptedTransport(contents)
    return LlmClient(Settings(**base), db_path, transport=transport), transport


# --- verifier ---------------------------------------------------------------


def test_verify_report_accepts_grounded_directions():
    res = discovery_agent.verify_report(good_report(), RECORDS)
    assert res["ok"] is True, res["issues"]
    assert len(res["directions"]) == 1
    assert len(res["directions"][0]["evidence"]) == 2
    assert res["metrics"]["proposed"] == 1 and res["metrics"]["verified"] == 1
    assert res["metrics"]["hallucination_rate_pct"] == 0.0


def test_verify_report_drops_hallucinated_doi_and_bad_receipts():
    res = discovery_agent.verify_report(hallucinated_report(), RECORDS)
    assert res["ok"] is False
    # direction with a fake record/DOI is removed entirely
    assert all(d["title"] != "Quantum foam in cities" for d in res["directions"])
    # mixed direction keeps only the verified receipt
    mixed = [d for d in res["directions"] if d["title"] == "Mixed direction"][0]
    assert [e["doi"] for e in mixed["evidence"]] == ["10.1/b"]
    m = res["metrics"]
    assert m["proposed"] == 3 and m["verified"] == 2 and m["rejected"] == 1
    assert m["verified_rate_pct"] == 66.7 and m["hallucination_rate_pct"] == 33.3
    assert m["receipts_rejected"] == 2
    assert any("doi_not_in_included_set" in i for i in res["issues"])


def test_verify_report_rejects_non_verbatim_and_mismatched_doi():
    rep = good_report()
    rep["directions"][0]["evidence"] = [
        {"record_id": "R001", "doi": "10.1/c", "quote": "Higher patch connectivity supports higher native bird diversity"},
        {"record_id": "R001", "doi": "10.1/a", "quote": "This sentence is not in the abstract at all."},
    ]
    res = discovery_agent.verify_report(rep, RECORDS)
    assert res["directions"] == []
    assert res["metrics"]["verified"] == 0 and res["metrics"]["hallucination_rate_pct"] == 100.0
    assert any("record_id_mismatch" in i for i in res["issues"])
    assert any("quote_not_verbatim" in i for i in res["issues"])


def test_verify_report_tolerates_typographic_quotes():
    recs = [dict(RECORDS[0])]
    recs[0]["abstract"] = "It\u2019s clear that higher connectivity helps birds."
    rep = good_report()
    rep["directions"][0]["evidence"] = [{"record_id": "R001", "doi": "10.1/a",
                                         "quote": "It's clear that higher connectivity helps birds."}]
    r2 = discovery_agent.verify_report(rep, recs)
    assert r2["directions"], r2["issues"]
    # sanity: the typographic normaliser really applies
    assert map_tools._norm_text("Bird\u2019s \u2014 data") == "bird's - data"


def test_verify_report_structure_errors():
    for bad in ({}, {"directions": "nope"}, {"summary": 1, "directions": []}):
        res = discovery_agent.verify_report(bad, RECORDS)
        if isinstance(bad, dict) and "directions" in bad and bad["directions"] == [] and bad.get("summary") == 1:
            assert res["ok"] is False
        assert isinstance(res["directions"], list)


# --- agent loop -------------------------------------------------------------


def test_discovery_accepts_first_valid_report(db_path):
    client, transport = _client(db_path, [json.dumps(good_report())])
    res = discovery_agent.run_discovery_agent(client, RECORDS, MAP, actor="m1")
    assert res["source"] == "llm"
    assert len(res["directions"]) == 1
    assert res["metrics"]["attempts"] == 1 and res["metrics"]["corrected"] is False
    assert res["map"] == MAP and res["included_count"] == 3
    # the prompt contains the included catalogue, not excluded/other records
    user_msg = json.loads(transport.calls[0]["messages"][1]["content"])
    assert [r["record_id"] for r in user_msg["included_records"]] == ["R001", "R002", "R003"]
    assert "abstract" in user_msg["included_records"][0]


def test_discovery_retries_once_with_feedback_then_accepts(db_path):
    client, transport = _client(db_path, [json.dumps(hallucinated_report()), json.dumps(good_report())])
    res = discovery_agent.run_discovery_agent(client, RECORDS, MAP, actor="m1")
    assert res["source"] == "llm"
    assert res["metrics"]["attempts"] == 2 and res["metrics"]["corrected"] is True
    assert len(res["directions"]) == 1 and res["metrics"]["hallucination_rate_pct"] == 0.0
    assert len(transport.calls) == 2
    retry_msgs = transport.calls[1]["messages"]
    assert len(retry_msgs) == 4 and retry_msgs[2]["role"] == "assistant"
    assert "problem" in retry_msgs[3]["content"].lower() and "doi_not_in_included_set" in retry_msgs[3]["content"]
    assert [t["accepted"] for t in res["trace"]] == [False, True]


def test_discovery_keeps_verified_directions_when_retry_still_partial(db_path):
    client, transport = _client(db_path, [json.dumps(hallucinated_report()), json.dumps(hallucinated_report())])
    res = discovery_agent.run_discovery_agent(client, RECORDS, MAP, actor="m1")
    # After the one retry we still keep the directions whose receipts verified (2 of 3),
    # instead of throwing the whole report away.
    assert res["source"] == "llm" and res.get("partial") is True
    assert len(res["directions"]) == 2
    assert res["metrics"]["verified"] == 2 and res["metrics"]["rejected"] == 1
    assert res["map"] == MAP and res["partialReason"]
    assert len(transport.calls) == 2


def test_discovery_offline_without_key_or_when_capped(db_path):
    res = discovery_agent.run_discovery_agent(LlmClient(Settings(), db_path), RECORDS, MAP)
    assert res["source"] == "offline" and res["directions"] == [] and res["map"] == MAP

    client, transport = _client(db_path, [json.dumps(good_report())], daily_call_cap=0)
    res2 = discovery_agent.run_discovery_agent(client, RECORDS, MAP, actor="m1")
    assert res2["source"] == "offline" and res2["limited"] == "quota_exceeded" and transport.calls == []


def test_discovery_empty_included_set(db_path):
    client, transport = _client(db_path, [])
    res = discovery_agent.run_discovery_agent(client, [], map_tools.build_map([]), actor="m1")
    assert res["source"] == "offline" and res["directions"] == [] and transport.calls == []


# --- HTTP endpoints ---------------------------------------------------------


WOS_POOL = (
    "FN SCOPUS\nVR 1.0\n"
    "PT J\nTI Urban green space connectivity and birds\nPY 2020\nSO Journal A\nDI 10.1/one\n"
    "AB Higher patch connectivity supports higher native bird diversity.\nDE connectivity; birds\nER\n\n"
    "PT J\nTI Riparian forest fragmentation\nPY 2021\nSO Journal B\nDI 10.1/two\n"
    "AB Isolation predicts specialist bird loss.\nDE fragmentation; birds\nER\n\nEF\n"
)


def _revealed_project(c, llm_settings=None, llm_transport=None):
    app_extra = {}
    if llm_settings is not None:
        app_extra["llm_settings"] = llm_settings
    if llm_transport is not None:
        app_extra["llm_transport"] = llm_transport
    created = c.post("/api/projects", json={"name": "Map study"}).json()
    joined = c.post("/api/rooms/join", json={"code": created["room"]["code"], "nickname": "Bob"}).json()
    ha = {"Authorization": "Bearer " + created["token"]}
    hb = {"Authorization": "Bearer " + joined["token"]}
    assert c.post("/api/pool/import", json={"filename": "pool.txt", "text": WOS_POOL}, headers=ha).status_code == 200
    for rid in ("R001", "R002"):
        c.put("/api/labels/" + rid, json={"decision": "Include"}, headers=ha)
        c.put("/api/labels/" + rid, json={"decision": "Include"}, headers=hb)
    c.post("/api/reveal", headers=ha)
    return ha, hb


def test_map_endpoints_require_reveal_for_members(db_path):
    app = create_app(db_path, llm_settings=Settings())
    with TestClient(app) as c:
        created = c.post("/api/projects", json={"name": "P"}).json()
        joined = c.post("/api/rooms/join", json={"code": created["room"]["code"], "nickname": "B"}).json()
        ha = {"Authorization": "Bearer " + created["token"]}
        hb = {"Authorization": "Bearer " + joined["token"]}
        assert c.get("/api/map/data").status_code == 401
        assert c.get("/api/map/data", headers=ha).status_code == 403  # not revealed yet
        assert c.post("/api/map/discover", json={}, headers=ha).status_code == 403
        c.post("/api/reveal", headers=ha)
        assert c.get("/api/map/data", headers=hb).status_code == 200  # both members after reveal
        assert c.get("/api/map/data", headers=ha).status_code == 200


def test_map_endpoints_return_included_set_map_and_offline_report(db_path):
    app = create_app(db_path, llm_settings=Settings())
    with TestClient(app) as c:
        ha, _ = _revealed_project(c)
        data = c.get("/api/map/data", headers=ha).json()
        assert data["included_count"] == 2
        assert data["map"]["keyword_frequency"][0]["keyword"] == "birds"
        assert data["map"]["cooccurrence"]["keywords"] == sorted(["birds", "connectivity", "fragmentation"])
        report = c.post("/api/map/discover", json={"offline": True}, headers=ha).json()
        assert report["source"] == "offline" and report["directions"] == []
        assert report["map"]["included_count"] == 2
        # final included-set contract fields are untouched
        final = c.get("/api/export/final", headers=ha).json()
        assert all(set(r.keys()) == {"rec_id", "title", "abstract", "year", "journal", "doi", "author_keywords", "final_decision", "arbitration_reason"} for r in final["records"])


def test_map_discover_endpoint_verified_report(db_path):
    transport = ScriptedTransport([
        json.dumps({
            "summary": "Two studies link connectivity to birds.",
            "directions": [{
                "title": "Connectivity-diversity link", "gap": "Direct tests are rare.", "rationale": "R001 supports it.",
                "evidence": [{"record_id": "R001", "doi": "10.1/one", "quote": "Higher patch connectivity supports higher native bird diversity."}],
            }],
        })
    ])
    settings = Settings(provider="deepseek", base_url="https://example.invalid/v1", model="deepseek-chat",
                        daily_call_cap=5, daily_spend_cap=1.0, rate_per_minute=5, timeout_seconds=5,
                        price_in_per_1k=0.001, price_out_per_1k=0.002, api_key=FAKE_KEY)
    app = create_app(db_path, llm_settings=settings, llm_transport=transport)
    with TestClient(app) as c:
        ha, _ = _revealed_project(c)
        report = c.post("/api/map/discover", json={}, headers=ha).json()
        assert report["source"] == "llm"
        assert report["metrics"]["verified_rate_pct"] == 100.0
        assert report["directions"][0]["evidence"][0]["record_id"] == "R001"
        assert FAKE_KEY not in json.dumps(report)
