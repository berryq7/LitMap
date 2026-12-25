"""Phase 2A-1 skeleton tests: health endpoint, schema, static frontend mount."""

import sqlite3

from server import db, main


def test_health_returns_ok(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == "litmap"
    assert body["version"] == main.APP_VERSION
    assert body["db"] == "ok"


def test_api_root_lists_health(client):
    resp = client.get("/api")
    assert resp.status_code == 200
    assert resp.json()["health"] == "/api/health"


def test_db_file_created_with_all_tables(db_path):
    db.init_db(db_path)
    assert db_path.exists()
    tables = set(db.list_tables(db_path))
    assert set(db.EXPECTED_TABLES).issubset(tables)
    assert db.ping(db_path) is True


def test_schema_user_version(db_path):
    db.init_db(db_path)
    conn = db.connect(db_path)
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()
    assert version == db.SCHEMA_VERSION


def test_init_db_is_idempotent(db_path):
    db.init_db(db_path)
    db.init_db(db_path)
    assert set(db.EXPECTED_TABLES).issubset(set(db.list_tables(db_path)))


def test_schema_checks_and_cascades(db_path):
    db.init_db(db_path)
    conn = db.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO projects (id, name, owner_token_hash, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            ("P1", "Test", "hash-owner", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        conn.execute(
            "INSERT INTO records (project_id, rec_id, seq, title) VALUES (?, ?, ?, ?)",
            ("P1", "R001", 0, "Title"),
        )
        conn.execute(
            "INSERT INTO labels (project_id, record_id, role, decision, at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("P1", "R001", "A", "Include", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        # Same-role cell is keyed by (project, record, role): a duplicate insert must fail.
        try:
            conn.execute(
                "INSERT INTO labels (project_id, record_id, role, decision, at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                ("P1", "R001", "A", "Exclude", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
            )
            raise AssertionError("duplicate (project, record, role) label should be rejected")
        except sqlite3.IntegrityError:
            pass
        # Invalid decision is rejected by CHECK constraint.
        try:
            conn.execute(
                "INSERT INTO labels (project_id, record_id, role, decision, at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                ("P1", "R002", "B", "Maybe", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
            )
            raise AssertionError("invalid decision should be rejected")
        except sqlite3.IntegrityError:
            pass
        # Deleting the project cascades to records and labels.
        conn.execute("DELETE FROM projects WHERE id = 'P1'")
        assert conn.execute("SELECT COUNT(*) FROM records").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM labels").fetchone()[0] == 0
    finally:
        conn.close()


def test_serves_standalone_frontend(client):
    for path in ("/", "/LitMap.html"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/html")
        assert "<title>LitMap" in resp.text
        assert "litmap_projects_v1" in resp.text  # offline localStorage mode is intact


def test_missing_frontend_returns_404_json(client, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "_static_frontend_path", lambda: tmp_path / "missing.html")
    resp = client.get("/")
    assert resp.status_code == 404
    assert "error" in resp.json()
