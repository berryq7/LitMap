"""Phase 2B-1-2/3 tests: strict JSON, verifier, one retry, ecology toggle, endpoints."""

import json

import pytest
from fastapi.testclient import TestClient

from server import ecology_preset, strategy_agent, ts_syntax
from server.keyvault import Settings
from server.llm_client import LlmClient
from server.main import create_app

FAKE_KEY = "sk-test-0123456789abcdef"
QUESTION = "How does urban green space connectivity affect bird diversity in cities?"

GOOD = {
    "concepts": ["urban green space", "bird diversity", "connectivity"],
    "synonyms": {
        "urban green space": ["urban green space*", "park*", "green infrastructure"],
        "bird diversity": ["bird*", "avian", "bird richness"],
        "connectivity": ["connectivity", "corridor*", "functional connectivity"],
    },
    "ts": 'TS=(("urban green space*" OR "park*" OR "green infrastructure") AND ("bird*" OR "avian") AND ("connectivity" OR "corridor*"))',
    "note": "Balanced draft; verify hit count in WoS.",
}

BAD_SYNTAX = dict(GOOD, ts='TS=("bird*" OR "avian") AND ("connectivity" OR "corridor*")')
UNGROUNDED = dict(
    GOOD,
    synonyms={"urban green space": ["urban green space*"], "bird diversity": ["bird*"], "connectivity": ["connectivity"]},
    ts='TS=(("urban green space*") AND ("bird*") AND ("connectivity" OR "quantum foam"))',
)


def _settings(**kw):
    base = dict(
        provider="deepseek",
        base_url="https://example.invalid/v1",
        model="deepseek-chat",
        daily_call_cap=20,
        daily_spend_cap=5.0,
        rate_per_minute=20,
        timeout_seconds=5,
        price_in_per_1k=0.001,
        price_out_per_1k=0.002,
        api_key=FAKE_KEY,
    )
    base.update(kw)
    return Settings(**base)


