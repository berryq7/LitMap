"""Phase 2A-3 tests: shared project info, pool import/list and criteria sync."""

from server import db

WOS_TWO = (
    "FN SCOPUS\nVR 1.0\nPT J\nTI First paper\nPY 2021\nSO Journal A\nDI 10.1/a\n"
    "AB Some abstract here.\nDE birds; cities\nER\n\n"
    "PT J\nTI Second paper\nPY 2022\nSO Journal B\nDI 10.1/b\nAB Another abstract.\nER\n\n"
    "PT J\nTI First paper\nPY 2021\nSO Journal A\nDI 10.1/a\nAB Duplicate.\nER\n\nEF\n"
)


def _create(client, name="Shared study"):
    resp = client.post("/api/projects", json={"name": name, "description": "Initial"})
    assert resp.status_code == 201
    data = resp.json()
    return data, {"Authorization": "Bearer " + data["token"]}


def _join(client, code, nickname="Alice"):
    resp = client.post("/api/rooms/join", json={"code": code, "nickname": nickname})
    assert resp.status_code == 200
    data = resp.json()
    return data, {"Authorization": "Bearer " + data["token"]}


def test_project_requires_token(client):
    assert client.get("/api/project").status_code == 401
    assert client.get("/api/criteria").status_code == 401
    assert client.get("/api/pool").status_code == 401
    assert client.patch("/api/project", json={"name": "x"}).status_code == 401
    assert client.put("/api/criteria", json={}).status_code == 401
    assert client.post("/api/pool/import", json={"filename": "a.txt", "text": "x"}).status_code == 401


