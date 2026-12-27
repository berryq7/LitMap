"""Phase 2A-4 / 2A-5 tests: labels, server-side blinding, progress, reveal,
adjudication and the fixed final-included-set contract."""

from server import db

WOS_POOL = (
    "FN SCOPUS\nVR 1.0\n"
    "PT J\nTI Paper one\nPY 2020\nSO Journal A\nDI 10.1/one\nAB Abstract one.\nDE kw1; kw2\nER\n\n"
    "PT J\nTI Paper two\nPY 2021\nSO Journal B\nDI 10.1/two\nAB Abstract two.\nDE kw3\nER\n\n"
    "PT J\nTI Paper three\nPY 2022\nSO Journal C\nDI 10.1/three\nAB Abstract three.\nER\n\nEF\n"
)


def _setup(client, with_pool=True):
    created = client.post("/api/projects", json={"name": "Screening study"}).json()
    joined = client.post(
        "/api/rooms/join", json={"code": created["room"]["code"], "nickname": "Alice"}
    ).json()
    h_a = {"Authorization": "Bearer " + created["token"]}
    h_b = {"Authorization": "Bearer " + joined["token"]}
    if with_pool:
        resp = client.post("/api/pool/import", json={"filename": "pool.txt", "text": WOS_POOL}, headers=h_a)
        assert resp.status_code == 200
    return created, joined, h_a, h_b


def test_label_endpoints_require_token(client):
    assert client.get("/api/progress").status_code == 401
    assert client.get("/api/labels/mine").status_code == 401
    assert client.get("/api/labels/A").status_code == 401
    assert client.get("/api/labels/all").status_code == 401
    assert client.put("/api/labels/R001", json={"decision": "Include"}).status_code == 401
    assert client.post("/api/lock", json={"locked": True}).status_code == 401
    assert client.post("/api/reveal").status_code == 401


def test_write_and_read_own_labels(client):
    _, _, h_a, h_b = _setup(client)
    resp = client.put(
        "/api/labels/R001",
        json={"decision": "Include", "reason": "", "note": "fits", "at": "2026-01-01T10:00:00.000Z"},
        headers=h_a,
    )
    assert resp.status_code == 200
    assert resp.json()["applied"] is True
    assert resp.json()["label"]["decision"] == "Include"
    assert resp.json()["label"]["note"] == "fits"

    mine_a = client.get("/api/labels/mine", headers=h_a).json()
    assert mine_a["role"] == "A"
    assert mine_a["labels"] == {"R001": {"decision": "Include", "reason": "", "note": "fits", "at": "2026-01-01T10:00:00Z"}}
    # B's own labels are still empty - A cannot see them.
    mine_b = client.get("/api/labels/mine", headers=h_b).json()
    assert mine_b["role"] == "B" and mine_b["labels"] == {}

    # A can read A's own endpoint; B cannot read A's before reveal.
    assert client.get("/api/labels/A", headers=h_a).status_code == 200
    assert client.get("/api/labels/A", headers=h_b).status_code == 403
    assert client.get("/api/labels/B", headers=h_b).status_code == 200
    assert client.get("/api/labels/B", headers=h_a).status_code == 403
    assert client.get("/api/labels/all", headers=h_a).status_code == 403
    assert client.get("/api/labels/all", headers=h_b).status_code == 403
    assert client.get("/api/labels/C", headers=h_a).status_code == 404


def test_label_write_is_scoped_to_caller_role(client):
    _, _, h_a, h_b = _setup(client)
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_a)
    client.put("/api/labels/R001", json={"decision": "Exclude", "note": "B note"}, headers=h_b)
    conn = db.connect(client.app.state.db_path)
    try:
        rows = conn.execute(
            "SELECT role, decision, note FROM labels WHERE record_id = 'R001' ORDER BY role"
        ).fetchall()
    finally:
        conn.close()
    assert [(r["role"], r["decision"], r["note"]) for r in rows] == [
        ("A", "Include", ""), ("B", "Exclude", "B note")
    ]


