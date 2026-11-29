"""REST API endpoint for the Bilingual What-If Simulator Chatbot & Scenario Builder."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.chatbot.scenario_simulator import run_what_if_simulation
from app.schemas.whatif_schema import WhatIfQueryRequest, WhatIfSimulationResponse
from app.services.db_service import db_service
from app.services.live_feed_ingestor import live_match_manager

router = APIRouter(prefix="/api/v1", tags=["what-if"])


@router.post("/matches/{match_id}/what-if", response_model=WhatIfSimulationResponse)
async def simulate_what_if(
    match_id: str,
    payload: WhatIfQueryRequest,
) -> WhatIfSimulationResponse:
    """Evaluate a natural-language or slider-driven counterfactual What-If scenario."""
    match = live_match_manager.get_match(match_id)
    if match is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")

    engine = match.build_engine(include_future_scripted=False)
    current_state = match.current_state_snapshot()

    sim_response = await run_what_if_simulation(
        engine=engine,
        request=payload,
        current_minute=match.current_minute,
        current_state=current_state,
        home_team=match.home_team,
        away_team=match.away_team,
        home_short=match.home_short,
        away_short=match.away_short,
        added_time=match.added_time,
    )

    await db_service.log_what_if_query(
        match_id=match_id,
        question=sim_response.question,
        lang=payload.lang,
        intent_type=sim_response.scenario.intent_type,
        home_win_delta=sim_response.deltas.home_win,
    )
    return sim_response
