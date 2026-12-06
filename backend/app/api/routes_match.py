"""REST API endpoints for matches, custom match creation, team strength rating conversion, and tr.query()."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.engine.strength_model import compute_lambdas_from_team_ratings
from app.schemas.match_schema import (
    CustomMatchCreateRequest,
    MatchControlRequest,
    MatchEventCreateRequest,
    MatchFullStateResponse,
    MatchSummary,
    TeamStrengthConvertRequest,
    TeamStrengthConvertResponse,
    TrajectoryQueryResult,
)
from app.services.live_feed_ingestor import live_match_manager

router = APIRouter(prefix="/api/v1", tags=["matches"])


@router.get("/matches", response_model=list[MatchSummary])
async def list_matches() -> list[MatchSummary]:
    """List all live, classic replay, custom, and external matches."""
    return live_match_manager.list_summaries()


@router.post("/matches/sync-external", response_model=list[MatchSummary])
async def sync_external_live_matches() -> list[MatchSummary]:
    """Sync live fixtures from API-Football or public scoreboard feed."""
    return await live_match_manager.sync_external_matches()


@router.post("/matches/custom", response_model=MatchFullStateResponse)
async def create_custom_match(payload: CustomMatchCreateRequest) -> MatchFullStateResponse:
    """Create a user-tracked custom match from pre-match xG or Attack/Defense team ratings."""
    return await live_match_manager.create_custom_match(payload)


@router.post("/strength/convert", response_model=TeamStrengthConvertResponse)
async def convert_team_strength_ratings(payload: TeamStrengthConvertRequest) -> TeamStrengthConvertResponse:
    """Convert pure football Attack & Defense ratings (1–100) into pre-match expected goals."""
    return compute_lambdas_from_team_ratings(
        home_attack=payload.home_attack,
        home_defense=payload.home_defense,
        away_attack=payload.away_attack,
        away_defense=payload.away_defense,
        home_advantage=payload.home_advantage,
    )


@router.get("/matches/{match_id}/state", response_model=MatchFullStateResponse)
async def get_match_state(match_id: str) -> MatchFullStateResponse:
    """Fetch complete match state, 0'->t' Probability Ribbon, event markers, and 11x11 matrix."""
    state = await live_match_manager.get_full_state_cached(match_id)
    if state is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return state


@router.get("/matches/{match_id}/query", response_model=TrajectoryQueryResult)
async def query_match_trajectory(
    match_id: str,
    minute: float = Query(..., ge=0.0, le=130.0),
    home_goals: int | None = Query(default=None, ge=0, le=15),
    away_goals: int | None = Query(default=None, ge=0, le=15),
    home_reds: int | None = Query(default=None, ge=0, le=5),
    away_reds: int | None = Query(default=None, ge=0, le=5),
    added_time: int | None = Query(default=None, ge=0, le=25),
) -> TrajectoryQueryResult:
    """Execute tr.query(minute, ...) directly for historical scrubbing or custom parameters."""
    res = await live_match_manager.query_match_minute(
        match_id=match_id,
        minute=minute,
        home_goals=home_goals,
        away_goals=away_goals,
        home_reds=home_reds,
        away_reds=away_reds,
        added_time=added_time,
    )
    if res is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return res


@router.post("/matches/{match_id}/events", response_model=MatchFullStateResponse)
async def log_match_event(
    match_id: str,
    payload: MatchEventCreateRequest,
) -> MatchFullStateResponse:
    """Inject a live Goal or Red Card event into a match and broadcast the swing."""
    updated = await live_match_manager.add_live_event(match_id, payload)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return updated


@router.post("/matches/{match_id}/control", response_model=MatchFullStateResponse)
async def control_match_playback(
    match_id: str,
    payload: MatchControlRequest,
) -> MatchFullStateResponse:
    """Control replay/live clock playback (play, pause, reset, seek, speed 1x/5x/10x)."""
    updated = await live_match_manager.control_match(match_id, payload)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return updated