def test_label_validation_and_errors(client):
    _, _, h_a, _ = _setup(client)
    assert client.put("/api/labels/R001", json={"decision": "Maybe"}, headers=h_a).status_code == 422
    assert client.put("/api/labels/R001", json={"decision": ""}, headers=h_a).status_code == 422
    assert client.put("/api/labels/R999", json={"decision": "Include"}, headers=h_a).status_code == 404


def test_same_role_last_write_wins_by_timestamp(client):
    _, _, h_a, _ = _setup(client)
    first = client.put(
        "/api/labels/R001", json={"decision": "Include", "note": "early", "at": "2026-01-02T10:00:00Z"}, headers=h_a
    )
    assert first.json()["applied"] is True
    # An older timestamp (other device) must not overwrite the newer label.
    stale = client.put(
        "/api/labels/R001", json={"decision": "Exclude", "note": "stale", "at": "2026-01-01T10:00:00Z"}, headers=h_a
    )
    assert stale.status_code == 200
    assert stale.json()["applied"] is False
    assert stale.json()["label"]["decision"] == "Include"
    # A newer timestamp overwrites.
    newer = client.put(
        "/api/labels/R001", json={"decision": "Exclude", "note": "newer", "at": "2026-01-03T10:00:00Z"}, headers=h_a
    )
    assert newer.json()["applied"] is True
    assert client.get("/api/labels/mine", headers=h_a).json()["labels"]["R001"]["decision"] == "Exclude"


def test_delete_own_label(client):
    _, _, h_a, h_b = _setup(client)
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_a)
    assert client.delete("/api/labels/R001", headers=h_a).status_code == 200
    assert client.get("/api/labels/mine", headers=h_a).json()["labels"] == {}
    # B deleting does not touch A's label.
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_a)
    client.delete("/api/labels/R001", headers=h_b)
    assert "R001" in client.get("/api/labels/mine", headers=h_a).json()["labels"]


def test_progress_counts_and_locks_are_shared(client):
    created, _, h_a, h_b = _setup(client)
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_a)
    client.put("/api/labels/R002", json={"decision": "Unclear"}, headers=h_a)
    client.put("/api/labels/R001", json={"decision": "Exclude"}, headers=h_b)

    p = client.get("/api/progress", headers=h_b).json()
    assert p["total"] == 3
    assert p["labeled"] == {"A": 2, "B": 1}
    assert p["locked"] == {"A": False, "B": False}
    assert p["revealed"] is False and p["revealed_at"] is None
    assert p["pool_count"] == 3
    assert p["pool_fingerprint"].endswith("-3")

    # Locking does not reveal while only one role is locked.
    lock = client.post("/api/lock", json={"locked": True}, headers=h_a)
    assert lock.status_code == 200
    p = lock.json()
    assert p["locked"] == {"A": True, "B": False}
    assert p["revealed"] is False

    # A locked role cannot edit its labels; the other role still can.
    assert client.put("/api/labels/R003", json={"decision": "Include"}, headers=h_a).status_code == 403
    assert client.delete("/api/labels/R001", headers=h_a).status_code == 403
    assert client.put("/api/labels/R003", json={"decision": "Include"}, headers=h_b).status_code == 200

    # Unlock restores editing.
    assert client.post("/api/lock", json={"locked": False}, headers=h_a).json()["locked"]["A"] is False
    assert client.put("/api/labels/R003", json={"decision": "Include"}, headers=h_a).status_code == 200


def test_lock_role_permissions(client):
    _, _, h_a, h_b = _setup(client)
    # Participant cannot lock/unlock A.
    assert client.post("/api/lock", json={"locked": True, "role": "A"}, headers=h_b).status_code == 403
    assert client.post("/api/lock", json={"locked": True, "role": "X"}, headers=h_b).status_code == 422
    # Initiator may lock either role.
    resp = client.post("/api/lock", json={"locked": True, "role": "B"}, headers=h_a)
    assert resp.status_code == 200 and resp.json()["locked"]["B"] is True
    # Initiator locking B does not reveal (A not locked).
    assert resp.json()["revealed"] is False


