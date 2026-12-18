"""REST API endpoints for Coach's Tactical Lab, Roster Swaps, Geometric Shot Logger, Broadcast Desk & Calibration."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.engine.fitted_params import get_fitted_params
from app.schemas.analytics_schema import (
    AlertRuleCreateRequest,
    AlertRuleResponse,
    BroadcastCasterDeskResponse,
    CalibrationReliabilityBin,
    CheckpointAccuracyItem,
    CoachDecisionLabResponse,
    KnockoutUpdateRequest,
    MatchAnalyticsResponse,
    ModelCalibrationReport,
    PlayerSwapRecommendation,
    ProspectiveScorecardResponse,
    RosterUpdateRequest,
    ShotLogCreateRequest,
    SwapSimulateRequest,
)
from app.schemas.match_schema import LiveTacticalStats, MatchFullStateResponse, TeamSide
from app.services.db_service import db_service
from app.services.live_feed_ingestor import live_match_manager
from app.services.prospective_ledger import (
    inplay_coverage,
    prospective_ledger,
    score_inplay_pairs,
    score_prospective_pairs,
)

router = APIRouter(prefix="/api/v1", tags=["coach-broadcast"])


@router.get("/model/calibration", response_model=ModelCalibrationReport)
async def get_model_calibration_report() -> ModelCalibrationReport:
    """Return empirical StatsBomb Open Data calibration parameters & out-of-sample Exact Scoreline validation report."""
    fp = get_fitted_params()
    xg_fit, bt = fp.shot_xg_logistic, fp.backtest_metrics
    return ModelCalibrationReport(
        schema_version=fp.schema_version,
        dataset_summary=fp.dataset_summary.model_dump(mode="json"),
        dixon_coles_rho=fp.dixon_coles_rho,
        bayesian_prior_kappa=fp.bayesian_prior_kappa,
        extra_time_intensity_factor=fp.extra_time_intensity_factor,
        time_intensity_15min_shares=list(fp.time_intensity_15min_shares),
        shot_xg_brier=xg_fit.out_of_sample_brier,
        shot_xg_roc_auc=xg_fit.out_of_sample_roc_auc,
        shot_xg_pr_auc=xg_fit.out_of_sample_pr_auc,
        shot_xg_f1_max=xg_fit.out_of_sample_f1_max,
        penalty_conversion_rate=xg_fit.penalty_conversion_rate,
        multiclass_brier=bt.multiclass_brier,
        multiclass_log_loss=bt.multiclass_log_loss,
        rps_overall=bt.rps_overall,
        rps_inplay=bt.rps_inplay,
        macro_f1_overall=bt.macro_f1_overall,
        weighted_f1_overall=bt.weighted_f1_overall,
        macro_roc_auc_overall=bt.macro_roc_auc_overall,
        macro_f1_inplay=bt.macro_f1_inplay,
        macro_roc_auc_inplay=bt.macro_roc_auc_inplay,
        calibration_ece=bt.calibration_ece,
        exact_score_top1_prematch_pct=bt.exact_score_top1_prematch_pct,
        exact_score_top3_prematch_pct=bt.exact_score_top3_prematch_pct,
        goal_mae_prematch=bt.goal_mae_prematch,
        exact_score_top1_inplay_pct=bt.exact_score_top1_inplay_pct,
        exact_score_top3_inplay_pct=bt.exact_score_top3_inplay_pct,
        goal_mae_inplay=bt.goal_mae_inplay,
        checkpoint_accuracy=[CheckpointAccuracyItem(**c.model_dump()) for c in bt.checkpoint_accuracy],
        reliability_bins=[CalibrationReliabilityBin(**b.model_dump()) for b in bt.reliability_bins],
        formation_postures={k: p.model_dump() for k, p in fp.formation_postures.items()},
    )


@router.get("/model/prospective-scorecard", response_model=ProspectiveScorecardResponse)
async def get_prospective_scorecard() -> ProspectiveScorecardResponse:
    """Forward-in-time accuracy: 0' predictions logged before kick-off and in-play predictions logged during the
    match, scored against the 90' result."""
    pairs = await db_service.load_prospective_pairs()
    n_pred, n_res = await db_service.count_prospective_rows()
    card = score_prospective_pairs(pairs)
    card["inplay"] = score_inplay_pairs(await db_service.load_prospective_inplay_pairs())
    inplay_minutes = await db_service.prospective_inplay_minutes()
    card["ledger"] = {
        "database_connected": db_service.health_status()["connected"],
        "prediction_rows": n_pred,
        "inplay_rows": len(inplay_minutes),
        "inplay_matches": len({e for e, _ in inplay_minutes}),
        "inplay_rows_by_bucket": inplay_coverage(m for _, m in inplay_minutes),
        "inplay_rows_from_poller": prospective_ledger.poller_rows_added,
        "result_rows": n_res,
        "last_sweep_utc": prospective_ledger.last_sweep_utc.isoformat() if prospective_ledger.last_sweep_utc else None,
        "last_sweep_counts": prospective_ledger.last_sweep_counts,
    }
    return ProspectiveScorecardResponse.model_validate(card)


