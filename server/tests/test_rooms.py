"""Phase 2A-2 tests: room creation, join, regenerate/revoke, auth and rate limiting."""

import hashlib
import re

from fastapi.testclient import TestClient

from server import db, security
from server.main import create_app


def _create(client, name="Bird study"):
    resp = client.post("/api/projects", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _join(client, code, nickname="Participant B"):
    return client.post("/api/rooms/join", json={"code": code, "nickname": nickname})


def test_create_project_returns_room_code_and_owner_token(client, db_path):
    data = _create(client)
    assert data["role"] == "A"
    assert data["token"].startswith("ltm_")
    assert re.fullmatch(r"\d{6,8}", data["room"]["code"])
    assert data["project"]["name"] == "Bird study"
    assert data["project"]["id"].startswith("P")
    assert data["member"] == {"role": "A", "nickname": "Screener A"}

    conn = db.connect(db_path)
    try:
        member = conn.execute("SELECT * FROM members WHERE project_id = ?", (data["project"]["id"],)).fetchone()
        room = conn.execute("SELECT * FROM rooms WHERE project_id = ?", (data["project"]["id"],)).fetchone()
    finally:
        conn.close()
    assert member["role"] == "A"
    assert member["token_hash"] == hashlib.sha256(data["token"].encode()).hexdigest()
    assert member["token_hash"] != data["token"]  # raw token never stored
    assert room["code"] == data["room"]["code"] and room["active"] == 1


def test_create_project_requires_name(client):
    resp = client.post("/api/projects", json={"name": "   "})
    assert resp.status_code == 422


def test_room_code_has_no_predictable_patterns():
    # Every generated code is 6-8 digits, unique, and not sequential/repeated/alternating.
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE rooms (code TEXT UNIQUE)")
    codes = set()
    for _ in range(200):
        code = security.generate_room_code(conn)
        assert re.fullmatch(r"\d{6,8}", code)
        assert not security._is_trivial_code(code)
        assert code not in codes
        codes.add(code)
        conn.execute("INSERT INTO rooms (code) VALUES (?)", (code,))
    for bad in ("123456", "654321", "111111", "121212", "99999999"):
        assert security._is_trivial_code(bad)
    assert security.is_valid_code_format("123456")
    assert security.is_valid_code_format("12345678")
    assert not security.is_valid_code_format("12345")
    assert not security.is_valid_code_format("123456789")
    assert not security.is_valid_code_format("12ab56")


def test_join_creates_participant_role_b(client, db_path):
    created = _create(client)
    resp = _join(client, created["room"]["code"], "Alice")
    assert resp.status_code == 200
    data = resp.json()
    assert data["role"] == "B"
    assert data["token"].startswith("ltm_")
    assert data["member"] == {"role": "B", "nickname": "Alice"}
    assert data["project"]["id"] == created["project"]["id"]

    conn = db.connect(db_path)
    try:
        roles = {r["role"]: r for r in conn.execute("SELECT * FROM members WHERE project_id = ?", (created["project"]["id"],))}
    finally:
        conn.close()
    assert roles["B"]["nickname"] == "Alice"
    assert roles["B"]["token_hash"] == hashlib.sha256(data["token"].encode()).hexdigest()
    assert roles["A"]["token_hash"] != roles["B"]["token_hash"]


def test_join_rejects_second_participant(client):
    created = _create(client)
    assert _join(client, created["room"]["code"], "First").status_code == 200
    second = _join(client, created["room"]["code"], "Second")
    assert second.status_code == 409


def test_join_requires_nickname(client):
    created = _create(client)
    resp = _join(client, created["room"]["code"], "   ")
    assert resp.status_code == 422


def test_join_invalid_or_unknown_code(client):
    assert _join(client, "000000").status_code == 404
    assert _join(client, "abc123").status_code == 404
    assert _join(client, "123").status_code == 404


def test_join_accepts_spaces_and_dashes(client):
    created = _create(client)
    raw = created["room"]["code"]
    pretty = raw[:3] + "-" + raw[3:]
    resp = _join(client, " " + pretty + " ")
    assert resp.status_code == 200


def test_initiator_can_view_room_and_members(client):
    created = _create(client)
    _join(client, created["room"]["code"], "Alice")
    headers = {"Authorization": "Bearer " + created["token"]}
    resp = client.get("/api/room", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["room"]["code"] == created["room"]["code"]
    assert [m["role"] for m in data["members"]] == ["A", "B"]
    assert data["members"][1]["nickname"] == "Alice"


def test_room_auth_required(client):
    assert client.get("/api/room").status_code == 401
    assert client.get("/api/room", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.post("/api/rooms/regenerate").status_code == 401
    assert client.post("/api/rooms/revoke").status_code == 401


def test_participant_cannot_manage_room(client):
    created = _create(client)
    joined = _join(client, created["room"]["code"], "Alice").json()
    headers = {"Authorization": "Bearer " + joined["token"]}
    assert client.get("/api/room", headers=headers).status_code == 403
    assert client.post("/api/rooms/regenerate", headers=headers).status_code == 403
    assert client.post("/api/rooms/revoke", headers=headers).status_code == 403


def test_regenerate_revokes_old_code(client):
    created = _create(client)
    headers = {"Authorization": "Bearer " + created["token"]}
    old_code = created["room"]["code"]
    resp = client.post("/api/rooms/regenerate", headers=headers)
    assert resp.status_code == 200
    new_code = resp.json()["code"]
    assert re.fullmatch(r"\d{6,8}", new_code)
    assert new_code != old_code
    assert _join(client, old_code, "Alice").status_code == 404
    assert _join(client, new_code, "Alice").status_code == 200


def test_revoke_closes_room(client):
    created = _create(client)
    headers = {"Authorization": "Bearer " + created["token"]}
    code = created["room"]["code"]
    resp = client.post("/api/rooms/revoke", headers=headers)
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "code": None}
    assert _join(client, code, "Alice").status_code == 404
    room = client.get("/api/room", headers=headers).json()
    assert room["room"]["code"] is None and room["room"]["active"] is False
    # Initiator can still issue a fresh code after revocation.
    again = client.post("/api/rooms/regenerate", headers=headers)
    assert again.status_code == 200
    assert _join(client, again.json()["code"], "Alice").status_code == 200


def test_join_rate_limit_returns_429(tmp_path):
    app = create_app(tmp_path / "rate.db", join_rate_limit=(3, 60))
    with TestClient(app) as c:
        created = _create(c)
        code = created["room"]["code"]
        for _ in range(3):
            assert _join(c, "999999", "Spammer").status_code == 404
        limited = _join(c, code, "Alice")
        assert limited.status_code == 429
        assert "Retry-After" in limited.headers
        # Even a valid code is blocked while the limiter window is full.
        assert _join(c, code, "Alice").status_code == 429


def test_tokens_are_unique_per_member(client):
    created = _create(client)
    joined = _join(client, created["room"]["code"], "Alice").json()
    assert created["token"] != joined["token"]
    assert len(created["token"]) >= 32
