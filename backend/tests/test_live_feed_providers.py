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
from app.services.live_feed.provider import FixtureListing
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
    # the second half runs on until the feed says finished, to the 99th percentile of stoppage at most
    past_mean = KICKOFF + timedelta(minutes=45 + stop_1h + 15 + 45 + stop_2h + 1)  # a minute past the mean stoppage
    assert fdp.estimate_minute(KICKOFF, past_mean, paused=False) > 90 + stop_2h
    p99 = fdp.get_fitted_params().stoppage_2h_remaining.p99_min
    assert fdp.estimate_minute(KICKOFF, KICKOFF + timedelta(minutes=300), paused=False) == pytest.approx(90 + p99)
    p = fdp.parse_football_data_match(_fd_match(), now=KICKOFF + timedelta(minutes=30))
    assert p is not None and p["minute_estimated"] and p["minute"] == 30.0


def test_football_data_extra_time_is_a_120_minute_match_and_postponed_is_skipped() -> None:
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
    assert p is not None and p["status"] == "ft" and p["league_slug"] == "uefa.champions"
    assert not p["knockout"]  # a second leg, maybe: the feed does not send the first one's score
    # the score after extra time ('fullTime' also counts the shoot-out's penalties), in a 120-minute match
    assert (p["state"].home_goals, p["state"].away_goals) == (1, 1) and p["total_minutes"] == 120
    # a finished match sits at its final whistle: nothing left to play, so the result reads as settled
    assert (p["minute"], p["added_time"]) == (120.0, 0)
    played = fdp.parse_football_data_match(_fd_match(status="FINISHED", injuryTime=6), now=KICKOFF + timedelta(hours=3))
    assert played is not None and (played["minute"], played["added_time"]) == (96.0, 6)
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
    seen = _mock_async_client(monkeypatch, lambda req: httpx.Response(403, text="<H1>Access Denied</H1>"))
    feed = LiveFeed([espn.EspnProvider(OFFLINE)])
    assert asyncio.run(feed.sync(["eng.1", "esp.1"])) == []
    assert "403" in (live_feed_status.last_error("espn") or "")
    with pytest.raises(FeedUnavailableError, match="403"):
        asyncio.run(feed.import_espn("704513"))
    assert {r.url.host for r in seen} == {"site.api.espn.com", "site.web.api.espn.com"}  # both hosts were tried
    snap = live_feed_status.snapshot(live_matches=0)
    assert not snap.live_available and snap.hint_en and "FOOTBALL_DATA_API_TOKEN" in snap.hint_en


def test_status_says_loading_until_the_first_auto_sync_has_asked_a_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENABLE_LIVE_AUTO_SYNC", "true")
    get_settings.cache_clear()
    try:
        snap = live_feed_status.snapshot(live_matches=0)
        assert not snap.live_available and snap.hint_en and snap.hint_en.startswith("Loading today's fixtures")
        assert snap.hint_vi and "FOOTBALL_DATA_API_TOKEN" not in snap.hint_en
        live_feed_status.record_error("espn", "ESPN refused the request (HTTP 403 Access Denied)")
        snap = live_feed_status.snapshot(live_matches=0)
        assert snap.hint_en and "403" in snap.hint_en and "FOOTBALL_DATA_API_TOKEN" in snap.hint_en
    finally:
        get_settings.cache_clear()


def test_football_data_adapter_sends_the_token_and_asks_only_its_competitions(
    monkeypatch: pytest.MonkeyPatch, keys: Any
) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.host == "api.football-data.org" and req.headers["X-Auth-Token"] == "test-token"
        return httpx.Response(200, json={"matches": [_fd_match(minute=10)]})

    seen = _mock_async_client(monkeypatch, handler)
    fixtures = asyncio.run(fdp.FootballDataProvider(OFFLINE).list_fixtures(["eng.1", "tur.1"], None)).fixtures
    assert [f.match_id for f in fixtures] == ["fd-555001"] and seen[0].url.params["competitions"] == "PL"
    fx = fixtures[0]
    assert fx.status == "live" and fx.provider == "football-data.org" and fx.current_minute == 10.0
    assert fx.lambda_home_pre > 0 and fx.lambda_away_pre > 0
    assert asyncio.run(fdp.FootballDataProvider(OFFLINE).list_fixtures(["tur.1"], None)).fixtures == []  # no request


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
    assert (ft.total_minutes, ft.current_minute, ft.added_time) == (90, 90.0, 0)  # the final whistle: settled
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


