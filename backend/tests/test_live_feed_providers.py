"""Live-score providers: football-data.org parsing, ESPN refusals surfaced (not hidden), and the status hint."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest

from app.config import get_settings
from app.engine.club_ratings import ClubPriorConfig, ClubRatingsIndex, ClubResult, team_id
from app.services import external_feed_adapter as efa
from app.services import football_data_provider as fdp
from app.services.live_feed_ingestor import LiveMatchManager
from app.services.live_feed_status import live_feed_status
from app.services.prematch_prior import PreMatchPrior, RefreshingIndex, fallback_lambdas

KICKOFF = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)
OFFLINE = PreMatchPrior.offline()  # no rating indexes: nothing is downloaded


def _fd_match(**over: Any) -> dict[str, Any]:
    m: dict[str, Any] = {
        "id": 555001,
        "utcDate": "2026-12-12T15:00:00Z",
        "status": "IN_PLAY",
        "stage": "REGULAR_SEASON",
        "competition": {"code": "PL", "name": "Premier League"},
        "homeTeam": {"name": "Arsenal FC", "shortName": "Arsenal", "tla": "ARS"},
        "awayTeam": {"name": "Chelsea FC", "shortName": "Chelsea", "tla": "CHE"},
        "score": {"duration": "REGULAR", "fullTime": {"home": 1, "away": 0}, "halfTime": {"home": 1, "away": 0}},
    }
    m.update(over)
    return m


@pytest.fixture(autouse=True)
def _clean_status() -> Any:
    live_feed_status.reset()
    yield
    live_feed_status.reset()


def test_football_data_live_match_uses_feed_minute_and_current_score() -> None:
    p = fdp.parse_football_data_match(_fd_match(minute=63, injuryTime=None), now=KICKOFF + timedelta(minutes=80))
    assert p is not None
    assert (p["status"], p["minute"], p["minute_estimated"]) == ("live", 63.0, False)
    assert (p["state"].home_goals, p["state"].away_goals) == (1, 0)
    assert p["league_slug"] == "eng.1" and p["home_short_name"] == "Arsenal" and not p["knockout"]
    assert p["added_time"] == fdp.default_added_time()


def test_football_data_minute_estimate_follows_laws_of_the_game() -> None:
    stop_1h, stop_2h = fdp._stoppage_means()
    assert fdp.estimate_minute(KICKOFF, KICKOFF + timedelta(minutes=30), paused=False) == 30.0
    assert fdp.estimate_minute(KICKOFF, KICKOFF + timedelta(minutes=55), paused=True) == 45.0
    # second half restarts after first-half stoppage + the 15-minute interval (Law 7)
    m = fdp.estimate_minute(KICKOFF, KICKOFF + timedelta(minutes=80), paused=False)
    assert m == pytest.approx(80 - stop_1h - 15.0)
    assert fdp.estimate_minute(KICKOFF, KICKOFF + timedelta(minutes=300), paused=False) == pytest.approx(90 + stop_2h)
    p = fdp.parse_football_data_match(_fd_match(), now=KICKOFF + timedelta(minutes=30))
    assert p is not None and p["minute_estimated"] and p["minute"] == 30.0


def test_football_data_extra_time_uses_regular_time_score_and_skips_postponed() -> None:
    m = _fd_match(
        status="FINISHED",
        stage="QUARTER_FINALS",
        competition={"code": "CL", "name": "UEFA Champions League"},
        score={
            "duration": "PENALTY_SHOOTOUT",
            "fullTime": {"home": 6, "away": 5},
            "regularTime": {"home": 1, "away": 1},
            "extraTime": {"home": 0, "away": 0},
            "penalties": {"home": 5, "away": 4},
        },
    )
    p = fdp.parse_football_data_match(m, now=KICKOFF + timedelta(hours=3))
    assert p is not None and p["status"] == "ft" and p["knockout"] and p["league_slug"] == "uefa.champions"
    assert (p["state"].home_goals, p["state"].away_goals) == (1, 1)
    assert fdp.parse_football_data_match(_fd_match(status="POSTPONED")) is None
    assert fdp.parse_football_data_match(_fd_match(homeTeam={})) is None


def _mock_async_client(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[httpx.Request]:
    seen: list[httpx.Request] = []
    real = httpx.AsyncClient

    def _factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        def _h(req: httpx.Request) -> httpx.Response:
            seen.append(req)
            return handler(req)

        kwargs["transport"] = httpx.MockTransport(_h)
        return real(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _factory)
    return seen


def test_espn_403_is_recorded_and_import_reports_it(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_async_client(monkeypatch, lambda req: httpx.Response(403, text="<H1>Access Denied</H1>"))
    fixtures = asyncio.run(efa.fetch_external_live_fixtures(leagues=["eng.1", "esp.1"], prior=OFFLINE))
    assert fixtures == []
    assert "403" in (live_feed_status.last_error("espn") or "")
    with pytest.raises(efa.FeedUnavailableError, match="403"):
        asyncio.run(efa.fetch_espn_match_by_id_or_url("704513", force_fresh=True, prior=OFFLINE))
    snap = live_feed_status.snapshot(live_matches=0)
    assert not snap.live_available and snap.hint_en and "FOOTBALL_DATA_API_TOKEN" in snap.hint_en


def test_football_data_sync_sends_token_and_covers_its_leagues(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.football-data.org":
            assert req.headers["X-Auth-Token"] == "test-token"
            return httpx.Response(200, json={"matches": [_fd_match(minute=10)]})
        return httpx.Response(200, json={"events": []})  # ESPN scoreboards for the leagues football-data lacks

    seen = _mock_async_client(monkeypatch, handler)
    monkeypatch.setenv("FOOTBALL_DATA_API_TOKEN", "test-token")
    get_settings.cache_clear()
    try:
        fixtures = asyncio.run(efa.fetch_external_live_fixtures(leagues=["eng.1", "tur.1"], prior=OFFLINE))
    finally:
        get_settings.cache_clear()
    assert [f.match_id for f in fixtures] == ["fd-555001"]
    fx = fixtures[0]
    assert fx.status == "live" and fx.provider == "football-data.org" and fx.current_minute == 10.0
    assert fx.lambda_home_pre > 0 and fx.lambda_away_pre > 0
    espn_paths = [r.url.path for r in seen if r.url.host != "api.football-data.org"]
    assert espn_paths and all("tur.1" in p for p in espn_paths)  # eng.1 came from football-data.org
    assert live_feed_status.snapshot(live_matches=1).live_available


def test_seeded_statsbomb_matches_are_replays_not_live() -> None:
    mgr = LiveMatchManager()
    assert mgr.list_summaries() and all(m.mode == "replay" for m in mgr.list_summaries())
    assert mgr.live_match_count() == 0


def test_a_feed_fixture_loads_the_ratings_it_needs_without_a_warm_up() -> None:
    clubs = ("Arsenal", "Chelsea", "Everton", "Fulham")
    rows = []
    d = date(2025, 8, 9)
    for rnd in range(6):
        for i, h in enumerate(clubs):
            for a in clubs[i + 1 :]:
                home, away = (h, a) if rnd % 2 == 0 else (a, h)
                goals = {"Arsenal": 3, "Chelsea": 0}
                rows.append(
                    ClubResult(d, team_id("E0", home), team_id("E0", away), goals.get(home, 1), goals.get(away, 1), "E0")
                )
                d += timedelta(days=3)
    loads: list[int] = []

    async def load() -> ClubRatingsIndex:
        loads.append(1)
        return ClubRatingsIndex(rows, config=ClubPriorConfig(glm_l2_tau=1.0))

    prior = PreMatchPrior(club=RefreshingIndex(load), intl=RefreshingIndex.fixed(None))
    parsed = fdp.parse_football_data_match(_fd_match(), now=KICKOFF)
    assert parsed is not None and parsed["league_slug"] == "eng.1"
    fx = asyncio.run(efa.football_data_fixture(parsed, prior))
    assert loads == [1]  # loaded on demand, once
    assert (fx.lambda_home_pre, fx.lambda_away_pre) != fallback_lambdas("eng.1")
    assert fx.lambda_home_pre > fx.lambda_away_pre  # Arsenal (strong) at home to Chelsea (weak)
