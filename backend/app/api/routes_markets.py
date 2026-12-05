"""REST API endpoints for Derived Markets, +EV/Kelly, Tactical Shot-Map, Bayesian Stats, WPA, and Knockout."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.schemas.analytics_schema import (
    KnockoutUpdateRequest,
    MatchAnalyticsResponse,
    MatchMarketsResponse,
)
from app.schemas.match_schema import LiveTacticalStats, MatchFullStateResponse
from app.services.live_feed_ingestor import live_match_manager

router = APIRouter(prefix="/api/v1", tags=["markets-analytics"])


@router.get("/matches/{match_id}/markets", response_model=MatchMarketsResponse)
async def get_match_markets(
    match_id: str,
    kelly_fraction: float = Query(default=0.25, ge=0.05, le=1.0),
) -> MatchMarketsResponse:
    """Return full derived live markets, Asian Handicaps, Goal Timing, Fair Odds, +EV%, and Kelly sizing."""
    match = live_match_manager.get_match(match_id)
    if match is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return match.to_markets(kelly_fraction=kelly_fraction)


@router.get("/matches/{match_id}/analytics", response_model=MatchAnalyticsResponse)
async def get_match_analytics(match_id: str) -> MatchAnalyticsResponse:
    """Return Attack Momentum Wave, Pitch xG Shot-Map, Bayesian Live Stats, Player WPA, and Knockout breakdown."""
    match = live_match_manager.get_match(match_id)
    if match is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return match.to_analytics()


@router.post("/matches/{match_id}/stats", response_model=MatchFullStateResponse)
async def update_match_live_stats(
    match_id: str,
    payload: LiveTacticalStats,
) -> MatchFullStateResponse:
    """Update live match stats (xG, shots, possession, big chances) to trigger instant Bayesian re-pricing."""
    updated = await live_match_manager.update_live_stats(match_id, payload)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return updated


@router.post("/matches/{match_id}/knockout", response_model=MatchFullStateResponse)
async def configure_match_knockout(
    match_id: str,
    payload: KnockoutUpdateRequest,
) -> MatchFullStateResponse:
    """Enable or configure Single-Leg / 2-Leg Aggregate Knockout settings on any active match."""
    updated = await live_match_manager.update_knockout_config(match_id, payload)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return updated