def test_both_locked_auto_reveals_and_unblinds_both_sets(client):
    _, _, h_a, h_b = _setup(client)
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_a)
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_b)
    client.put("/api/labels/R002", json={"decision": "Exclude"}, headers=h_a)
    client.put("/api/labels/R002", json={"decision": "Unclear"}, headers=h_b)

    assert client.post("/api/lock", json={"locked": True}, headers=h_a).json()["revealed"] is False
    final = client.post("/api/lock", json={"locked": True}, headers=h_b).json()
    assert final["revealed"] is True
    assert final["revealed_at"]

    # After reveal, both roles can read both label sets.
    for headers in (h_a, h_b):
        assert client.get("/api/labels/A", headers=headers).json()["labels"]["R001"]["decision"] == "Include"
        assert client.get("/api/labels/B", headers=headers).json()["labels"]["R002"]["decision"] == "Unclear"
        all_labels = client.get("/api/labels/all", headers=headers).json()
        assert all_labels["revealed"] is True
        assert all_labels["labels"]["A"]["R002"]["decision"] == "Exclude"
        assert all_labels["labels"]["B"]["R001"]["decision"] == "Include"
        assert set(all_labels["labels"]) == {"A", "B"}

    # Labels are frozen after reveal, even after unlocking/locking.
    assert client.put("/api/labels/R003", json={"decision": "Include"}, headers=h_a).status_code == 403
    assert client.put("/api/labels/R003", json={"decision": "Include"}, headers=h_b).status_code == 403
    assert client.post("/api/lock", json={"locked": True}, headers=h_a).status_code == 409


def test_initiator_can_unblind_before_both_lock(client):
    _, _, h_a, h_b = _setup(client)
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_a)
    client.put("/api/labels/R001", json={"decision": "Exclude"}, headers=h_b)

    assert client.post("/api/reveal", headers=h_b).status_code == 403  # participant cannot unblind
    resp = client.post("/api/reveal", headers=h_a)
    assert resp.status_code == 200
    data = resp.json()
    assert data["revealed"] is True
    assert data["labels"]["A"]["R001"]["decision"] == "Include"
    assert data["labels"]["B"]["R001"]["decision"] == "Exclude"
    assert data["progress"]["revealed"] is True
    # Idempotent.
    assert client.post("/api/reveal", headers=h_a).status_code == 200
    assert client.get("/api/progress", headers=h_b).json()["revealed"] is True


def test_arbitration_is_initiator_only_after_reveal(client):
    _, _, h_a, h_b = _setup(client)
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_a)
    client.put("/api/labels/R001", json={"decision": "Exclude"}, headers=h_b)

    # Before reveal: not accessible at all.
    assert client.get("/api/arbitration", headers=h_a).status_code == 403
    assert client.put("/api/arbitration/R001", json={"decision": "Include"}, headers=h_a).status_code == 403

    client.post("/api/reveal", headers=h_a)
    # After reveal both members can read arbitration (read-only for B).
    assert client.get("/api/arbitration", headers=h_b).status_code == 200
    assert client.put("/api/arbitration/R001", json={"decision": "Include", "reason": "x"}, headers=h_b).status_code == 403

    resp = client.put(
        "/api/arbitration/R001", json={"decision": "Include", "reason": "reported field data"}, headers=h_a
    )
    assert resp.status_code == 200
    arb = resp.json()["arbitration"]
    assert arb["decision"] == "Include"
    assert arb["by"] == "Screener A"
    assert arb["reason"] == "reported field data"
    assert arb["at"]

    saved = client.get("/api/arbitration", headers=h_a).json()["arbitration"]
    assert saved["R001"]["decision"] == "Include"
    # B sees the same arbitration record.
    seen_b = client.get("/api/arbitration", headers=h_b).json()["arbitration"]
    assert seen_b["R001"]["decision"] == "Include"
    assert seen_b["R001"]["reason"] == "reported field data"

    assert client.put("/api/arbitration/R001", json={"decision": "Bogus"}, headers=h_a).status_code == 422
    assert client.put("/api/arbitration/R999", json={"decision": "Include"}, headers=h_a).status_code == 404
    # Overwrite updates the same row.
    client.put("/api/arbitration/R001", json={"decision": "Exclude", "reason": "no data"}, headers=h_a)
    saved = client.get("/api/arbitration", headers=h_a).json()["arbitration"]
    assert saved["R001"]["decision"] == "Exclude" and saved["R001"]["reason"] == "no data"


