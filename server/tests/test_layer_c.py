"""Layer C tests: keyword normalization (C1), agent artifact store (C2), and
the concrete/generic discovery verifier (C6)."""

import json

from fastapi.testclient import TestClient

from server import discovery_agent, strategy_agent, ts_syntax
from server.main import create_app

FAKE_KEY = "sk-test-0123456789abcdef"

RECORDS = [
    {
        "rec_id": "R001", "title": "Urban green space connectivity and birds",
        "abstract": "Higher patch connectivity supports higher native bird diversity in cities.",
        "year": 2021, "journal": "Ecology Letters", "doi": "10.1/a",
        "author_keywords": "urban ecology; connectivity; birds",
    },
    {
        "rec_id": "R002", "title": "Riparian forest fragmentation and avian communities",
        "abstract": "Isolation was a strong predictor of specialist bird loss.",
        "year": 2019, "journal": "Biological Conservation", "doi": "10.1/b",
        "author_keywords": "riparian forest; fragmentation; birds",
    },
    {
        "rec_id": "R003", "title": "Connectivity metrics for park networks",
        "abstract": "Few studies validate connectivity metrics against actual bird movement data.",
        "year": 2022, "journal": "Landscape and Urban Planning", "doi": "10.1/c",
        "author_keywords": "connectivity; urban parks; graph theory",
    },
]


# --- C1: keyword normalization -------------------------------------------------


def test_clean_concept_strips_wos_markup():
    assert strategy_agent.clean_concept("bird*") == "bird"
    assert strategy_agent.clean_concept("**bird**") == "bird"
    assert strategy_agent.clean_concept('"urban green space"') == "urban green space"
    assert strategy_agent.clean_concept("`bird`") == "bird"
    assert strategy_agent.clean_concept("$bird$") == "bird"
    assert strategy_agent.clean_concept("  bird   diversity  ") == "bird diversity"


def test_clean_concepts_drops_short_empty_and_duplicates():
    assert strategy_agent.clean_concepts(["bird*", "bird", "a", "  ", "bird"]) == ["bird"]


def test_offline_result_cleans_concepts_but_keeps_ts_wildcards():
    q = "How does urban green space connectivity affect bird diversity?"
    res = strategy_agent._offline_result(q, None, "test", [])
    assert "*" in res["ts"]  # WoS truncation stays inside ts
    assert ts_syntax.check_ts_syntax(res["ts"])["ok"] is True
    assert all("*" not in c for c in res["concepts"])
    assert all("*" not in s for syns in res["synonyms"] for s in syns)


# --- C2: artifact store --------------------------------------------------------


def _create_solo(client, name="Solo"):
    created = client.post("/api/projects", json={"name": name, "solo": True}).json()
    return created, {"Authorization": "Bearer " + created["token"]}


def test_artifact_roundtrip_and_validation(client):
    _, h_a = _create_solo(client)
    assert client.get("/api/artifacts/strategy").status_code == 401
    assert client.put("/api/artifacts/strategy", json={"payload": {}}).status_code == 401
    assert client.get("/api/artifacts/nope", headers=h_a).status_code == 404
    assert client.get("/api/artifacts/strategy", headers=h_a).json()["payload"] is None

    # payload must be a JSON object
    assert client.put("/api/artifacts/strategy", json={"payload": [1, 2]}, headers=h_a).status_code == 422

    payload = {"question": "birds", "ts": "TS=(bird*)", "concepts": ["bird"]}
    assert client.put("/api/artifacts/strategy", json={"payload": payload}, headers=h_a).status_code == 200
    got = client.get("/api/artifacts/strategy", headers=h_a).json()
    assert got["payload"] == payload
    assert got["updated_at"]

    # overwrite updates the same (project, kind) row
    payload2 = {"question": "birds", "ts": "TS=(bird* OR avian*)"}
    client.put("/api/artifacts/strategy", json={"payload": payload2}, headers=h_a)
    assert client.get("/api/artifacts/strategy", headers=h_a).json()["payload"] == payload2