def _espn_competitors() -> list[dict[str, Any]]:
    return [
        {"homeAway": "home", "score": "3", "team": {"id": "1", "displayName": "Home FC"}},
        {"homeAway": "away", "score": "3", "team": {"id": "2", "displayName": "Away FC"}},
    ]


def _finished_summary(type_name: str, key_events: list[tuple[str, str, int]]) -> dict[str, Any]:
    """A finished match's ESPN summary: like the real ones, its status has no period and no clock."""
    return {
        "header": {
            "league": {"slug": "esp.1", "name": "LaLiga"},
            "competitions": [{
                "date": "2026-12-12T20:00Z",
                "status": {"type": {"name": type_name, "state": "post", "completed": True}},
                "competitors": _espn_competitors(),
            }],
        },
        "keyEvents": [
            {"type": {"text": kind}, "clock": {"displayValue": clock}, "period": {"number": period}}
            for kind, clock, period in key_events
        ],
    }


def test_a_finished_espn_summary_is_settled_where_the_match_ended() -> None:
    """A finished import sits at its final whistle with the stoppage actually played, so nothing is left to play."""
    reg = asyncio.run(espn.parse_espn_summary_payload("81", _finished_summary(
        "STATUS_FULL_TIME", [("Goal", "30'", 1), ("Penalty - Scored", "90'+12'", 2), ("End Regular Time", "90'+15'", 2)]
    ), {}, OFFLINE))
    assert reg is not None and (reg.status, reg.total_minutes, reg.current_minute, reg.added_time) == ("ft", 90, 105.0, 15)

    aet = asyncio.run(espn.parse_espn_summary_payload("82", _finished_summary(
        "STATUS_FINAL_AET", [("Goal - Header", "119'", 4), ("End Extra Time", "120'+7'", 4)]
    ), {}, OFFLINE))
    assert aet is not None and (aet.total_minutes, aet.current_minute, aet.added_time) == (120, 127.0, 7)

    pens = asyncio.run(espn.parse_espn_summary_payload("83", _finished_summary(
        "STATUS_FINAL_PEN", [("End Extra Time", "120'+1'", 4), ("Start Shootout", "120'", 5), ("End Match", "120'", 5)]
    ), {}, OFFLINE))
    assert pens is not None and (pens.total_minutes, pens.current_minute, pens.added_time) == (120, 121.0, 1)

    bare = asyncio.run(espn.parse_espn_summary_payload("84", _finished_summary("STATUS_FULL_TIME", []), {}, OFFLINE))
    assert bare is not None and (bare.total_minutes, bare.current_minute, bare.added_time) == (90, 90.0, 0)

    # and the engine reads the result as settled: 3-3 at the final whistle is a draw, not 86% of one
    mgr = LiveMatchManager()
    q = mgr.matches.imported(reg).to_full_state().current_query
    assert q.phi_time == 0.0 and q.probabilities.draw == pytest.approx(1.0)