def test_both_roles_read_shared_project_and_empty_pool(client):
    created, h_a = _create(client)
    _, h_b = _join(client, created["room"]["code"])
    for headers in (h_a, h_b):
        resp = client.get("/api/project", headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["project"]["name"] == "Shared study"
        assert data["project"]["description"] == "Initial"
        assert data["criteria"] == {
            "inclusion": "", "exclusion": "", "keywords": [], "exclusionReasons": [], "updated_at": None
        }
        assert data["pool"]["count"] == 0
        assert data["pool"]["validation"]["uniqueCount"] == 0
        assert client.get("/api/pool", headers=headers).json()["records"] == []
        assert client.get("/api/criteria", headers=headers).json()["criteria"]["keywords"] == []


def test_initiator_can_rename_and_describe(client):
    created, h_a = _create(client)
    _, h_b = _join(client, created["room"]["code"])
    resp = client.patch("/api/project", json={"name": "Renamed", "description": "New desc"}, headers=h_a)
    assert resp.status_code == 200
    assert resp.json()["project"]["name"] == "Renamed"
    assert resp.json()["project"]["description"] == "New desc"
    # Participant sees the updated info.
    p = client.get("/api/project", headers=h_b).json()["project"]
    assert p["name"] == "Renamed" and p["description"] == "New desc"


def test_patch_project_validation(client):
    created, h_a = _create(client)
    assert client.patch("/api/project", json={"name": "   "}, headers=h_a).status_code == 422
    assert client.patch("/api/project", json={}, headers=h_a).status_code == 422
    assert client.patch("/api/project", json={"name": "x" * 201}, headers=h_a).status_code == 422
    assert client.patch("/api/project", json={"description": "x" * 2001}, headers=h_a).status_code == 422


def test_participant_cannot_modify_project_criteria_or_pool(client):
    created, h_a = _create(client)
    _, h_b = _join(client, created["room"]["code"])
    assert client.patch("/api/project", json={"name": "Hijack"}, headers=h_b).status_code == 403
    assert client.put("/api/criteria", json={"inclusion": "x"}, headers=h_b).status_code == 403
    resp = client.post("/api/pool/import", json={"filename": "a.txt", "text": WOS_TWO}, headers=h_b)
    assert resp.status_code == 403
    # Nothing changed.
    assert client.get("/api/project", headers=h_a).json()["project"]["name"] == "Shared study"
    assert client.get("/api/pool", headers=h_a).json()["records"] == []


def test_import_pool_stores_records_and_shares_with_both_roles(client, db_path):
    created, h_a = _create(client)
    _, h_b = _join(client, created["room"]["code"])
    resp = client.post("/api/pool/import", json={"filename": "pool.txt", "text": WOS_TWO}, headers=h_a)
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["pool"]["count"] == 2
    assert payload["pool"]["format"] == "WoS Plain Text"
    assert payload["pool"]["filename"] == "pool.txt"
    assert payload["pool"]["validation"]["rawCount"] == 3
    assert payload["pool"]["validation"]["uniqueCount"] == 2
    assert payload["pool"]["validation"]["duplicates"] == 1
    assert payload["pool"]["validation"]["missingAbstract"] == 0
    assert [r["rec_id"] for r in payload["records"]] == ["R001", "R002"]
    assert payload["records"][0]["title"] == "First paper"
    assert payload["records"][0]["year"] == 2021
    assert payload["records"][0]["abstract"] == "Some abstract here."
    assert payload["records"][0]["author_keywords"] == "birds; cities"

    # Participant reads the exact same shared pool.
    for headers in (h_a, h_b):
        pool = client.get("/api/pool", headers=headers).json()
        assert pool["records"] == payload["records"]
        assert pool["pool"] == payload["pool"]
        proj = client.get("/api/project", headers=headers).json()
        assert proj["pool"] == payload["pool"]

    conn = db.connect(db_path)
    try:
        rows = conn.execute("SELECT * FROM records WHERE project_id = ? ORDER BY seq", (created["project"]["id"],)).fetchall()
    finally:
        conn.close()
    assert len(rows) == 2
    assert rows[0]["rec_id"] == "R001" and rows[1]["seq"] == 1
    assert rows[0]["fingerprint"] == "10.1/a|first paper"


def test_import_pool_parity_with_core_js_validation(client):
    _, h_a = _create(client)
    resp = client.post("/api/pool/import", json={"filename": "sample.txt", "text": WOS_TWO}, headers=h_a)
    val = resp.json()["pool"]["validation"]
    # Same shape as core.importFile(...).validation
    assert set(val) == {"rawCount", "uniqueCount", "duplicates", "missingAbstract", "missingDoi", "fingerprint"}
    assert val["fingerprint"].endswith("-2")


def test_import_pool_rejects_bad_input(client):
    _, h_a = _create(client)
    citation = "Citation Report\nTimes Cited\n2020 5 3\n"
    resp = client.post("/api/pool/import", json={"filename": "cr.txt", "text": citation}, headers=h_a)
    assert resp.status_code == 422
    assert "Citation Report" in resp.json()["detail"]

    ris = client.post("/api/pool/import", json={"filename": "a.ris", "text": "TY  - JOUR"}, headers=h_a)
    assert ris.status_code == 422 and "RIS" in ris.json()["detail"]

    empty = client.post("/api/pool/import", json={"filename": "e.txt", "text": "  "}, headers=h_a)
    assert empty.status_code == 422

    no_records = client.post("/api/pool/import", json={"filename": "n.txt", "text": "FN x\nVR 1.0\nEF\n"}, headers=h_a)
    assert no_records.status_code == 422
    assert client.get("/api/pool", headers=h_a).json()["records"] == []


def test_reimport_pool_replaces_old_records(client, db_path):
    created, h_a = _create(client)
    client.post("/api/pool/import", json={"filename": "pool.txt", "text": WOS_TWO}, headers=h_a)
    csv_text = "Title,Year,DOI,Abstract\nOnly CSV paper,2023,10.5/csv,Abstract text\n"
    resp = client.post("/api/pool/import", json={"filename": "pool.csv", "text": csv_text}, headers=h_a)
    assert resp.status_code == 200
    data = resp.json()
    assert data["pool"]["format"] == "CSV"
    assert [r["rec_id"] for r in data["records"]] == ["R001"]
    assert data["records"][0]["title"] == "Only CSV paper"
    assert client.get("/api/pool", headers=h_a).json()["records"] == data["records"]

    conn = db.connect(db_path)
    try:
        count = conn.execute("SELECT COUNT(*) AS n FROM records WHERE project_id = ?", (created["project"]["id"],)).fetchone()["n"]
    finally:
        conn.close()
    assert count == 1


def test_reimport_pool_resets_labels_locks_and_reveal(client, db_path):
    created, h_a = _create(client)
    _, h_b = _join(client, created["room"]["code"])
    client.post("/api/pool/import", json={"filename": "pool.txt", "text": WOS_TWO}, headers=h_a)
    project_id = created["project"]["id"]
    conn = db.connect(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO labels (project_id, record_id, role, decision, at, updated_at) VALUES (?, 'R001', 'A', 'Include', 't', 't')",
                (project_id,),
            )
            conn.execute(
                "INSERT INTO labels (project_id, record_id, role, decision, at, updated_at) VALUES (?, 'R001', 'B', 'Exclude', 't', 't')",
                (project_id,),
            )
            conn.execute(
                "INSERT INTO arbitration (project_id, record_id, decision, by_name, at) VALUES (?, 'R001', 'Include', 'A', 't')",
                (project_id,),
            )
            conn.execute("UPDATE members SET locked = 1, locked_at = 't' WHERE project_id = ?", (project_id,))
            conn.execute("UPDATE projects SET revealed = 1, revealed_at = 't' WHERE id = ?", (project_id,))
    finally:
        conn.close()

    resp = client.post("/api/pool/import", json={"filename": "pool.txt", "text": WOS_TWO}, headers=h_a)
    assert resp.status_code == 200
    conn = db.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) AS n FROM labels WHERE project_id = ?", (project_id,)).fetchone()["n"] == 0
        assert conn.execute("SELECT COUNT(*) AS n FROM arbitration WHERE project_id = ?", (project_id,)).fetchone()["n"] == 0
        assert conn.execute("SELECT COUNT(*) AS n FROM members WHERE project_id = ? AND locked = 1", (project_id,)).fetchone()["n"] == 0
        proj = conn.execute("SELECT revealed, revealed_at FROM projects WHERE id = ?", (project_id,)).fetchone()
        assert proj["revealed"] == 0 and proj["revealed_at"] is None
    finally:
        conn.close()
    assert client.get("/api/project", headers=h_b).json()["project"]["revealed"] is False


