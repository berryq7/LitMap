"""Layer B tests: reversible reveal (unreveal), solo-first projects, and the
advisory AI review-hint advisor."""

import json

from fastapi.testclient import TestClient

from server import db, review_advisor
from server.keyvault import Settings
from server.llm_client import LlmClient
from server.main import create_app

FAKE_KEY = "sk-test-0123456789abcdef"

WOS_POOL = (
    "FN SCOPUS\nVR 1.0\n"
    "PT J\nTI Paper one\nPY 2020\nSO Journal A\nDI 10.1/one\nAB Abstract one.\nDE kw1; kw2\nER\n\n"
    "PT J\nTI Paper two\nPY 2021\nSO Journal B\nDI 10.1/two\nAB Abstract two.\nDE kw3\nER\n\n"
    "PT J\nTI Paper three\nPY 2022\nSO Journal C\nDI 10.1/three\nAB Abstract three.\nER\n\nEF\n"
)


def _settings(**kw):
    base = dict(
        provider="deepseek",
        base_url="https://example.invalid/v1",
        model="deepseek-chat",
        daily_call_cap=50,
        daily_spend_cap=5.0,
        rate_per_minute=50,
        timeout_seconds=5,
        price_in_per_1k=0.001,
        price_out_per_1k=0.002,
        api_key=FAKE_KEY,
    )
    base.update(kw)
    return Settings(**base)


class ScriptedTransport:
    def __init__(self, contents):
        self.contents = list(contents)
        self.calls = []

    def __call__(self, url, headers, payload, timeout):
        self.calls.append({"url": url, "payload": json.loads(json.dumps(payload))})
        content = self.contents.pop(0) if self.contents else "{}"
        return {"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 10, "completion_tokens": 10}}


def _create_collab(client, name="Screening study"):
    created = client.post("/api/projects", json={"name": name}).json()
    joined = client.post("/api/rooms/join", json={"code": created["room"]["code"], "nickname": "Alice"}).json()
    h_a = {"Authorization": "Bearer " + created["token"]}
    h_b = {"Authorization": "Bearer " + joined["token"]}
    return created, joined, h_a, h_b


def _import(client, h_a):
    resp = client.post("/api/pool/import", json={"filename": "pool.txt", "text": WOS_POOL}, headers=h_a)
    assert resp.status_code == 200
    return resp


# ---------- B1: reversible reveal ----------


def test_unreveal_is_initiator_only(client):
    created, joined, h_a, h_b = _create_collab(client)
    _import(client, h_a)
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_a)
    client.put("/api/labels/R001", json={"decision": "Exclude"}, headers=h_b)
    client.post("/api/reveal", headers=h_a)

    assert client.post("/api/unreveal").status_code == 401
    assert client.post("/api/unreveal", headers=h_b).status_code == 403
    resp = client.post("/api/unreveal", headers=h_a)
    assert resp.status_code == 200
    data = resp.json()
    assert data["revealed"] is False
    assert data["progress"]["revealed"] is False
    assert data["progress"]["locked"] == {"A": False, "B": False}
    assert data["labels"]["A"]["R001"]["decision"] == "Include"
    assert data["labels"]["B"]["R001"]["decision"] == "Exclude"


def test_unreveal_unfreezes_labels_and_restores_blinding(client):
    created, joined, h_a, h_b = _create_collab(client)
    _import(client, h_a)
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_a)
    client.put("/api/labels/R001", json={"decision": "Exclude"}, headers=h_b)
    client.post("/api/lock", json={"locked": True}, headers=h_a)
    client.post("/api/lock", json={"locked": True}, headers=h_b)

    assert client.get("/api/labels/A", headers=h_b).status_code == 200  # revealed after both locked
    client.post("/api/unreveal", headers=h_a)

    # labels are editable again
    assert client.put("/api/labels/R001", json={"decision": "Unclear"}, headers=h_a).status_code == 200
    # blinding is restored: the other role's labels are 403 again
    assert client.get("/api/labels/A", headers=h_b).status_code == 403
    assert client.get("/api/labels/B", headers=h_a).status_code == 403
    assert client.get("/api/labels/all", headers=h_a).status_code == 403

    # and the project can be re-revealed
    assert client.post("/api/reveal", headers=h_a).json()["revealed"] is True


# ---------- B2: solo-first projects ----------