def test_artifact_write_available_to_members(client):
    created = client.post("/api/projects", json={"name": "P"}).json()
    joined = client.post("/api/rooms/join", json={"code": created["room"]["code"], "nickname": "B"}).json()
    h_a = {"Authorization": "Bearer " + created["token"]}
    h_b = {"Authorization": "Bearer " + joined["token"]}
    assert client.get("/api/artifacts/strategy", headers=h_b).status_code == 200  # any member may read
    assert client.put("/api/artifacts/strategy", json={"payload": {"a": 1}}, headers=h_b).status_code == 200
    assert client.put("/api/artifacts/strategy", json={"payload": {"a": 1}}, headers=h_a).status_code == 200


def test_pool_import_rejects_over_20mb(client):
    _, h_a = _create_solo(client)
    big = "x" * (20_000_000 + 1)
    resp = client.post("/api/pool/import", json={"filename": "big.txt", "text": big}, headers=h_a)
    assert resp.status_code == 413


# --- C6: concrete vs generic discovery directions -----------------------------


def test_verify_report_keeps_concrete_direction_with_new_fields():
    rep = {
        "summary": "Included studies link connectivity to birds.",
        "directions": [{
            "title": "Validate connectivity metrics",
            "gap": "Connectivity metrics are rarely validated against movement data.",
            "focus": "Do connectivity metrics predict bird movement in cities?",
            "rationale": "R003 (2022, Landscape and Urban Planning) reports metrics are rarely validated.",
            "evidence_span": "2019-2022; Ecology Letters, Biological Conservation, Landscape and Urban Planning",
            "next_step": "Run a radio-telemetry movement study across park networks.",
            "suggested_query": "TS=(connectivity AND bird*)",
            "evidence": [
                {"record_id": "R003", "doi": "10.1/c", "quote": "Few studies validate connectivity metrics against actual bird movement data."},
                {"record_id": "R001", "doi": "10.1/a", "quote": "Higher patch connectivity supports higher native bird diversity"},
            ],
        }],
    }
    res = discovery_agent.verify_report(rep, RECORDS)
    assert res["ok"] is True, res["issues"]
    d = res["directions"][0]
    assert d["focus"] == "Do connectivity metrics predict bird movement in cities?"
    assert d["evidence_span"].startswith("2019-2022")
    assert d["next_step"].startswith("Run a radio-telemetry")
    assert len(d["evidence"]) == 2


def test_verify_report_rejects_generic_filler_direction():
    rep = {
        "summary": "Included studies link connectivity to birds.",
        "directions": [{
            "title": "Generic direction",
            "gap": "more research is needed",
            "focus": "",
            "rationale": "the field is understudied",
            "evidence_span": "",
            "next_step": "",
            "evidence": [
                {"record_id": "R001", "doi": "10.1/a", "quote": "Higher patch connectivity supports higher native bird diversity"},
            ],
        }],
    }
    res = discovery_agent.verify_report(rep, RECORDS)
    assert res["ok"] is False
    assert res["directions"] == []
    assert any("generic" in i for i in res["issues"])


def test_verify_report_still_enforces_receipts():
    rep = {
        "summary": "x",
        "directions": [{
            "title": "Fake DOI", "gap": "A real gap.", "focus": "A concrete question?",
            "rationale": "R001 supports it.", "evidence_span": "2021; Ecology Letters", "next_step": "Collect data.",
            "evidence": [{"record_id": "R001", "doi": "10.9/fake", "quote": "Higher patch connectivity supports higher native bird diversity"}],
        }],
    }
    res = discovery_agent.verify_report(rep, RECORDS)
    assert res["ok"] is False
    assert res["directions"] == []
    assert any("doi" in i.lower() for i in res["issues"])


def test_artifacts_router_is_wired(db_path):
    app = create_app(db_path)
    with TestClient(app) as c:
        assert c.get("/api/health").status_code == 200
        assert c.get("/api/artifacts/strategy").status_code == 401


def test_verify_themes_drops_invalid_and_duplicate():
    from server import themes_agent
    clusters = [{"id": "g0", "record_ids": ["R001", "R003"]}]
    obj = {"themes": [
        {"id": "g0", "name": "Connectivity", "summary": "x", "evidence": [
            {"rec_id": "R001", "quote": "Higher patch connectivity supports higher native bird diversity"},
        ]},
        {"id": "gx", "name": "Bad id", "summary": "x", "evidence": []},
        {"id": "g0", "name": "Duplicate", "summary": "x", "evidence": []},
    ]}
    res = themes_agent.verify_themes(obj, clusters, RECORDS)
    assert res["ok"] is False
    assert [t["name"] for t in res["themes"]] == ["Connectivity"]
    assert any("unknown id" in i for i in res["issues"])
    assert any("duplicates" in i for i in res["issues"])


