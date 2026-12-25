"""Phase 2B-1-1 tests: key vault, provider presets, caps, rate limiting, redaction."""

import json

import pytest
from fastapi.testclient import TestClient

from server import keyvault, llm_client
from server.keyvault import Settings, build_settings, cost_usd, load_settings, parse_env_text
from server.llm_client import LlmBudgetError, LlmClient, LlmError, LlmUnavailable, sanitize
from server.main import create_app


FAKE_KEY = "sk-test-0123456789abcdef"


def _settings(**kw):
    base = dict(
        provider="deepseek",
        base_url="https://example.invalid/v1",
        model="deepseek-chat",
        daily_call_cap=10,
        daily_spend_cap=1.0,
        rate_per_minute=5,
        timeout_seconds=5,
        price_in_per_1k=0.001,
        price_out_per_1k=0.002,
        api_key=FAKE_KEY,
    )
    base.update(kw)
    return Settings(**base)


def _ok_transport(content="{}", tin=100, tout=50, captured=None):
    def transport(url, headers, payload, timeout):
        if captured is not None:
            captured.update({"url": url, "headers": headers, "payload": payload, "timeout": timeout})
        return {
            "model": payload.get("model"),
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": tin, "completion_tokens": tout},
        }

    return transport


# --- env parsing / settings -------------------------------------------------


def test_parse_env_text_handles_comments_quotes_and_export():
    text = (
        "# comment\n\n"
        "LITMAP_API_KEY=abc123\n"
        "export LITMAP_LLM_PROVIDER='qwen'\n"
        'LITMAP_LLM_MODEL="qwen-plus"\n'
        "BROKEN LINE\n"
    )
    env = parse_env_text(text)
    assert env == {"LITMAP_API_KEY": "abc123", "LITMAP_LLM_PROVIDER": "qwen", "LITMAP_LLM_MODEL": "qwen-plus"}


def test_env_example_contains_placeholder_only():
    text = keyvault.env_file_path().with_name(".env.example").read_text(encoding="utf-8")
    env = parse_env_text(text)
    assert env["LITMAP_API_KEY"] == "sk-your-key-here"
    assert env["LITMAP_LLM_PROVIDER"] == "deepseek"
    settings = build_settings(env)
    assert settings.enabled is False  # placeholder is never treated as a credential
    assert settings.api_key == ""


def test_default_provider_is_deepseek_and_switchable():
    s = build_settings({"LITMAP_API_KEY": FAKE_KEY})
    assert s.provider == "deepseek"
    assert s.model == "deepseek-chat"
    assert s.base_url == "https://api.deepseek.com/v1"
    assert s.enabled is True

    q = build_settings({"LITMAP_API_KEY": FAKE_KEY, "LITMAP_LLM_PROVIDER": "qwen"})
    assert q.provider == "qwen" and q.model == "qwen-plus" and "dashscope" in q.base_url

    k = build_settings({"LITMAP_API_KEY": FAKE_KEY, "LITMAP_LLM_PROVIDER": "kimi"})
    assert k.provider == "kimi" and k.model == "moonshot-v1-8k" and "moonshot" in k.base_url

    custom = build_settings(
        {"LITMAP_API_KEY": FAKE_KEY, "LITMAP_LLM_PROVIDER": "custom", "LITMAP_LLM_BASE_URL": "https://llm.local/v1/", "LITMAP_LLM_MODEL": "m1"}
    )
    assert custom.base_url == "https://llm.local/v1" and custom.model == "m1"


def test_unknown_provider_falls_back_to_deepseek():
    s = build_settings({"LITMAP_API_KEY": FAKE_KEY, "LITMAP_LLM_PROVIDER": "nope"})
    assert s.provider == "deepseek"


def test_custom_without_base_url_is_not_enabled():
    s = build_settings({"LITMAP_API_KEY": FAKE_KEY, "LITMAP_LLM_PROVIDER": "custom"})
    assert s.enabled is False


def test_no_key_means_disabled_not_error():
    s = build_settings({})
    assert s.enabled is False
    assert s.public_dict()["enabled"] is False


def test_environment_overrides_env_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("LITMAP_LLM_PROVIDER=qwen\nLITMAP_DAILY_CALL_CAP=7\n", encoding="utf-8")
    s = load_settings(env_file, environ={"LITMAP_LLM_PROVIDER": "kimi"})
    assert s.provider == "kimi"
    assert s.daily_call_cap == 7
    assert s.api_key == ""


