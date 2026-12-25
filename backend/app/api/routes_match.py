"""REST API endpoints for matches, ESPN follows, StatsBomb matches for devices, season-stats strengths, tr.query()."""

from __future__ import annotations

import httpx
from fastapi import APIRouter, Body, HTTPException, Query, Response
from pydantic import AwareDatetime

from app.api.read_only import (
    CUSTOM_MATCH_ON_DEVICE,
    READ_ONLY_RESPONSES,
    STATSBOMB_IMPORT_ON_DEVICE,
    read_only_error,
)
from app.engine.competitions import DEFAULT_SYNC_SLUGS, ESPN_SYNC_COMPETITIONS
from app.engine.strength_model import compute_lambdas_from_season_stats
from app.schemas.analytics_schema import MatchSeed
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
from app.services.live_feed_ingestor import StatsBombBusyError, live_match_manager
from app.services.live_feed_status import live_feed_status
from app.services.match_list import FOLLOWS_KEPT
from app.services.openfootball_service import list_team_presets
from app.services.statsbomb_ingestor import (
    StatsBombFileTooLargeError,
    list_statsbomb_catalog,
    list_statsbomb_competitions,
)

router = APIRouter(prefix="/api/v1", tags=["matches"])


@router.get("/matches", response_model=list[MatchSummary])
async def list_matches(
    follow: str | None = Query(
        default=None,
        description="Comma-separated ids of the matches this device follows (ESPN imports, its own syncs)",
    ),
    since: AwareDatetime | None = Query(
        default=None,
        description="Leave out the shared matches kicked off before this time (with a time zone); one in play, a "
        "replay and the matches in `follow` are always listed. Default: every match",
    ),
) -> list[MatchSummary]:
    """The shared list (the StatsBomb replays and the feed matches the shared sync finds), back to `since`, plus the
    matches in `follow` the server still keeps. Custom matches, sandboxes and imported StatsBomb matches are kept on
    each device."""
    ids = [i.strip() for i in (follow or "").split(",") if i.strip()][:FOLLOWS_KEPT]
    return [m.to_summary() for m in live_match_manager.matches.shown(follow=ids, since=since)]


@router.post("/matches/sync-external", response_model=list[MatchSummary])
async def sync_external_live_matches(
    payload: ExternalSyncRequest | None = Body(default=None),
) -> list[MatchSummary]:
    """Sync real fixtures from the ESPN-synced competitions (GET /live-feed/competitions lists them) & an optional date.
    With no filter: the shared sync, whose matches everyone sees. With competitions or a date: the device's own, whose
    new matches are followed privately (`GET /matches?follow=`). Answers the matches this sync found: none when no feed
    answered (`GET /live-feed/status` says why)."""
    return await live_match_manager.sync_external_matches(payload)


@router.post("/matches/import-espn", response_model=MatchFullStateResponse)
async def import_espn_match_by_id_or_url(payload: ESPNImportRequest) -> MatchFullStateResponse:
    """Follow any ESPN match by its event id or URL (polled every 20 s while live): privately, for the device that
    asked (`GET /matches?follow=`), unless the shared list has it already."""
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


@router.get(
    "/statsbomb/seed",
    response_model=MatchSeed,
    responses={
        404: {"description": "StatsBomb Open Data has no such match"},
        413: {"description": "The match's event file is too large to parse here"},
        502: {"description": "StatsBomb Open Data could not be reached"},
        503: {"description": "Another match is being prepared: try again after Retry-After seconds"},
    },
)
async def get_statsbomb_match_seed(
    statsbomb_match_id: int = Query(...),
    competition_id: int = Query(default=55),
    season_id: int = Query(default=282),
) -> Response:
    """Any StatsBomb Open Data match (real `[x, y]` shots, line-ups and substitutions), for a device to play and keep:
    it never joins the server's matches. One match is prepared at a time, its files parsed off the event loop."""
    try:
        body = await live_match_manager.statsbomb_seed(statsbomb_match_id, competition_id, season_id)
    except StatsBombBusyError as exc:
        raise HTTPException(
            status_code=503,
            detail="statsbomb_busy: another match is being prepared. Try again in a minute.",
            headers={"Retry-After": "30"},
        ) from exc
    except StatsBombFileTooLargeError as exc:
        raise HTTPException(status_code=413, detail=f"StatsBomb file too large: {exc}") from exc
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise HTTPException(status_code=404, detail=f"StatsBomb match {statsbomb_match_id} not found") from exc
        raise HTTPException(status_code=502, detail=f"StatsBomb Open Data: {exc}") from exc
    except Exception as exc:  # malformed data or a network failure: nothing to show
        raise HTTPException(status_code=502, detail=f"StatsBomb match could not be prepared: {exc!r}") from exc
    # a past match never changes (the server's prior for it can, after a refit: a day is fine)
    return Response(content=body, media_type="application/json", headers={"Cache-Control": "public, max-age=86400"})