def test_espn_scoreboard_reads_a_finished_match_clock_and_extra_time(monkeypatch: pytest.MonkeyPatch) -> None:
    def event(eid: str, status: dict[str, Any]) -> dict[str, Any]:
        return {"id": eid, "competitions": [{"date": "2026-12-12T20:00Z", "status": status,
                                             "competitors": _espn_competitors()}]}

    board = {"events": [
        event("91", {"displayClock": "90'+15'", "period": 2, "type": {"name": "STATUS_FULL_TIME", "state": "post"}}),
        event("92", {"displayClock": "120'+7'", "period": 4, "type": {"name": "STATUS_FINAL_AET", "state": "post"}}),
        event("93", {"displayClock": "0'", "period": 0, "type": {"name": "STATUS_SCHEDULED", "state": "pre"}}),
        event("94", {"displayClock": "0'", "period": 0,
                     "type": {"name": "STATUS_POSTPONED", "state": "post", "completed": False}}),
    ]}
    _mock_async_client(
        monkeypatch, lambda req: httpx.Response(200, json=board if req.url.path.endswith("/scoreboard") else {})
    )
    listing = asyncio.run(espn.EspnProvider(OFFLINE).list_fixtures(["esp.1"], None))
    assert listing.answered == frozenset({"esp.1"})
    got = {f.provider_match_id: f for f in listing.fixtures}
    assert (got["91"].total_minutes, got["91"].current_minute, got["91"].added_time) == (90, 105.0, 15)
    assert (got["92"].total_minutes, got["92"].current_minute, got["92"].added_time) == (120, 127.0, 7)
    assert (got["93"].status, got["93"].total_minutes, got["93"].current_minute) == ("pre_match", 90, 0.0)
    # a postponed match is not a finished 0-0
    assert (got["94"].status, got["94"].current_minute) == ("pre_match", 0.0)


def test_espn_falls_back_to_its_other_host_when_one_refuses_this_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(espn, "_preferred_host", espn.ESPN_HOSTS[0])
    board = {"events": [{"id": "95", "competitions": [{
        "date": "2026-12-12T20:00Z", "competitors": _espn_competitors(),
        "status": {"displayClock": "90'+4'", "period": 2, "type": {"name": "STATUS_FULL_TIME", "state": "post"}},
    }]}]}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "site.api.espn.com":
            return httpx.Response(403, text="<H1>Access Denied</H1>")
        return httpx.Response(200, json=board if req.url.path.endswith("/scoreboard") else {})

    seen = _mock_async_client(monkeypatch, handler)
    feed = LiveFeed([espn.EspnProvider(OFFLINE)])
    assert [f.provider_match_id for f in asyncio.run(feed.sync(["esp.1"]))] == ["95"]
    assert live_feed_status.last_error("espn") is None
    assert [r.url.host for r in seen][:2] == ["site.api.espn.com", "site.web.api.espn.com"]
    # the host that answered is asked first from then on: no refused request per call
    seen.clear()
    asyncio.run(feed.sync(["esp.1"]))
    assert seen and all(r.url.host == "site.web.api.espn.com" for r in seen)


# ------------------------------------------------------------------ the LiveFeed orchestrator (fake adapters)


class _FakeProvider:
    def __init__(
        self, name: str, caps: ProviderCapabilities, fixtures: list[ExternalFixtureData] | None = None,
        error: str | None = None, answered: frozenset[str] | None = None,
    ) -> None:
        self.name, self.capabilities, self.fixtures, self.error = name, caps, fixtures or [], error
        self.answered = answered
        self.asked: list[Any] = []
        self.refreshed: list[list[str]] = []

    def configured(self) -> bool:
        return True

    async def list_fixtures(self, competitions: Any, on: Any) -> FixtureListing:
        self.asked.append(competitions)
        if self.error:
            raise FeedUnavailableError(self.error)
        return FixtureListing(self.fixtures, self.answered)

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
    assert fd.asked[-1] == ["eng.1"] and af.asked == [None]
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
    assert mgr.matches.shown() and all(m.mode == "replay" for m in mgr.matches.shown())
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
    # where the rates came from travels with the fixture onto the match summary
    assert fx.prior is not None and fx.prior.source == "club_elo_glm"
    assert fx.prior.results_through == max(r.match_date for r in rows) and fx.prior.cup_results_through is None
    mgr = LiveMatchManager()
    mgr.matches.imported(fx)
    managed = mgr.matches.get(fx.match_id)
    assert managed is not None and managed.to_summary().prior == fx.prior