def test_initiator_can_save_criteria_and_participant_reads_it(client):
    created, h_a = _create(client)
    _, h_b = _join(client, created["room"]["code"])
    body = {
        "inclusion": "Studies about urban birds.",
        "exclusion": "No field data.",
        "keywords": ["urban", "birds", " ", "connectivity"],
        "exclusionReasons": ["非实证研究", "无全文"],
    }
    resp = client.put("/api/criteria", json=body, headers=h_a)
    assert resp.status_code == 200
    crit = resp.json()["criteria"]
    assert crit["inclusion"] == "Studies about urban birds."
    assert crit["exclusion"] == "No field data."
    assert crit["keywords"] == ["urban", "birds", "connectivity"]  # blanks dropped
    assert crit["exclusionReasons"] == ["非实证研究", "无全文"]
    assert crit["updated_at"]

    b_view = client.get("/api/criteria", headers=h_b).json()["criteria"]
    assert b_view == crit
    assert client.get("/api/project", headers=h_b).json()["criteria"] == crit

    # A second save replaces the previous criteria.
    resp2 = client.put("/api/criteria", json={"inclusion": "Updated", "exclusion": "", "keywords": [], "exclusionReasons": []}, headers=h_a)
    assert resp2.json()["criteria"]["inclusion"] == "Updated"
    assert resp2.json()["criteria"]["keywords"] == []


def test_criteria_validation(client):
    _, h_a = _create(client)
    assert client.put("/api/criteria", json={"inclusion": "x" * 5001}, headers=h_a).status_code == 422
    assert client.put("/api/criteria", json={"keywords": ["x" * 121]}, headers=h_a).status_code == 422
    assert client.put("/api/criteria", json={"keywords": ["k"] * 201}, headers=h_a).status_code == 422
