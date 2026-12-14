"""REST API endpoints for matches, universal ESPN/StatsBomb importers, custom season-stats matches, and tr.query()."""

from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException, Query

from app.engine.competitions import DEFAULT_SYNC_SLUGS, ESPN_SYNC_COMPETITIONS
from app.engine.strength_model import compute_lambdas_from_season_stats
from app.schemas.match_schema import (
    CustomMatchCreateRequest,
    ESPNImportRequest,
    ExternalSyncRequest,
    LiveFeedStatus,
    MatchControlRequest,
    MatchEventCreateRequest,
    MatchFullStateResponse,
    MatchSummary,
    StatsBombCatalogEntry,
    StatsBombImportRequest,
    StatsBombSeasonEntry,
    SyncCompetition,
    TeamPresetEntry,
    TeamStrengthConvertRequest,
    TeamStrengthConvertResponse,
    TrajectoryQueryResult,
    VarRollbackRequest,
)
from app.services.live_feed import FeedUnavailableError
from app.services.live_feed_ingestor import live_match_manager
from app.services.live_feed_status import live_feed_status
from app.services.openfootball_service import list_team_presets
from app.services.statsbomb_ingestor import list_statsbomb_catalog, list_statsbomb_competitions

router = APIRouter(prefix="/api/v1", tags=["matches"])


@router.get("/matches", response_model=list[MatchSummary])
async def list_matches() -> list[MatchSummary]:
    """List all real StatsBomb, ESPN live/synced, and custom tracked matches."""
    return live_match_manager.list_summaries()


@router.post("/matches/sync-external", response_model=list[MatchSummary])
async def sync_external_live_matches(
    payload: ExternalSyncRequest | None = Body(default=None),
) -> list[MatchSummary]:
    """Sync real fixtures from the ESPN-synced competitions (GET /live-feed/competitions lists them) & an optional date."""
    return await live_match_manager.sync_external_matches(payload)


@router.post("/matches/import-espn", response_model=MatchFullStateResponse)
async def import_espn_match_by_id_or_url(payload: ESPNImportRequest) -> MatchFullStateResponse:
    """Import any football match globally via ESPN Event ID or ESPN Match URL (with 20s auto-polling if live)."""
    try:
        imported = await live_match_manager.import_espn_match(payload.event_id_or_url)
    except FeedUnavailableError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if imported is None:
        raise HTTPException(
            status_code=404,
            detail="Could not resolve ESPN soccer match from the supplied Event ID / URL.",
        )
    return imported


@router.get("/live-feed/status", response_model=LiveFeedStatus)
async def get_live_feed_status() -> LiveFeedStatus:
    """Which live-score providers work right now, and what to do when none does."""
    return live_feed_status.snapshot(live_match_manager.live_match_count())


@router.get("/live-feed/competitions", response_model=list[SyncCompetition])
async def get_sync_competitions() -> list[SyncCompetition]:
    """The competitions the ESPN sync can follow, with the import dialog's group and the default selection."""
    return [
        SyncCompetition(
            slug=c.slug, name_vi=c.names[0], name_en=c.names[1], group=c.sync_group,
            default_selected=c.slug in DEFAULT_SYNC_SLUGS,
        )
        for c in ESPN_SYNC_COMPETITIONS
        if c.names and c.sync_group
    ]


@router.get("/statsbomb/competitions", response_model=list[StatsBombSeasonEntry])
async def get_statsbomb_open_data_competitions() -> list[StatsBombSeasonEntry]:
    """List all 80 Hudl/StatsBomb Open Data competition-seasons (~3,961 real matches)."""
    return await list_statsbomb_competitions()


@router.get("/statsbomb/catalog", response_model=list[StatsBombCatalogEntry])
async def get_statsbomb_open_data_catalog(
    competition_id: int = Query(default=55),
    season_id: int = Query(default=282),
) -> list[StatsBombCatalogEntry]:
    """Browse real matches from any Hudl/StatsBomb Open Data competition-season."""
    try:
        return await list_statsbomb_catalog(competition_id=competition_id, season_id=season_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"StatsBomb catalog fetch failed: {exc}") from exc


@router.get("/team-presets", response_model=list[TeamPresetEntry])
async def get_club_season_presets(
    season: str = Query(default="2026-27"),
    league: str | None = Query(default=None),
) -> list[TeamPresetEntry]:
    """List real Big-5 club season statistics (MP, GF, GA) from openfootball/football.json."""
    return await list_team_presets(season=season, league=league)


@router.post("/statsbomb/import", response_model=MatchFullStateResponse)
async def import_statsbomb_open_data_match(payload: StatsBombImportRequest) -> MatchFullStateResponse:
    """Import any real StatsBomb Open Data match with full `[x, y]` shot coordinates, rosters & substitutions."""
    try:
        return await live_match_manager.import_statsbomb_match(payload)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=f"StatsBomb match import failed: {exc}") from exc


@router.post("/matches/custom", response_model=MatchFullStateResponse)
async def create_custom_match(payload: CustomMatchCreateRequest) -> MatchFullStateResponse:
    """Create a custom match from season records (MP, GF, GA) or directly entered pre-match expected goals."""
    return await live_match_manager.create_custom_match(payload)


@router.post("/strength/convert", response_model=TeamStrengthConvertResponse)
async def convert_team_strength_ratings(payload: TeamStrengthConvertRequest) -> TeamStrengthConvertResponse:
    """Convert two season records (MP, GF, GA) into pre-match expected goals, kick-off 1X2 & likeliest scores."""
    return compute_lambdas_from_season_stats(payload.home_season_stats, payload.away_season_stats)


@router.get("/matches/{match_id}/state", response_model=MatchFullStateResponse)
async def get_match_state(match_id: str) -> MatchFullStateResponse:
    """Fetch complete match state, 0'->t' Probability Ribbon, Exact Scoreline Prediction, and 11x11 matrix."""
    state = await live_match_manager.get_full_state_cached(match_id)
    if state is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return state


@router.get("/matches/{match_id}/query", response_model=TrajectoryQueryResult)
async def query_match_trajectory(
    match_id: str,
    minute: float = Query(..., ge=0.0, le=135.0),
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


@router.post("/matches/{match_id}/var-rollback", response_model=MatchFullStateResponse)
async def rollback_var_event(
    match_id: str,
    payload: VarRollbackRequest | None = Body(default=None),
) -> MatchFullStateResponse:
    """Roll back the latest major event (Goal, Red Card, or Shot) after VAR overturn, restoring pre-event score, xG, and momentum."""
    match = live_match_manager.get_match(match_id)
    if match is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    updated = await live_match_manager.rollback_var_event(
        match_id=match_id,
        reason=payload.reason if payload else "VAR Disallowed / Overturned",
        snapshot_id=payload.snapshot_id if payload else None,
    )
    if updated is None:
        raise HTTPException(
            status_code=409,
            detail="No VAR state snapshot is available to roll back for this match.",
        )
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
