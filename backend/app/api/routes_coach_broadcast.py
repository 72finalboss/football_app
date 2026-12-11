"""REST API endpoints for Coach's Tactical Lab, Roster Swaps, Geometric Shot Logger, Broadcast Desk & Calibration."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.engine.calibration_loader import get_calibrated_params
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
    RosterUpdateRequest,
    ShotLogCreateRequest,
    SwapSimulateRequest,
)
from app.schemas.match_schema import LiveTacticalStats, MatchFullStateResponse, TeamSide
from app.services.db_service import db_service
from app.services.live_feed_ingestor import live_match_manager
from app.services.prospective_ledger import prospective_ledger, score_prospective_pairs

router = APIRouter(prefix="/api/v1", tags=["coach-broadcast"])


@router.get("/model/calibration", response_model=ModelCalibrationReport)
async def get_model_calibration_report() -> ModelCalibrationReport:
    """Return empirical StatsBomb Open Data calibration parameters & out-of-sample Exact Scoreline validation report."""
    cal = get_calibrated_params()
    xg_cfg = cal.get("shot_xg_logistic", {})
    bt = cal.get("backtest_metrics", {})
    return ModelCalibrationReport(
        schema_version=str(cal.get("schema_version", "3.0.0")),
        dataset_summary=dict(cal.get("dataset_summary", {})),
        dixon_coles_rho=float(cal.get("dixon_coles_rho", -0.1017)),
        bayesian_prior_kappa=float(cal.get("bayesian_prior_kappa", 0.55)),
        extra_time_intensity_factor=float(cal.get("extra_time_intensity_factor", 0.26)),
        time_intensity_15min_shares=list(cal.get("time_intensity_15min_shares", [])),
        shot_xg_brier=float(xg_cfg.get("out_of_sample_brier", 0.066)),
        shot_xg_roc_auc=float(xg_cfg.get("out_of_sample_roc_auc", 0.7415)),
        shot_xg_pr_auc=float(xg_cfg["out_of_sample_pr_auc"]) if xg_cfg.get("out_of_sample_pr_auc") is not None else None,
        shot_xg_f1_max=float(xg_cfg["out_of_sample_f1_max"]) if xg_cfg.get("out_of_sample_f1_max") is not None else None,
        penalty_conversion_rate=float(xg_cfg.get("penalty_conversion_rate", 0.73)),
        multiclass_brier=float(bt.get("multiclass_brier", 0.5296)),
        multiclass_log_loss=float(bt.get("multiclass_log_loss", 0.8823)),
        rps_overall=float(bt["rps_overall"]) if bt.get("rps_overall") is not None else None,
        rps_inplay=float(bt["rps_inplay"]) if bt.get("rps_inplay") is not None else None,
        macro_f1_overall=float(bt["macro_f1_overall"]) if bt.get("macro_f1_overall") is not None else None,
        weighted_f1_overall=float(bt["weighted_f1_overall"]) if bt.get("weighted_f1_overall") is not None else None,
        macro_roc_auc_overall=float(bt["macro_roc_auc_overall"]) if bt.get("macro_roc_auc_overall") is not None else None,
        macro_f1_inplay=float(bt["macro_f1_inplay"]) if bt.get("macro_f1_inplay") is not None else None,
        macro_roc_auc_inplay=float(bt["macro_roc_auc_inplay"]) if bt.get("macro_roc_auc_inplay") is not None else None,
        calibration_ece=float(bt["calibration_ece"]) if bt.get("calibration_ece") is not None else None,
        exact_score_top1_prematch_pct=float(bt.get("exact_score_top1_prematch_pct", 20.37)),
        exact_score_top3_prematch_pct=float(bt.get("exact_score_top3_prematch_pct", 46.3)),
        goal_mae_prematch=float(bt.get("goal_mae_prematch", 0.7632)),
        exact_score_top1_inplay_pct=float(bt.get("exact_score_top1_inplay_pct", 32.59)),
        exact_score_top3_inplay_pct=float(bt.get("exact_score_top3_inplay_pct", 65.56)),
        goal_mae_inplay=float(bt.get("goal_mae_inplay", 0.6176)),
        checkpoint_accuracy=[CheckpointAccuracyItem(**it) for it in (bt.get("checkpoint_accuracy") or [])],
        reliability_bins=[CalibrationReliabilityBin(**b) for b in (bt.get("reliability_bins") or [])],
        formation_postures=dict(cal.get("formation_postures", {})),
    )


@router.get("/model/prospective-scorecard")
async def get_prospective_scorecard() -> dict[str, Any]:
    """Forward-in-time accuracy: 0' predictions logged before kick-off, scored against the 90' result."""
    pairs = await db_service.load_prospective_pairs()
    n_pred, n_res = await db_service.count_prospective_rows()
    card = score_prospective_pairs(pairs)
    card["ledger"] = {
        "database_connected": db_service.health_status()["connected"],
        "prediction_rows": n_pred,
        "result_rows": n_res,
        "last_sweep_utc": prospective_ledger.last_sweep_utc.isoformat() if prospective_ledger.last_sweep_utc else None,
        "last_sweep_counts": prospective_ledger.last_sweep_counts,
    }
    return card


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