def test_solo_project_has_no_room_and_is_revealed(client, db_path):
    resp = client.post("/api/projects", json={"name": "Solo study", "solo": True})
    assert resp.status_code == 201
    data = resp.json()
    assert data["role"] == "A"
    assert data["room"] == {"code": None}
    assert data["project"]["revealed"] is True

    conn = db.connect(db_path)
    try:
        rooms = conn.execute("SELECT * FROM rooms WHERE project_id = ?", (data["project"]["id"],)).fetchall()
        project = conn.execute("SELECT revealed, revealed_at FROM projects WHERE id = ?", (data["project"]["id"],)).fetchone()
        members = conn.execute("SELECT role FROM members WHERE project_id = ?", (data["project"]["id"],)).fetchall()
    finally:
        conn.close()
    assert rooms == []
    assert project["revealed"] == 1 and project["revealed_at"]
    assert [m["role"] for m in members] == ["A"]


def test_solo_a_only_labels_become_final(client):
    created = client.post("/api/projects", json={"name": "Solo", "solo": True}).json()
    h_a = {"Authorization": "Bearer " + created["token"]}
    _import(client, h_a)
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_a)
    client.put("/api/labels/R002", json={"decision": "Include"}, headers=h_a)
    client.put("/api/labels/R003", json={"decision": "Exclude"}, headers=h_a)

    resp = client.get("/api/export/final", headers=h_a)
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 2
    assert [r["rec_id"] for r in data["records"]] == ["R001", "R002"]
    # contract fields unchanged
    assert set(data["records"][0]) == {"rec_id", "title", "abstract", "year", "journal", "doi", "author_keywords", "final_decision", "arbitration_reason"}
    # map data is reachable for a solo project
    assert client.get("/api/map/data", headers=h_a).status_code == 200


def test_solo_reimport_keeps_revealed(client):
    created = client.post("/api/projects", json={"name": "Solo", "solo": True}).json()
    h_a = {"Authorization": "Bearer " + created["token"]}
    _import(client, h_a)
    _import(client, h_a)  # re-import must not drop the solo reveal state
    assert client.get("/api/progress", headers=h_a).json()["revealed"] is True
    assert client.get("/api/export/final", headers=h_a).status_code == 200


def test_two_person_a_only_label_is_not_final(client):
    created, joined, h_a, h_b = _create_collab(client)
    _import(client, h_a)
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_a)  # A only
    client.put("/api/labels/R002", json={"decision": "Include"}, headers=h_a)
    client.put("/api/labels/R002", json={"decision": "Include"}, headers=h_b)  # both agree
    client.post("/api/reveal", headers=h_a)

    data = client.get("/api/export/final", headers=h_a).json()
    # R001 is NOT final (A-only in a two-person project); R002 is (a == b).
    assert [r["rec_id"] for r in data["records"]] == ["R002"]


def test_join_solo_resets_reveal_and_locks(client, db_path):
    created = client.post("/api/projects", json={"name": "Solo", "solo": True}).json()
    h_a = {"Authorization": "Bearer " + created["token"]}
    pid = created["project"]["id"]
    code = client.post("/api/rooms/regenerate", headers=h_a).json()["code"]

    # defensively simulate a stale lock on A
    conn = db.connect(db_path)
    try:
        with conn:
            conn.execute("UPDATE members SET locked = 1, locked_at = '2026-01-01T00:00:00Z' WHERE project_id = ?", (pid,))
    finally:
        conn.close()

    joined = client.post("/api/rooms/join", json={"code": code, "nickname": "Alice"})
    assert joined.status_code == 200
    assert joined.json()["project"]["revealed"] is False

    conn = db.connect(db_path)
    try:
        project = conn.execute("SELECT revealed, revealed_at FROM projects WHERE id = ?", (pid,)).fetchone()
        members = conn.execute("SELECT role, locked FROM members WHERE project_id = ? ORDER BY role", (pid,)).fetchall()
    finally:
        conn.close()
    assert project["revealed"] == 0 and project["revealed_at"] is None
    assert [(m["role"], m["locked"]) for m in members] == [("A", 0), ("B", 0)]


# ---------- B3: advisory review hints ----------


