"""REST API endpoints for Paper-Trading Portfolio, Brier Score Calibration, and Smart Alerts."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.schemas.analytics_schema import (
    AlertRuleCreateRequest,
    AlertRuleResponse,
    PaperTradeCreateRequest,
    PaperTradeResponse,
    PortfolioSummaryResponse,
)
from app.services.db_service import db_service
from app.services.live_feed_ingestor import live_match_manager

router = APIRouter(prefix="/api/v1", tags=["portfolio-alerts"])


class ManualSettleRequest(BaseModel):
    outcome: Literal["won", "lost", "void"]


@router.get("/portfolio", response_model=PortfolioSummaryResponse)
async def get_portfolio_summary() -> PortfolioSummaryResponse:
    """Fetch virtual bankroll P&L curve, ROI %, trade ledger, and User vs Model Brier Scores."""
    return await db_service.get_portfolio_summary()


@router.post("/portfolio/trades", response_model=PaperTradeResponse)
async def create_paper_trade(payload: PaperTradeCreateRequest) -> PaperTradeResponse:
    """Place a new virtual paper trade from the Markets & +EV Terminal."""
    created = await db_service.create_paper_trade(payload)
    if created is None:
        raise HTTPException(status_code=503, detail="Portfolio database unavailable")
    return created


@router.post("/portfolio/trades/{trade_id}/settle", response_model=PaperTradeResponse)
async def settle_single_trade(
    trade_id: int,
    payload: ManualSettleRequest,
) -> PaperTradeResponse:
    """Manually settle a single paper trade as won, lost, or void."""
    updated = await db_service.settle_trade_manual(trade_id, payload.outcome)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Trade {trade_id} not found")
    return updated


@router.post("/portfolio/settle-match/{match_id}", response_model=PortfolioSummaryResponse)
async def settle_match_trades(match_id: str) -> PortfolioSummaryResponse:
    """Auto-settle all open paper trades for a match using its current/full-time scoreline."""
    match = live_match_manager.get_match(match_id)
    if match is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    st = match.current_state_snapshot()
    agg_h = st.home_goals + (match.knockout_config.first_leg_home_goals if match.knockout_config.is_two_leg else 0)
    agg_a = st.away_goals + (match.knockout_config.first_leg_away_goals if match.knockout_config.is_two_leg else 0)
    home_qual = None if agg_h == agg_a else (agg_h > agg_a)
    await db_service.settle_trades_for_match_score(
        match_id=match_id,
        final_home_goals=st.home_goals,
        final_away_goals=st.away_goals,
        home_qualified=home_qual,
    )
    return await db_service.get_portfolio_summary()


@router.delete("/portfolio/trades/{trade_id}")
async def delete_paper_trade(trade_id: int) -> dict[str, bool]:
    """Delete a paper trade from the ledger."""
    ok = await db_service.delete_paper_trade(trade_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Trade {trade_id} not found")
    return {"deleted": True}


@router.get("/alerts", response_model=list[AlertRuleResponse])
async def list_alerts(match_id: str | None = Query(default=None)) -> list[AlertRuleResponse]:
    """List and live-evaluate custom probability and market threshold alert rules."""
    return await live_match_manager.evaluate_alerts(match_id=match_id)


@router.post("/alerts", response_model=AlertRuleResponse)
async def create_alert(payload: AlertRuleCreateRequest) -> AlertRuleResponse:
    """Create a custom threshold alert rule for a match."""
    created = await db_service.create_alert_rule(payload)
    if created is None:
        raise HTTPException(status_code=503, detail="Alerts database unavailable")
    evaluated = await live_match_manager.evaluate_alerts(match_id=payload.match_id)
    return next((a for a in evaluated if a.id == created.id), created)


@router.delete("/alerts/{alert_id}")
async def delete_alert(alert_id: int) -> dict[str, bool]:
    """Delete an alert rule."""
    ok = await db_service.delete_alert_rule(alert_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Alert {alert_id} not found")
    return {"deleted": True}