class ScriptedTransport:
    """Returns a scripted sequence of contents; records every request payload."""

    def __init__(self, contents):
        self.contents = list(contents)
        self.calls = []

    def __call__(self, url, headers, payload, timeout):
        self.calls.append({"url": url, "payload": json.loads(json.dumps(payload))})
        content = self.contents.pop(0) if self.contents else "{}"
        return {"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 10, "completion_tokens": 10}}


def _client(db_path, contents, **kw):
    transport = ScriptedTransport(contents)
    return LlmClient(_settings(**kw), db_path, transport=transport), transport


# --- strict JSON ------------------------------------------------------------


def test_extract_json_plain_fenced_and_broken():
    assert strategy_agent.extract_json('{"a": 1}')[0] == {"a": 1}
    assert strategy_agent.extract_json('```json\n{"a": 2}\n```')[0] == {"a": 2}
    assert strategy_agent.extract_json("not json")[0] is None
    assert strategy_agent.extract_json('[1, 2]')[0] is None
    obj, err = strategy_agent.extract_json('```\n{"a": 3}\n```')
    assert obj == {"a": 3} and err == ""


# --- verifier ---------------------------------------------------------------


def test_verify_accepts_good_strategy():
    v = strategy_agent.verify_strategy(GOOD, QUESTION, False)
    assert v["ok"] is True, v["issues"]
    assert v["syntax"]["ok"] and v["grounding"]["ok"] and v["structure"]["ok"]


def test_verify_rejects_bad_syntax():
    v = strategy_agent.verify_strategy(BAD_SYNTAX, QUESTION, False)
    assert v["ok"] is False
    assert v["syntax"]["ok"] is False
    assert any("Untagged group" in i for i in v["syntax"]["issues"])


def test_verify_rejects_ungrounded_terms():
    v = strategy_agent.verify_strategy(UNGROUNDED, QUESTION, False)
    assert v["ok"] is False
    assert "quantum foam" in v["grounding"]["ungrounded"]


def test_verify_rejects_missing_structure():
    v = strategy_agent.verify_strategy({"concepts": [], "ts": ""}, QUESTION, False)
    assert v["ok"] is False
    assert v["structure"]["issues"]


def test_verify_rejects_chinese_search_terms():
    q = "城市绿地连通性如何影响鸟类多样性？"
    obj = {
        "concepts": ["城市绿地", "鸟类多样性"],
        "synonyms": {"城市绿地": ["城市绿地"], "鸟类多样性": ["鸟类"]},
        "ts": 'TS=(("城市绿地") AND ("鸟类"))',
        "note": "",
    }
    v = strategy_agent.verify_strategy(obj, q, False)
    assert v["ok"] is False
    assert any("English" in i for i in v["grounding"]["issues"])


def test_verify_rejects_concept_missing_from_ts():
    obj = dict(GOOD, concepts=GOOD["concepts"] + ["riparian forest"], synonyms=dict(GOOD["synonyms"], **{"riparian forest": ["riparian"]}))
    v = strategy_agent.verify_strategy(obj, QUESTION, False)
    assert v["ok"] is False
    assert any("riparian forest" in i for i in v["grounding"]["issues"])


def test_preset_vocabulary_can_ground_terms():
    obj = dict(
        GOOD,
        synonyms={"urban green space": ["urban green space*"], "bird diversity": ["bird*"], "connectivity": ["connectivity"]},
        ts='TS=(("urban green space*") AND ("bird*") AND ("connectivity" OR "stepping stone*"))',
    )
    assert strategy_agent.verify_strategy(obj, QUESTION, False)["ok"] is False
    assert strategy_agent.verify_strategy(obj, QUESTION, True)["ok"] is True


# --- agent loop -------------------------------------------------------------


def test_agent_accepts_first_valid_json(db_path):
    client, transport = _client(db_path, [json.dumps(GOOD)])
    res = strategy_agent.run_strategy_agent(client, QUESTION, actor="m1")
    assert res["source"] == "llm"
    assert res["ts"] == GOOD["ts"]
    assert res["tsCheck"]["ok"] is True
    assert res["verification"]["attempts"] == 1 and res["verification"]["corrected"] is False
    assert len(res["trace"]) == 1 and res["trace"][0]["accepted"] is True
    assert res["concepts"] == GOOD["concepts"]
    assert res["synonyms"][0] == ["urban green space", "park", "green infrastructure"]
    assert res["ts"] == GOOD["ts"]  # WoS truncation * stays inside ts
    assert res["quality"]["breadth"] in ("narrow", "balanced", "broad")
    # only the question is sent - no literature records
    user_msg = transport.calls[0]["payload"]["messages"][1]["content"]
    assert json.loads(user_msg) == {"research_question": QUESTION}


def test_agent_retries_once_with_feedback_then_succeeds(db_path):
    client, transport = _client(db_path, [json.dumps(BAD_SYNTAX), json.dumps(GOOD)])
    res = strategy_agent.run_strategy_agent(client, QUESTION, actor="m1")
    assert res["source"] == "llm"
    assert res["verification"]["attempts"] == 2
    assert res["verification"]["corrected"] is True
    assert len(res["trace"]) == 2
    assert res["trace"][0]["accepted"] is False and res["trace"][0]["issues"]
    assert res["trace"][1]["accepted"] is True
    assert len(transport.calls) == 2
    retry_msgs = transport.calls[1]["payload"]["messages"]
    assert len(retry_msgs) == 4
    assert retry_msgs[2]["role"] == "assistant"
    assert "verifier" in retry_msgs[3]["content"].lower()


def test_agent_falls_back_after_second_failure(db_path):
    client, transport = _client(db_path, [json.dumps(BAD_SYNTAX), json.dumps(BAD_SYNTAX)])
    res = strategy_agent.run_strategy_agent(client, QUESTION, actor="m1")
    assert res["source"] == "offline"
    assert res["ts"] == ts_syntax.generate_ts_offline(QUESTION)["ts"]
    assert res["fallbackReason"]
    assert len(transport.calls) == 2
    assert [t["accepted"] for t in res["trace"]] == [False, False]


def test_agent_offline_when_no_key(db_path):
    client = LlmClient(Settings(), db_path)
    res = strategy_agent.run_strategy_agent(client, QUESTION, actor="m1")
    assert res["source"] == "offline"
    assert "not configured" in res["fallbackReason"]
    assert res["tsCheck"]["ok"] is True
    assert res["trace"] == []


def test_agent_offline_when_daily_cap_reached(db_path):
    client, transport = _client(db_path, [json.dumps(GOOD)], daily_call_cap=0)
    res = strategy_agent.run_strategy_agent(client, QUESTION, actor="m1")
    assert res["source"] == "offline"
    assert res["limited"] == "quota_exceeded"
    assert transport.calls == []


def test_agent_offline_when_rate_limited(db_path):
    client, transport = _client(db_path, [json.dumps(GOOD)], rate_per_minute=1)
    strategy_agent.run_strategy_agent(client, QUESTION, actor="m1")
    res = strategy_agent.run_strategy_agent(client, QUESTION, actor="m1")
    assert res["source"] == "offline"
    assert res["limited"] == "rate_limited"


def test_agent_offline_on_http_error_after_retry(db_path):
    def boom(url, headers, payload, timeout):
        from server.llm_client import LlmError

        raise LlmError("http_error", "HTTP 500 server exploded")

    client = LlmClient(_settings(), db_path, transport=boom)
    res = strategy_agent.run_strategy_agent(client, QUESTION, actor="m1")
    assert res["source"] == "offline"
    assert "LLM call failed" in res["fallbackReason"]


def test_agent_preset_terms_sent_only_when_enabled(db_path):
    client, transport = _client(db_path, [json.dumps(GOOD)])
    res = strategy_agent.run_strategy_agent(client, QUESTION, preset="ecology", actor="m1")
    payload = json.loads(transport.calls[0]["payload"]["messages"][1]["content"])
    assert payload["preset"]["id"] == "ecology"
    assert "vocabulary" in payload["preset"] and payload["preset"]["wc_limit"].startswith("WC=")
    assert res["preset"] == "ecology"
    # WC= is opt-in: by default the copy-paste query stays TS= only
    assert res["wcLimit"] == "" and res["wcEnabled"] is False
    assert res["combinedQuery"] == res["ts"] == res["broadQuery"]
    assert res["limitedQuery"] == ""
    assert res["query_metadata"]["wc_limit"] == ""

    client2, transport2 = _client(db_path, [json.dumps(GOOD)])
    res2 = strategy_agent.run_strategy_agent(client2, QUESTION, actor="m1")
    assert "preset" not in json.loads(transport2.calls[0]["payload"]["messages"][1]["content"])
    assert res2["preset"] is None and res2["wcLimit"] == "" and res2["combinedQuery"] == res2["ts"]

    client3, _t3 = _client(db_path, [json.dumps(GOOD)])
    res3 = strategy_agent.run_strategy_agent(client3, QUESTION, preset="ecology", actor="m1", wc_limit=True)
    assert res3["wcLimit"].startswith("WC=(")
    assert res3["combinedQuery"] == res3["ts"] + " AND " + res3["wcLimit"]
    assert res3["limitedQuery"] == res3["combinedQuery"]
    assert res3["broadQuery"] == res3["ts"]
    assert res3["query_metadata"]["wc_enabled"] is True
    assert res3["query_metadata"]["wc_limit"] == res3["wcLimit"]


# --- ecology preset pack ----------------------------------------------------


def test_ecology_preset_is_off_by_default():
    info = ecology_preset.public_info()
    assert info["default_enabled"] is False
    assert ecology_preset.is_enabled(None) is False
    assert ecology_preset.is_enabled("") is False
    assert ecology_preset.is_enabled("ecology") is True
    assert set(info["vocabulary"].keys()) >= {"species", "habitat", "connectivity", "scale", "method"}
    assert "bird" in info["sample_question"].lower()
    assert info["sample_question"] == ecology_preset.SAMPLE_QUESTION


def test_ecology_preset_metadata_and_term_status():
    info = ecology_preset.public_info()
    assert info["version"] == ecology_preset.PRESET_VERSION
    assert info["last_reviewed"] == ecology_preset.LAST_REVIEWED
    assert info["sources"] and all(s.get("url") and s.get("kind") for s in info["sources"])
    mods = [m["id"] for m in info["vocabulary_modules"]]
    assert mods == ["species", "habitat", "connectivity", "scale", "method", "outcome_exposure"]
    assert set(info["vocabulary"].keys()) == set(mods)
    assert set(info["term_status_legend"]) >= {
        "official_syntax", "authoritative_vocabulary", "editorial_suggestion"}
    # honest labelling: none of the candidate terms is claimed to be verified
    assert info["terms"] and all(t["status"] == "editorial_suggestion" for t in info["terms"])
    assert all(t["confidence"] == "low" for t in info["terms"])
    assert info["wc_default"] is False
    assert info["limitations"]
    # WC= is a scope limit, not part of the default query
    assert ecology_preset.combined_query("TS=(x)", False) == "TS=(x)"


def test_ecology_query_metadata_defaults_have_no_wc():
    md = ecology_preset.query_metadata("TS=(x)", True, False)
    for key in ("database", "collection", "query", "wc_limit", "preset_version",
                "sources", "generated_at", "limitations"):
        assert key in md
    assert md["wc_limit"] == "" and md["wc_enabled"] is False
    assert md["query"] == "TS=(x)" and md["broad_query"] == "TS=(x)"
    assert md["limited_query"] == ""
    md2 = ecology_preset.query_metadata("TS=(x)", True, True)
    assert md2["wc_limit"].startswith("WC=(") and md2["wc_enabled"] is True
    assert md2["limited_query"] == "TS=(x) AND " + md2["wc_limit"]


def test_ecology_wc_clause_and_combined_query_are_validated():
    ts = 'TS=((bird*) AND ("connectivity"))'
    wc = ecology_preset.wc_limit()
    assert ecology_preset.wc_syntax_check(wc)["ok"] is True
    assert ecology_preset.wc_syntax_check("")["ok"] is False
    assert ecology_preset.wc_syntax_check('WC=(Ecology')["ok"] is False
    assert ecology_preset.wc_syntax_check('WC=("Environmental Sciences" OR Ecology)')["ok"] is True
    comb = ecology_preset.combined_query(ts, True)
    res = ecology_preset.check_combined_query(comb)
    assert res["ok"] is True and res["has_wc"] is True
    assert ecology_preset.check_combined_query(ts)["ok"] is True and res["has_wc"] is True
    assert ecology_preset.check_combined_query(ts + " AND WC=(Ecology")["ok"] is False
    # the TS= checker keeps its own (topic-field) contract
    from server import ts_syntax
    assert ts_syntax.check_ts_syntax(ts)["ok"] is True
    assert any(r["status"] == "official_syntax" for r in ecology_preset.public_info()["syntax_rules"])


def test_ecology_templates_are_valid_ts_queries():
    info = ecology_preset.public_info()
    assert info["templates"]
    for tpl in info["templates"]:
        check = ts_syntax.check_ts_syntax(tpl["ts"])
        assert check["ok"] is True, (tpl["id"], check["issues"])
        assert tpl["ts"].startswith("TS=((") and tpl["ts"].endswith("))")


def test_ecology_wc_limit_and_combined_query():
    wc = ecology_preset.wc_limit()
    assert wc.startswith('WC=("Ecology" OR ') and wc.endswith(")")
    ts = 'TS=((bird*) AND ("connectivity"))'
    assert ecology_preset.combined_query(ts, True) == ts + " AND " + wc
    assert ecology_preset.combined_query(ts, False) == ts
    assert ecology_preset.wc_limit([]) == ""


# --- HTTP endpoints ---------------------------------------------------------


def _app_with_model(db_path, contents, **kw):
    transport = ScriptedTransport(contents)
    app = create_app(db_path, llm_settings=_settings(**kw), llm_transport=transport)
    return app, transport


def test_generate_endpoint_requires_auth_and_question(db_path):
    app, _ = _app_with_model(db_path, [])
    with TestClient(app) as c:
        assert c.post("/api/strategy/generate", json={"question": "x"}).status_code == 401
        token = c.post("/api/projects", json={"name": "P"}).json()["token"]
        headers = {"Authorization": "Bearer " + token}
        assert c.post("/api/strategy/generate", json={"question": "   "}, headers=headers).status_code == 422
        assert c.get("/api/strategy/presets", headers=headers).status_code == 200
        assert c.get("/api/strategy/presets").status_code == 401


def test_generate_endpoint_returns_verified_strategy(db_path):
    app, transport = _app_with_model(db_path, [json.dumps(GOOD)])
    with TestClient(app) as c:
        token = c.post("/api/projects", json={"name": "P"}).json()["token"]
        headers = {"Authorization": "Bearer " + token}
        resp = c.post("/api/strategy/generate", json={"question": QUESTION, "preset": "ecology", "wc_limit": True}, headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["source"] == "llm"
        assert body["verification"]["ok"] is True
        assert body["wcLimit"].startswith("WC=")
        assert FAKE_KEY not in resp.text
        # a second call consumes budget and the cap is now 2 calls max
        status = c.get("/api/strategy/status", headers=headers).json()
        assert status["calls_today"] == 1


def test_generate_endpoint_offline_when_no_key(db_path):
    app = create_app(db_path, llm_settings=Settings())
    with TestClient(app) as c:
        token = c.post("/api/projects", json={"name": "P"}).json()["token"]
        headers = {"Authorization": "Bearer " + token}
        body = c.post("/api/strategy/generate", json={"question": QUESTION}, headers=headers).json()
        assert body["source"] == "offline"
        assert body["ts"].startswith("TS=(")
        assert body["verification"]["ok"] is True


def test_generate_endpoint_offline_flag_skips_model(db_path):
    app, transport = _app_with_model(db_path, [json.dumps(GOOD)])
    with TestClient(app) as c:
        token = c.post("/api/projects", json={"name": "P"}).json()["token"]
        headers = {"Authorization": "Bearer " + token}
        body = c.post("/api/strategy/generate", json={"question": QUESTION, "offline": True}, headers=headers).json()
        assert body["source"] == "offline"
        assert transport.calls == []