def test_verify_hints_drops_invalid_and_decision_keys():
    known = ["R001", "R002", "R003"]
    good = {"hints": [{"rec_id": "R001", "reason": "abstract mentions a new method"}]}
    v = review_advisor.verify_hints(good, known)
    assert v["ok"] is True and v["hints"] == [{"rec_id": "R001", "reason": "abstract mentions a new method"}]

    v = review_advisor.verify_hints(
        {"hints": [
            {"rec_id": "R999", "reason": "unknown"},
            {"rec_id": "R001", "reason": "first"},
            {"rec_id": "R001", "reason": "duplicate"},
            {"rec_id": "R002", "reason": ""},
            {"rec_id": "R003", "reason": "ok", "decision": "Exclude"},
            {"rec_id": "R003", "reason": "ok", "label": "Include"},
            {"rec_id": "R002", "reason": "ok", "verdict": "Unclear"},
        ]},
        known,
    )
    assert v["ok"] is False
    assert v["hints"] == [{"rec_id": "R001", "reason": "first"}]
    issues = " ".join(v["issues"])
    assert "unknown" in issues and "duplicate" in issues and "empty" in issues and "decision" in issues


def _solo_with_pool(client):
    created = client.post("/api/projects", json={"name": "Solo", "solo": True}).json()
    h_a = {"Authorization": "Bearer " + created["token"]}
    _import(client, h_a)
    return created, h_a


def _app_with_model(db_path, contents, **kw):
    transport = ScriptedTransport(contents)
    app = create_app(db_path, llm_settings=_settings(**kw), llm_transport=transport)
    return app, transport


def test_review_hints_endpoint_returns_verified_hints_and_writes_nothing(db_path):
    app, transport = _app_with_model(db_path, [json.dumps({"hints": [{"rec_id": "R001", "reason": "review the method"}]})])
    with TestClient(app) as c:
        created, h_a = _solo_with_pool(c)
        resp = c.post("/api/review/hints", json={}, headers=h_a)
        assert resp.status_code == 200
        body = resp.json()
        assert body["source"] == "llm"
        assert body["hints"] == [{"rec_id": "R001", "reason": "review the method"}]
        assert "decision" not in json.dumps(body["hints"])
        assert FAKE_KEY not in resp.text

        # no writes to labels / arbitration / projects / final set
        conn = db.connect(c.app.state.db_path)
        try:
            assert conn.execute("SELECT COUNT(*) AS n FROM labels").fetchone()["n"] == 0
            assert conn.execute("SELECT COUNT(*) AS n FROM arbitration").fetchone()["n"] == 0
        finally:
            conn.close()
        assert c.get("/api/export/final", headers=h_a).json()["count"] == 0

        # model input carries only criteria + this project's records
        user_msg = transport.calls[0]["payload"]["messages"][1]["content"]
        payload = json.loads(user_msg)
        assert set(payload["records"][0]) == {"rec_id", "title", "abstract", "author_keywords"}
        assert "api_key" not in user_msg.lower()


def test_review_hints_drops_decision_hint_and_retries(db_path):
    bad = json.dumps({"hints": [{"rec_id": "R001", "reason": "x", "decision": "Exclude"}, {"rec_id": "R002", "reason": "fine"}]})
    good = json.dumps({"hints": [{"rec_id": "R002", "reason": "fine"}]})
    app, transport = _app_with_model(db_path, [bad, good])
    with TestClient(app) as c:
        _, h_a = _solo_with_pool(c)
        body = c.post("/api/review/hints", json={}, headers=h_a).json()
        assert body["source"] == "llm"
        assert body["hints"] == [{"rec_id": "R002", "reason": "fine"}]
        assert body["verification"]["attempts"] == 2
        assert body["verification"]["corrected"] is True
        assert len(transport.calls) == 2


def test_review_hints_offline_fallback_is_actionable(db_path):
    # model not configured -> offline fallback with an actionable Chinese message
    app = create_app(db_path, llm_settings=Settings())
    with TestClient(app) as c:
        _, h_a = _solo_with_pool(c)
        body = c.post("/api/review/hints", json={}, headers=h_a).json()
        assert body["source"] == "offline"
        assert body["hints"] == []
        assert "离线模式" in body["message"]
        assert "LITMAP_RATE_PER_MINUTE" in body["message"]

    # explicit offline flag also returns the fallback without calling the model
    app2, transport = _app_with_model(db_path, [])
    with TestClient(app2) as c:
        _, h_a = _solo_with_pool(c)
        body = c.post("/api/review/hints", json={"offline": True}, headers=h_a).json()
        assert body["source"] == "offline"
        assert "离线模式" in body["message"]
        assert transport.calls == []


def test_review_hints_available_to_members(client):
    created, joined, h_a, h_b = _create_collab(client)
    _import(client, h_a)
    assert client.post("/api/review/hints", json={}).status_code == 401
    assert client.post("/api/review/hints", json={"offline": True}, headers=h_b).status_code == 200
    assert client.post("/api/review/hints", json={"offline": True}, headers=h_a).status_code == 200