@router.get("/matches/{match_id}/analytics", response_model=MatchAnalyticsResponse)
async def get_match_analytics(match_id: str) -> MatchAnalyticsResponse:
    """Return Event-Driven Momentum Wave, Pitch xG Shot-Map, Zone Diagnostics, Finishing, WPA & 5-Taker Knockout."""
    match = live_match_manager.get_match(match_id)
    if match is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return match.to_analytics()


@router.get("/matches/{match_id}/coach-lab", response_model=CoachDecisionLabResponse)
async def get_coach_decision_lab(
    match_id: str,
    side: TeamSide = Query(default="home"),
) -> CoachDecisionLabResponse:
    """Evaluate StatsBomb-calibrated Tactical Postures, Real Starter->Sub Swaps & Optimal Pivot-Minute Curve."""
    match = live_match_manager.get_match(match_id)
    if match is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return match.to_coach_lab(focus_side=side)


@router.post("/matches/{match_id}/shots", response_model=MatchFullStateResponse)
async def log_pitch_shot_event(
    match_id: str,
    payload: ShotLogCreateRequest,
) -> MatchFullStateResponse:
    """Log a real shot from (x, y) pitch coordinates using the calibrated Geometric Logistic Shot xG model."""
    updated = await live_match_manager.add_pitch_shot(match_id, payload)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return updated


@router.post("/matches/{match_id}/roster", response_model=CoachDecisionLabResponse)
async def update_match_squad_roster(
    match_id: str,
    payload: RosterUpdateRequest,
) -> CoachDecisionLabResponse:
    """Update squad player profiles (JSON or CSV) and recalculate Coach Decision Lab swaps."""
    updated = await live_match_manager.update_match_roster(match_id, payload)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return updated


@router.post("/matches/{match_id}/simulate-swap", response_model=PlayerSwapRecommendation)
async def simulate_player_for_player_swap(
    match_id: str,
    payload: SwapSimulateRequest,
) -> PlayerSwapRecommendation:
    """Simulate (or apply) any Starter Out -> Bench Player In substitution pair."""
    res = await live_match_manager.simulate_swap(match_id, payload)
    if res is None:
        raise HTTPException(status_code=404, detail="Match or specified player IDs not found")
    return res


@router.get("/matches/{match_id}/broadcast-desk", response_model=BroadcastCasterDeskResponse)
async def get_broadcast_caster_desk(match_id: str) -> BroadcastCasterDeskResponse:
    """Return Live VI/EN Broadcast Talking Points, Exact Scoreline Forecast, Next-Goal Swing & Briefing."""
    match = live_match_manager.get_match(match_id)
    if match is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return match.to_broadcast_desk()


@router.post("/matches/{match_id}/stats", response_model=MatchFullStateResponse)
async def update_match_live_stats(
    match_id: str,
    payload: LiveTacticalStats,
) -> MatchFullStateResponse:
    """Update live match telemetry (xG, shots, possession, big chances) for instant Bayesian re-estimation."""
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


@router.get("/alerts", response_model=list[AlertRuleResponse])
async def list_alerts(match_id: str | None = Query(default=None)) -> list[AlertRuleResponse]:
    """List and live-evaluate Coach & Caster threshold alert rules."""
    return await live_match_manager.evaluate_alerts(match_id=match_id)


@router.post("/alerts", response_model=AlertRuleResponse)
async def create_alert(payload: AlertRuleCreateRequest) -> AlertRuleResponse:
    """Create a live Coach & Caster match alert rule."""
    created = await db_service.create_alert_rule(payload)
    if created is None:
        raise HTTPException(status_code=503, detail="Alerts database unavailable")
    evaluated = await live_match_manager.evaluate_alerts(match_id=payload.match_id)
    return next((a for a in evaluated if a.id == created.id), created)


@router.delete("/alerts/{alert_id}")
async def delete_alert(alert_id: int) -> dict[str, bool]:
    """Delete a match alert rule."""
    ok = await db_service.delete_alert_rule(alert_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Alert {alert_id} not found")
    return {"deleted": True}