def test_verify_themes_keeps_theme_when_evidence_fails():
    from server import themes_agent
    clusters = [{"id": "g0", "record_ids": ["R001"]}]
    obj = {"themes": [{"id": "g0", "name": "Connectivity", "summary": "x", "evidence": [
        {"rec_id": "R001", "quote": "a fabricated quote that is not in the abstract"},
    ]}]}
    res = themes_agent.verify_themes(obj, clusters, RECORDS)
    assert res["ok"] is True
    assert res["themes"][0]["name"] == "Connectivity"
    assert res["themes"][0]["evidence"] == []
    assert res["warnings"]


def test_themes_endpoint_offline_and_auth(client):
    created, h_a = _create_solo(client)
    body = {"clusters": [{"id": "g0", "record_ids": ["R001"]}], "offline": True}
    assert client.post("/api/map/themes", json=body).status_code == 401
    r = client.post("/api/map/themes", json=body, headers=h_a)
    assert r.status_code == 200
    assert r.json()["source"] == "offline"
    assert "离线模式" in r.json()["message"]
    assert "LITMAP_RATE_PER_MINUTE" in r.json()["message"]


def test_themes_endpoint_available_to_members(client):
    created = client.post("/api/projects", json={"name": "P"}).json()
    joined = client.post("/api/rooms/join", json={"code": created["room"]["code"], "nickname": "B"}).json()
    h_a = {"Authorization": "Bearer " + created["token"]}
    h_b = {"Authorization": "Bearer " + joined["token"]}
    body = {"clusters": [{"id": "g0", "record_ids": []}], "offline": True}
    assert client.post("/api/map/themes", json=body, headers=h_b).status_code == 200
    assert client.post("/api/map/themes", json=body, headers=h_a).status_code == 200


def test_report_docx_export_roundtrip(client):
    created, h_a = _create_solo(client)
    pool = (
        "FN SCOPUS\nVR 1.0\n"
        "PT J\nTI Paper one\nPY 2020\nSO Journal A\nDI 10.1/one\nAB Abstract one.\nDE kw1; kw2\nER\n\n"
        "PT J\nTI Paper two\nPY 2021\nSO Journal B\nDI 10.1/two\nAB Abstract two.\nDE kw3\nER\n\n"
        "PT J\nTI Paper three\nPY 2022\nSO Journal C\nDI 10.1/three\nAB Abstract three.\nER\n\nEF\n"
    )
    assert client.post("/api/pool/import", json={"filename": "pool.txt", "text": pool}, headers=h_a).status_code == 200
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_a)
    client.put("/api/labels/R002", json={"decision": "Include"}, headers=h_a)
    client.put("/api/labels/R003", json={"decision": "Exclude", "reason": "no full text"}, headers=h_a)

    resp = client.get("/api/export/report.docx", headers=h_a)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument")
    body = resp.content
    assert body[:2] == b"PK"  # a real zip-based .docx

    # a valid .docx is a zip archive containing word/document.xml
    import io, zipfile
    zf = zipfile.ZipFile(io.BytesIO(body))
    assert "word/document.xml" in zf.namelist()
    xml = zf.read("word/document.xml").decode("utf-8")
    assert "纳入研究特征表" in xml and "排除研究表" in xml


def test_report_docx_requires_initiator_and_reveal(client):
    created = client.post("/api/projects", json={"name": "P"}).json()
    joined = client.post("/api/rooms/join", json={"code": created["room"]["code"], "nickname": "B"}).json()
    h_a = {"Authorization": "Bearer " + created["token"]}
    h_b = {"Authorization": "Bearer " + joined["token"]}
    assert client.get("/api/export/report.docx").status_code == 401
    assert client.get("/api/export/report.docx", headers=h_b).status_code == 403
    assert client.get("/api/export/report.docx", headers=h_a).status_code == 403  # not revealed yet
    client.post("/api/reveal", headers=h_a)
    assert client.get("/api/export/report.docx", headers=h_a).status_code == 200
    assert client.get("/api/export/report.docx", headers=h_b).status_code == 200