def test_final_export_contract(client):
    _, _, h_a, h_b = _setup(client)
    # R001: both Include -> included without arbitration.
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_a)
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_b)
    # R002: A Exclude, B Include -> arbitrated Include -> included with reason.
    client.put("/api/labels/R002", json={"decision": "Exclude"}, headers=h_a)
    client.put("/api/labels/R002", json={"decision": "Include"}, headers=h_b)
    # R003: both Exclude -> excluded.
    client.put("/api/labels/R003", json={"decision": "Exclude"}, headers=h_a)
    client.put("/api/labels/R003", json={"decision": "Exclude"}, headers=h_b)

    # Not available before reveal and to participants.
    assert client.get("/api/export/final", headers=h_a).status_code == 403
    client.post("/api/reveal", headers=h_a)
    assert client.get("/api/export/final", headers=h_b).status_code == 200

    client.put("/api/arbitration/R002", json={"decision": "Include", "reason": "full text checked"}, headers=h_a)
    resp = client.get("/api/export/final", headers=h_a)
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 2
    assert [r["rec_id"] for r in data["records"]] == ["R001", "R002"]

    contract = {"rec_id", "title", "abstract", "year", "journal", "doi", "author_keywords", "final_decision", "arbitration_reason"}
    for rec in data["records"]:
        assert set(rec) == contract
        assert rec["final_decision"] == "Include"
    r1, r2 = data["records"]
    assert r1["title"] == "Paper one" and r1["year"] == 2020 and r1["journal"] == "Journal A"
    assert r1["doi"] == "10.1/one" and r1["abstract"] == "Abstract one."
    assert r1["author_keywords"] == "kw1; kw2"
    assert r1["arbitration_reason"] == ""
    assert r2["title"] == "Paper two"
    assert r2["abstract"] == "Abstract two."
    assert r2["author_keywords"] == "kw3"
    assert r2["arbitration_reason"] == "full text checked"

    # An unresolved disagreement (no arbitration) is not included.
    client.put("/api/labels/R001", json={"decision": "Include"}, headers=h_a)
    conn = db.connect(client.app.state.db_path)
    try:
        with conn:
            conn.execute("DELETE FROM arbitration WHERE record_id = 'R002'")
    finally:
        conn.close()
    data = client.get("/api/export/final", headers=h_a).json()
    assert [r["rec_id"] for r in data["records"]] == ["R001"]


def test_final_export_includes_arbitrated_unclear_to_include(client):
    _, _, h_a, h_b = _setup(client)
    client.put("/api/labels/R001", json={"decision": "Unclear"}, headers=h_a)
    client.put("/api/labels/R001", json={"decision": "Unclear"}, headers=h_b)
    client.post("/api/reveal", headers=h_a)
    assert client.get("/api/export/final", headers=h_a).json()["count"] == 0
    client.put("/api/arbitration/R001", json={"decision": "Include", "reason": "resolved"}, headers=h_a)
    data = client.get("/api/export/final", headers=h_a).json()
    assert data["count"] == 1
    assert data["records"][0]["arbitration_reason"] == "resolved"
