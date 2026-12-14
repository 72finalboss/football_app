"""Live-score providers: football-data.org parsing, ESPN refusals surfaced (not hidden), and the status hint."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest

from app.config import get_settings
from app.engine.club_ratings import ClubPriorConfig, ClubRatingsIndex, ClubResult, team_id
from app.engine.match_timeline import effective_minute
from app.schemas.match_schema import MatchStateSnapshot
from app.services.live_feed import ExternalFixtureData, FeedUnavailableError, LiveFeed, ProviderCapabilities, espn
from app.services.live_feed import api_football as afp
from app.services.live_feed import football_data as fdp
from app.services.live_feed.fixture import score_value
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


@pytest.fixture
def keys(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("FOOTBALL_DATA_API_TOKEN", "test-token")
    monkeypatch.setenv("FOOTBALL_API_KEY", "test-key")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# ------------------------------------------------------------------ adapters (HTTP mocked)


def test_espn_403_is_recorded_and_import_reports_it(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_async_client(monkeypatch, lambda req: httpx.Response(403, text="<H1>Access Denied</H1>"))
    feed = LiveFeed([espn.EspnProvider(OFFLINE)])
    assert asyncio.run(feed.sync(["eng.1", "esp.1"])) == []
    assert "403" in (live_feed_status.last_error("espn") or "")
    with pytest.raises(FeedUnavailableError, match="403"):
        asyncio.run(feed.import_espn("704513"))
    snap = live_feed_status.snapshot(live_matches=0)
    assert not snap.live_available and snap.hint_en and "FOOTBALL_DATA_API_TOKEN" in snap.hint_en


def test_football_data_adapter_sends_the_token_and_asks_only_its_competitions(
    monkeypatch: pytest.MonkeyPatch, keys: Any
) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.host == "api.football-data.org" and req.headers["X-Auth-Token"] == "test-token"
        return httpx.Response(200, json={"matches": [_fd_match(minute=10)]})

    seen = _mock_async_client(monkeypatch, handler)
    fixtures = asyncio.run(fdp.FootballDataProvider(OFFLINE).list_fixtures(["eng.1", "tur.1"], None))
    assert [f.match_id for f in fixtures] == ["fd-555001"] and seen[0].url.params["competitions"] == "PL"
    fx = fixtures[0]
    assert fx.status == "live" and fx.provider == "football-data.org" and fx.current_minute == 10.0
    assert fx.lambda_home_pre > 0 and fx.lambda_away_pre > 0
    assert asyncio.run(fdp.FootballDataProvider(OFFLINE).list_fixtures(["tur.1"], None)) == []  # no request


def _af_item(fid: int, short: str, elapsed: int | None, goals: tuple[int, int]) -> dict[str, Any]:
    return {
        "fixture": {"id": fid, "date": "2026-12-12T15:00:00+00:00", "status": {"short": short, "elapsed": elapsed}},
        "league": {"id": 39, "name": "Premier League"},
        "teams": {"home": {"name": "Arsenal"}, "away": {"name": "Chelsea"}},
        "goals": {"home": goals[0], "away": goals[1]},
    }


def test_api_football_adapter_refreshes_by_id(monkeypatch: pytest.MonkeyPatch, keys: Any) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["x-apisports-key"] == "test-key"
        assert req.url.params["ids"] == "9-10"
        return httpx.Response(
            200, json={"response": [_af_item(9, "FT", 90, (2, 1)), _af_item(10, "ET", 101, (1, 1))]}
        )

    _mock_async_client(monkeypatch, handler)
    ft, et = asyncio.run(afp.ApiFootballProvider(OFFLINE).refresh(["9", "10"]))
    assert (ft.match_id, ft.status, ft.state.home_goals, ft.league_slug) == ("ext-9", "ft", 2, "eng.1")
    assert (et.status, et.total_minutes, et.current_minute) == ("live", 120, 101.0)


def test_espn_events_sit_on_the_match_clock() -> None:
    def key_event(kind: str, clock: str, team: str) -> dict[str, Any]:
        return {"type": {"text": kind}, "team": {"id": team}, "clock": {"displayValue": clock},
                "participants": [{"athlete": {"displayName": f"P{clock}"}}]}

    def summary(period: int, clock: str) -> dict[str, Any]:
        return {
            "header": {
                "league": {"slug": "uefa.champions", "name": "UEFA Champions League"},
                "competitions": [{
                    "date": "2026-12-12T20:00Z",
                    "status": {"period": period, "displayClock": clock, "type": {"state": "in"}},
                    "competitors": [
                        {"homeAway": "home", "score": "3", "team": {"id": "1", "displayName": "Home FC"}},
                        {"homeAway": "away", "score": "1 (4)", "team": {"id": "2", "displayName": "Away FC"}},
                    ],
                }],
            },
            "keyEvents": [
                key_event("Goal", "45'+2'", "1"),
                key_event("Goal", "90'+3'", "1"),
                key_event("Goal", "105'+1'", "1"),
                key_event("Red Card", "118'", "2"),
            ],
        }

    et = asyncio.run(espn.parse_espn_summary_payload("77", summary(4, "119'"), {}, OFFLINE))
    assert et is not None and et.total_minutes == 120 and et.provider_match_id == "77"
    assert [(e.minute, e.added_minute) for e in et.events] == [(45.0, 2), (90.0, 3), (105.0, 1), (118.0, 0)]
    # extra-time events no longer collapse onto 90'; regulation stoppage stays at its period's end
    assert [effective_minute(e.minute, e.added_minute, 120) for e in et.events] == [45.0, 90.0, 105.0, 118.0]
    assert (et.state.home_goals, et.state.away_goals) == (3, 0)  # a malformed score is 0, not a crash
    reg = asyncio.run(espn.parse_espn_summary_payload("78", summary(2, "90'+4'"), {}, OFFLINE))
    assert reg is not None and reg.total_minutes == 90
    assert effective_minute(reg.events[1].minute, reg.events[1].added_minute, 90) == 93.0
    assert [score_value(v) for v in ("2", 2, None, "", "1 (4)")] == [2, 2, 0, 0, 0]


# ------------------------------------------------------------------ the LiveFeed orchestrator (fake adapters)


class _FakeProvider:
    def __init__(
        self, name: str, caps: ProviderCapabilities, fixtures: list[ExternalFixtureData] | None = None,
        error: str | None = None,
    ) -> None:
        self.name, self.capabilities, self.fixtures, self.error = name, caps, fixtures or [], error
        self.asked: list[Any] = []
        self.refreshed: list[list[str]] = []

    def configured(self) -> bool:
        return True

    async def list_fixtures(self, competitions: Any, on: Any) -> list[ExternalFixtureData]:
        self.asked.append(competitions)
        if self.error:
            raise FeedUnavailableError(self.error)
        return self.fixtures

    async def refresh(self, ids: Any) -> list[ExternalFixtureData]:
        self.refreshed.append(list(ids))
        return [fx for fx in self.fixtures if fx.provider_match_id in ids]


def _fx(provider: str, mid: str, home: str = "A", away: str = "B") -> ExternalFixtureData:
    return ExternalFixtureData(
        match_id=f"{provider}-{mid}", league_vi="L", league_en="L", home_team=home, away_team=away, home_short="A",
        away_short="B", current_minute=10.0, added_time=4, status="live", state=MatchStateSnapshot(),
        provider=provider, provider_match_id=mid,
    )


def test_live_feed_asks_each_competition_once_and_records_every_provider() -> None:
    fd = _FakeProvider(
        "football-data.org", ProviderCapabilities("football-data.org", False, frozenset({"eng.1"})), [_fx("fd", "1")]
    )
    af = _FakeProvider("api-football", ProviderCapabilities("API-Football", False, live_only=True))
    es = _FakeProvider(
        "espn", ProviderCapabilities("ESPN", True, frozenset({"eng.1", "tur.1"}), ("eng.1",)), error="HTTP 403"
    )
    feed = LiveFeed([fd, af, es])
    assert [f.match_id for f in asyncio.run(feed.sync(["eng.1", "tur.1"]))] == ["fd-1"]
    assert fd.asked == [["eng.1"]] and af.asked == [] and es.asked == [["tur.1"]]  # live-only skips a filtered sync
    counts = {p.name: (p.last_fixture_count, p.last_error) for p in live_feed_status.snapshot(1).providers}
    assert counts["football-data.org"] == (1, None) and counts["espn"][1] == "HTTP 403"

    asyncio.run(feed.sync())  # unfiltered sync of today: everything football-data carries, then the live-only provider
    assert fd.asked[-1] is None and af.asked == [None]
    assert es.asked == [["tur.1"]]  # ESPN's only default (eng.1) is football-data's: not asked again


def test_live_feed_refreshes_every_provider_in_one_batch() -> None:
    fd = _FakeProvider("football-data.org", ProviderCapabilities("football-data.org", False), [_fx("football-data.org", "1")])
    af = _FakeProvider("api-football", ProviderCapabilities("API-Football", False, live_only=True), [_fx("api-football", "9")])
    feed = LiveFeed([fd, af])
    got = asyncio.run(feed.refresh([("football-data.org", "1"), ("api-football", "9"), ("api-football", "10"), ("espn", "")]))
    assert sorted(f.match_id for f in got) == ["api-football-9", "football-data.org-1"]
    assert fd.refreshed == [["1"]] and af.refreshed == [["9", "10"]]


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
    fx = asyncio.run(fdp.football_data_fixture(parsed, prior))
    assert loads == [1]  # loaded on demand, once
    assert (fx.lambda_home_pre, fx.lambda_away_pre) != fallback_lambdas("eng.1")
    assert fx.lambda_home_pre > fx.lambda_away_pre  # Arsenal (strong) at home to Chelsea (weak)
