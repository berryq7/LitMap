"""LitMap FastAPI application (Phase 2A-1 skeleton).

One process serves both the JSON API and the standalone LitMap.html frontend on
a single port. Phase 2A-1 exposes only /api/health and the static frontend; the
collaboration endpoints are added step by step in 2A-2 .. 2A-5.

Run from the repository root:
    uvicorn server.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional, Tuple

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse

from . import db, keyvault, llm_client, routes_artifacts, routes_export, routes_map, routes_projects, routes_review, routes_rooms, routes_screen, routes_strategy, routes_themes, security

APP_VERSION = "2b-1"


def _static_frontend_path() -> Path:
    """Path of the built standalone frontend (LitMap.html) in the repo root."""
    return db.project_root() / "LitMap.html"


def create_app(
    db_path: Optional[Path | str] = None,
    join_rate_limit: Optional[Tuple[int, int]] = None,
    llm_settings: Optional[keyvault.Settings] = None,
    llm_transport=None,
) -> FastAPI:
    """Create the FastAPI app bound to a SQLite database file.

    Tests pass a temporary database path; production uses LITMAP_DB_PATH or the
    default server/data/litmap.db. join_rate_limit is (max_attempts, window_seconds)
    for POST /api/rooms/join, defaulting to (10, 60).

    llm_settings / llm_transport let tests inject a stub model instead of
    reading server/.env or calling a real endpoint.
    """
    resolved_db = Path(db_path) if db_path is not None else db.default_db_path()
    db.init_db(resolved_db)
    max_attempts, window_seconds = join_rate_limit or (10, 60)
    settings = llm_settings if llm_settings is not None else keyvault.load_settings()
    client = llm_client.LlmClient(settings, resolved_db, transport=llm_transport)

    app = FastAPI(
        title="LitMap API",
        version=APP_VERSION,
        description="Collaborative blind screening backend for LitMap (Phase 2A/2B).",
    )
    app.state.db_path = resolved_db
    app.state.join_limiter = security.RateLimiter(max_attempts, window_seconds)
    app.state.llm_client = client
    app.include_router(routes_rooms.router)
    app.include_router(routes_projects.router)
    app.include_router(routes_screen.router)
    app.include_router(routes_strategy.router)
    app.include_router(routes_map.router)
    app.include_router(routes_review.router)
    app.include_router(routes_artifacts.router)
    app.include_router(routes_themes.router)
    app.include_router(routes_export.router)

    @app.get("/api/health")
    def health() -> JSONResponse:
        ok = db.ping(app.state.db_path)
        payload = {
            "status": "ok" if ok else "error",
            "service": "litmap",
            "version": APP_VERSION,
            "db": "ok" if ok else "unavailable",
        }
        return JSONResponse(payload, status_code=200 if ok else 503)

    @app.get("/api", include_in_schema=False)
    def api_root() -> dict:
        return {"service": "litmap", "version": APP_VERSION, "health": "/api/health", "docs": "/docs"}

    def _frontend_response() -> FileResponse | JSONResponse:
        frontend = _static_frontend_path()
        if not frontend.is_file():
            return JSONResponse(
                {"error": "LitMap.html not found. Run `python3 web/build.py` first."},
                status_code=404,
            )
        return FileResponse(frontend, media_type="text/html; charset=utf-8")

    @app.get("/", include_in_schema=False)
    def index():
        return _frontend_response()

    @app.get("/LitMap.html", include_in_schema=False)
    def standalone_frontend():
        return _frontend_response()

    return app


app = create_app()


if __name__ == "__main__":  # pragma: no cover - manual launch helper
    import uvicorn

    host = os.environ.get("LITMAP_HOST", "127.0.0.1")
    port = int(os.environ.get("LITMAP_PORT", "8000"))
    uvicorn.run("server.main:app", host=host, port=port)