def test_empty_env_var_overrides_env_file_key(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("LITMAP_API_KEY=" + FAKE_KEY + "\n", encoding="utf-8")
    s = load_settings(env_file, environ={"LITMAP_API_KEY": ""})
    assert s.enabled is False and s.api_key == ""
    s2 = load_settings(env_file, environ={})
    assert s2.enabled is True


def test_public_dict_never_contains_key_and_repr_hides_it():
    s = build_settings({"LITMAP_API_KEY": FAKE_KEY})
    pub = s.public_dict()
    assert "api_key" not in pub
    assert FAKE_KEY not in json.dumps(pub)
    assert FAKE_KEY not in repr(s)


def test_cost_usd_is_deterministic():
    s = _settings()
    assert cost_usd(s, 1000, 500) == pytest.approx(0.002)
    assert cost_usd(s, 0, 0) == 0.0


# --- client behavior --------------------------------------------------------


def test_client_without_key_raises_unavailable():
    client = LlmClient(Settings(), transport=_ok_transport())
    with pytest.raises(LlmUnavailable):
        client.chat([{"role": "user", "content": "hi"}])


def test_client_calls_transport_and_records_usage(db_path):
    captured = {}
    client = LlmClient(_settings(), db_path, transport=_ok_transport(content='{"ts":"TS=(bird)"}', captured=captured))
    res = client.chat([{"role": "user", "content": "question"}], actor="m1")
    assert res["content"] == '{"ts":"TS=(bird)"}'
    assert res["tokens_in"] == 100 and res["tokens_out"] == 50
    assert captured["url"] == "https://example.invalid/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer " + FAKE_KEY
    assert captured["payload"]["model"] == "deepseek-chat"
    used = llm_client.usage_today(db_path)
    assert used["calls"] == 1 and used["tokens_in"] == 100
    assert used["spend_usd"] == pytest.approx(0.001 * 0.1 + 0.002 * 0.05)


def test_daily_call_cap_blocks_before_transport(db_path):
    calls = []

    def transport(url, headers, payload, timeout):
        calls.append(1)
        return {"choices": [{"message": {"content": "{}"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}

    client = LlmClient(_settings(daily_call_cap=2), db_path, transport=transport)
    client.chat([{"role": "user", "content": "a"}], actor="m1")
    client.chat([{"role": "user", "content": "b"}], actor="m1")
    with pytest.raises(LlmBudgetError) as exc:
        client.chat([{"role": "user", "content": "c"}], actor="m1")
    assert exc.value.code == "quota_exceeded"
    assert len(calls) == 2
    assert llm_client.usage_today(db_path)["calls"] == 2


def test_daily_spend_cap_blocks(db_path):
    client = LlmClient(_settings(daily_spend_cap=0.0001), db_path, transport=_ok_transport(tin=1000, tout=1000))
    client.chat([{"role": "user", "content": "a"}], actor="m1")
    with pytest.raises(LlmBudgetError) as exc:
        client.chat([{"role": "user", "content": "b"}], actor="m1")
    assert exc.value.code == "quota_exceeded"


def test_zero_cap_disables_calls(db_path):
    client = LlmClient(_settings(daily_call_cap=0), db_path, transport=_ok_transport())
    with pytest.raises(LlmBudgetError):
        client.chat([{"role": "user", "content": "a"}], actor="m1")


def test_rate_limit_per_minute(db_path):
    client = LlmClient(_settings(rate_per_minute=2, daily_call_cap=100), db_path, transport=_ok_transport())
    client.chat([{"role": "user", "content": "a"}], actor="m1")
    client.chat([{"role": "user", "content": "b"}], actor="m1")
    with pytest.raises(LlmBudgetError) as exc:
        client.chat([{"role": "user", "content": "c"}], actor="m1")
    assert exc.value.code == "rate_limited" and exc.value.retry_after >= 1
    # a different actor still has its own window
    client.chat([{"role": "user", "content": "d"}], actor="m2")


def test_error_message_never_contains_key(db_path):
    def bad_transport(url, headers, payload, timeout):
        raise LlmError("http_error", "HTTP 401 with Authorization: Bearer " + FAKE_KEY)

    client = LlmClient(_settings(), db_path, transport=bad_transport)
    with pytest.raises(LlmError) as exc:
        client.chat([{"role": "user", "content": "a"}], actor="m1")
    assert FAKE_KEY not in str(exc.value)
    assert "[redacted]" in exc.value.message
    rows = llm_client.usage_today(db_path)
    assert rows["calls"] == 1
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    try:
        stored = " ".join(str(r) for r in conn.execute("SELECT error FROM llm_usage").fetchall())
    finally:
        conn.close()
    assert FAKE_KEY not in stored


def test_sanitize_redacts_sk_tokens():
    text = sanitize("bad key sk-abcdefghijklmnop in use")
    assert "sk-abcdefghijklmnop" not in text


# --- HTTP status endpoint ---------------------------------------------------


def test_status_endpoint_requires_auth_and_never_leaks_key(db_path):
    app = create_app(db_path, llm_settings=_settings())
    with TestClient(app) as c:
        assert c.get("/api/strategy/status").status_code == 401
        created = c.post("/api/projects", json={"name": "P"}).json()
        headers = {"Authorization": "Bearer " + created["token"]}
        resp = c.get("/api/strategy/status", headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["enabled"] is True
        assert body["provider"] == "deepseek"
        assert body["calls_today"] == 0
        assert body["calls_remaining"] == 10
        text = resp.text
        assert FAKE_KEY not in text and "api_key" not in body and "key_configured" in body


def test_status_reports_disabled_without_key(db_path):
    app = create_app(db_path, llm_settings=Settings())
    with TestClient(app) as c:
        created = c.post("/api/projects", json={"name": "P"}).json()
        headers = {"Authorization": "Bearer " + created["token"]}
        body = c.get("/api/strategy/status", headers=headers).json()
        assert body["enabled"] is False
        assert body["key_configured"] is False


def test_budget_status_shape(db_path):
    client = LlmClient(_settings(daily_call_cap=3), db_path, transport=_ok_transport())
    client.chat([{"role": "user", "content": "a"}], actor="m1")
    st = client.public_status()
    assert st["calls_today"] == 1 and st["calls_remaining"] == 2
    assert st["spend_today_usd"] > 0 and st["spend_remaining_usd"] < 1.0