@router.post("/statsbomb/import", deprecated=True, responses={410: {"description": "Imported on the device"}})
async def import_statsbomb_open_data_match(payload: StatsBombImportRequest) -> None:
    """Retired: an imported StatsBomb match is played and kept on the device that imported it (410); its data comes
    from `GET /statsbomb/seed`."""
    raise HTTPException(status_code=410, detail=STATSBOMB_IMPORT_ON_DEVICE)


@router.post(
    "/matches/custom",
    deprecated=True,
    responses={410: {"description": "Custom matches are created and kept on the device"}},
)
async def create_custom_match(payload: CustomMatchCreateRequest) -> None:
    """Retired: a custom match is created, played and kept on the device, so nobody else sees it (410)."""
    raise HTTPException(status_code=410, detail=CUSTOM_MATCH_ON_DEVICE)


@router.post("/strength/convert", response_model=TeamStrengthConvertResponse)
async def convert_team_strength_ratings(payload: TeamStrengthConvertRequest) -> TeamStrengthConvertResponse:
    """Convert two season records (MP, GF, GA) into pre-match expected goals, kick-off 1X2 & likeliest scores."""
    return compute_lambdas_from_season_stats(payload.home_season_stats, payload.away_season_stats)


@router.get("/matches/{match_id}/state", response_model=MatchFullStateResponse)
async def get_match_state(match_id: str) -> MatchFullStateResponse:
    """Fetch complete match state, 0'->t' Probability Ribbon, Exact Scoreline Prediction, and 11x11 matrix."""
    match = live_match_manager.matches.get(match_id)
    if match is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return match.to_full_state()


@router.get("/matches/{match_id}/seed", response_model=MatchSeed)
async def get_match_seed(match_id: str, response: Response) -> MatchSeed:
    """The match's own data, for the device to play, scrub and change its own copy: a replay plays on each viewer's
    device, and "Open in Sandbox" copies a live match there. A replay's data never changes (cacheable for a day)."""
    match = live_match_manager.matches.get(match_id)
    if match is None:
        raise HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    response.headers["Cache-Control"] = "public, max-age=86400" if match.mode == "replay" else "no-store"
    return match.to_seed()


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


@router.post("/matches/{match_id}/events", deprecated=True, responses=READ_ONLY_RESPONSES)
async def log_match_event(match_id: str, payload: MatchEventCreateRequest) -> None:
    """Retired: a goal or red card is added on the device, in its own copy of the match (403 for every server
    match)."""
    raise read_only_error(match_id)


@router.post("/matches/{match_id}/var-rollback", deprecated=True, responses=READ_ONLY_RESPONSES)
async def rollback_var_event(match_id: str, payload: VarRollbackRequest | None = Body(default=None)) -> None:
    """Retired: VAR undo is done on the device, in its own copy of the match (403 for every server match)."""
    raise read_only_error(match_id)


@router.post("/matches/{match_id}/control", deprecated=True, responses=READ_ONLY_RESPONSES)
async def control_match_playback(match_id: str, payload: MatchControlRequest) -> None:
    """Retired: play, pause, seek, speed and reset run on each viewer's device (403 for every server match)."""
    raise read_only_error(match_id)
