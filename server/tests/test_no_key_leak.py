"""Phase 2B-1-5 leak checks: the shared key must never reach frontend, docs, exports or tests.

The test reads server/.env (if present) only to compare; it never prints the value.
"""

import re
from pathlib import Path

from fastapi.testclient import TestClient

from server import keyvault
from server.keyvault import Settings
from server.main import create_app

ROOT = Path(__file__).resolve().parents[2]
KEY_PATTERN = re.compile(r"sk-[A-Za-z0-9_\-]{16,}")


def _real_key():
    vals = keyvault.read_env_file()
    key = (vals.get("LITMAP_API_KEY") or "").strip()
    return key if key and key.lower() not in ("sk-your-key-here", "your-key-here", "changeme") else ""


def _scan(paths, needle):
    hits = []
    for p in paths:
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        if needle and needle in text:
            hits.append(str(p))
    return hits


def test_real_key_is_never_in_frontend_docs_or_tests():
    key = _real_key()
    targets = []
    targets += list((ROOT / "web").rglob("*.js")) + list((ROOT / "web").rglob("*.html")) + list((ROOT / "web").rglob("*.css"))
    targets += list(ROOT.glob("*.html")) + list(ROOT.glob("*.md")) + list((ROOT / "server").rglob("*.md"))
    targets += list((ROOT / "server" / "tests").rglob("*.py")) + list((ROOT / "server").rglob("*.py"))
    targets += [ROOT / "README.md", ROOT / "SPEC_en.md", ROOT / "SPEC_zh.md"]
    if key:
        assert _scan(targets, key) == []
    # even without a real key, no shipped file may embed an sk-... literal
    # (test files use obvious fake fixtures such as sk-test-..., so they are skipped here)
    for p in targets:
        if not p.is_file() or (ROOT / "server" / "tests") in p.parents:
            continue
        m = KEY_PATTERN.search(p.read_text(encoding="utf-8", errors="ignore"))
        assert m is None, f"key-like literal found in {p}"


def test_env_example_has_placeholder_only_and_gitignore_covers_env():
    example = keyvault.env_file_path().with_name(".env.example")
    assert example.is_file()
    vals = keyvault.parse_env_text(example.read_text(encoding="utf-8"))
    assert vals.get("LITMAP_API_KEY") == "sk-your-key-here"
    assert keyvault.build_settings(vals).enabled is False
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore and "!.env.example" in gitignore


def test_frontend_bundle_contains_no_key_or_key_input_in_backend_ui():
    js = "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "web" / "js").glob("*.js")))
    assert "LITMAP_API_KEY" not in js
    built = ROOT / "LitMap.html"
    if built.is_file():
        text = built.read_text(encoding="utf-8", errors="ignore")
        assert "LITMAP_API_KEY" not in text
        assert not KEY_PATTERN.search(text)


def test_strategy_endpoints_never_echo_the_key(db_path):
    key = "sk-test-ABCDEFGHIJKLMNOPQRSTUV"
    settings = Settings(
        provider="deepseek", base_url="https://example.invalid/v1", model="deepseek-chat",
        daily_call_cap=5, daily_spend_cap=1.0, rate_per_minute=5, timeout_seconds=5,
        price_in_per_1k=0.001, price_out_per_1k=0.002, api_key=key,
    )
    app = create_app(db_path, llm_settings=settings)
    with TestClient(app) as c:
        token = c.post("/api/projects", json={"name": "Leak test"}).json()["token"]
        headers = {"Authorization": "Bearer " + token}
        for path in ("/api/strategy/status", "/api/strategy/presets"):
            resp = c.get(path, headers=headers)
            assert resp.status_code == 200
            assert key not in resp.text
        resp = c.post("/api/strategy/generate", json={"question": "bird connectivity", "offline": True}, headers=headers)
        assert resp.status_code == 200 and key not in resp.text
        # the settings object kept in app state is never serialized by the status endpoint
        assert "api_key" not in resp.json()
