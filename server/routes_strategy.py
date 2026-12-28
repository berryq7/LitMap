"""Backend-hosted AI endpoints (Phase 2B-1).

GET  /api/strategy/status   - safe status of the hosted model (never the key)
GET  /api/strategy/presets  - optional Ecology Preset Pack metadata
POST /api/strategy/generate - Research-Strategy Agent (strict JSON + verifier)

Members of a project authenticate with their member token. The shared API key
stays on the server; the frontend never sees it. Only the research question
(plus optional preset terms) is sent to the model - never literature records.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from . import auth, ecology_preset, strategy_agent

router = APIRouter(prefix="/api", tags=["strategy"])


class GenerateBody(BaseModel):
    question: str = ""
    preset: Optional[str] = None
    offline: bool = False
    # Optional WoS subject-area (WC=) scope limit. OFF by default; only honoured
    # when the ecology preset is enabled. It is a scope limit, not a topic term.
    wc_limit: bool = False


@router.get("/strategy/status")
def strategy_status(request: Request, member: dict = Depends(auth.current_member)) -> dict:
    client = request.app.state.llm_client
    return client.public_status()


@router.get("/strategy/presets")
def strategy_presets(member: dict = Depends(auth.current_member)) -> dict:
    return {"presets": [ecology_preset.public_info()]}


@router.post("/strategy/generate")
def strategy_generate(body: GenerateBody, request: Request, member: dict = Depends(auth.current_member)) -> dict:
    question = str(body.question or "").strip()
    if not question:
        raise HTTPException(status_code=422, detail="Research question is required.")
    client = request.app.state.llm_client
    actor = "member:" + str(member["id"])
    return strategy_agent.run_strategy_agent(
        client,
        question,
        preset=body.preset,
        actor=actor,
        force_offline=bool(body.offline),
        wc_limit=bool(body.wc_limit),
    )
