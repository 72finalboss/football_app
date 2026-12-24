"""Live feed matches over time (plan 07, items 6, 7 and 8):
- the poller refreshes in parallel within a deadline, on a start-to-start schedule, picks up kick-offs, and a match
  its feed stops answering for is flagged as not updated;
- (item 6, fix 8) between summaries, a live ESPN match is brought up to date from its league's scoreboard while that
  shows the same score and red cards;
- every chart point is drawn from what was known at its minute (each poll's statistics, and the score each poll
  showed for feeds without events), so no point changes after it is drawn and no earlier minute sees a later one;
- (item 12) once a match has kicked off its pre-match rates stay as they were, except an upgrade from the
  league-average fallback, which the headline reports.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from app.schemas.match_schema import (
    LiveTacticalStats,
    MatchEvent,
    MatchStateSnapshot,
    MatchStatus,
    PlayerProfile,
    PreMatchPriorInfo,
    PriorSource,
)
from app.services.cache_service import cache_service
from app.services.live_feed import ExternalFixtureData, LiveFeed, ProviderCapabilities, espn
from app.services.live_feed.provider import FixtureListing
from app.services.live_feed_ingestor import LiveMatchManager
from app.services.live_feed_status import live_feed_status
from app.services.match_list import POLL_EVENT_PREFIX

ESPN_CAPS = ProviderCapabilities("ESPN", True, frozenset({"eng.1"}), ("eng.1",))
FD_CAPS = ProviderCapabilities("football-data.org", False, frozenset({"eng.1"}))


def _fx(
    provider: str,
    minute: float,
    score: tuple[int, int] = (0, 0),
    *,
    shots: tuple[int, int] = (0, 0),
    status: MatchStatus = "live",
    events: list[MatchEvent] | None = None,
    kickoff: datetime | None = None,
    mid: str = "1",
) -> ExternalFixtureData:
    prefix = "espn" if provider == "espn" else "fd"
    return ExternalFixtureData(
        match_id=f"{prefix}-{mid}", league_vi="L", league_en="L", home_team="Home", away_team="Away",
        home_short="HOM", away_short="AWA", current_minute=minute, added_time=4, status=status,
        state=MatchStateSnapshot(home_goals=score[0], away_goals=score[1]), lambda_home_pre=1.45, lambda_away_pre=1.12,
        live_stats=LiveTacticalStats(home_shots=shots[0], away_shots=shots[1], home_sot=shots[0] // 2,
                                     away_sot=shots[1] // 2),
        provider=provider, provider_match_id=mid, events=events or [], events_known=provider == "espn",
        kickoff=kickoff,
    )


def _point(mgr: LiveMatchManager, match_id: str, minute: float) -> Any:
    ribbon = mgr.matches.get(match_id).to_full_state().ribbon
    return next(p for p in ribbon if abs(p.minute - minute) < 1e-9)


class _Fake:
    def __init__(self, name: str, caps: ProviderCapabilities) -> None:
        self.name, self.capabilities = name, caps
        self.fixtures: list[ExternalFixtureData] = []
        self.refreshed: list[list[str]] = []

    def configured(self) -> bool:
        return True

    async def list_fixtures(self, competitions: Any, on: Any) -> FixtureListing:
        return FixtureListing(list(self.fixtures))

    async def refresh(self, ids: Any) -> list[ExternalFixtureData]:
        self.refreshed.append(sorted(ids))
        return [f for f in self.fixtures if f.provider_match_id in ids]


# --- item 6: the poller -----------------------------------------------------------------------------------------------


def test_espn_refreshes_its_matches_in_parallel(monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow(eid: str, **_kw: Any) -> ExternalFixtureData:
        await asyncio.sleep(0.3)
        return _fx("espn", 50.0, mid=eid)

    monkeypatch.setattr(espn, "fetch_espn_match_by_id_or_url", slow)
    started = time.perf_counter()
    got = asyncio.run(espn.EspnProvider().refresh([str(i) for i in range(10)]))
    took = time.perf_counter() - started
    assert len(got) == 10 and took < 1.2  # one after another: 3 s; six at a time: two rounds


def test_a_match_that_never_answers_does_not_hold_up_the_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fetch(eid: str, **_kw: Any) -> ExternalFixtureData:
        await asyncio.sleep(30.0 if eid == "stuck" else 0.01)
        return _fx("espn", 50.0, mid=eid)

    monkeypatch.setattr(espn, "fetch_espn_match_by_id_or_url", fetch)
    monkeypatch.setattr(espn, "REFRESH_DEADLINE_SECONDS", 0.4)
    started = time.perf_counter()
    got = asyncio.run(espn.EspnProvider().refresh(["a", "stuck", "b"]))
    assert sorted(f.provider_match_id for f in got) == ["a", "b"] and time.perf_counter() - started < 1.5


def test_an_overrunning_poll_is_followed_at_once() -> None:
    mgr = LiveMatchManager()
    mgr.poll_interval = 0.2
    starts: list[float] = []

    async def poll() -> int:
        starts.append(time.monotonic())
        await asyncio.sleep(0.35 if len(starts) == 1 else 0.01)  # the first poll overruns its interval
        return 0

    mgr.poll_live_external_matches_once = poll  # type: ignore[method-assign]
    live_feed_status.reset()

    async def run() -> None:
        mgr._running = True
        task = asyncio.create_task(mgr._espn_live_poll_loop())
        await asyncio.sleep(0.95)
        mgr._running = False
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(run())
    # the second poll starts when the first ends (0.35 s), not 0.2 s after that; then every 0.2 s from start to start
    assert starts[1] - starts[0] == pytest.approx(0.35, abs=0.08)
    assert starts[2] - starts[1] == pytest.approx(0.2, abs=0.08)
    snap = live_feed_status.snapshot(0)
    assert snap.polls >= 3 and snap.late_polls == 1 and snap.last_poll_seconds is not None


def test_a_friendlys_empty_standings_are_asked_for_once(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        asked.append(req.url.path)
        return httpx.Response(200, json={"children": []})  # ESPN has no standings for friendlies

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(espn, "_preferred_host", espn.ESPN_HOSTS[1])

    async def run() -> None:
        await cache_service.delete_prefix("espn_standings_v3:fifa.friendly")
        async with httpx.AsyncClient(transport=transport) as client:
            for _ in range(3):
                assert await espn.fetch_league_standings_priors(client, "fifa.friendly") == {}

    asyncio.run(run())
    assert len(asked) == 1


def test_a_fixture_past_its_kick_off_is_polled() -> None:
    fake = _Fake("espn", ESPN_CAPS)
    mgr = LiveMatchManager()
    mgr.feed = LiveFeed([fake])
    now = datetime.now(UTC)
    mgr.matches.imported(_fx("espn", 0.0, status="pre_match", kickoff=now - timedelta(minutes=2), mid="due"))
    mgr.matches.imported(_fx("espn", 0.0, status="pre_match", kickoff=now + timedelta(hours=1), mid="later"))
    mgr.matches.imported(_fx("espn", 0.0, status="pre_match", kickoff=now - timedelta(hours=5), mid="gone"))
    fake.fixtures = [_fx("espn", 1.0, mid="due")]
    asyncio.run(mgr.poll_live_external_matches_once())
    assert fake.refreshed == [["due"]] and mgr.matches.get("espn-due").status == "live"


def test_a_match_its_feed_stops_answering_for_is_flagged() -> None:
    mgr = LiveMatchManager()
    m = mgr.matches.imported(_fx("espn", 50.0))
    assert m.to_summary().feed_stale_seconds is None and m.to_summary().feed_note_en is None
    m.fed_at -= 65  # three polls without an answer
    summary = m.to_summary()
    assert summary.feed_stale_seconds is not None and summary.feed_stale_seconds >= 60
    assert summary.feed_note_en is not None and summary.feed_note_en.startswith("not updated for 1 min")
    # an answer the match ignores (ESPN's "HT" reads as 0') still shows its feed is answering
    mgr.matches.imported(_fx("espn", 0.0))
    assert mgr.matches.get("espn-1").to_summary().feed_stale_seconds is None
    # a score-only feed says so
    fd = mgr.matches.imported(_fx("football-data.org", 50.0))
    assert "score & clock only, no red cards" in (fd.to_summary().feed_note_en or "")


def test_a_stale_matchs_page_is_told_it_is_not_updated() -> None:
    fake = _Fake("espn", ESPN_CAPS)  # answers for nothing: the match's summary keeps failing
    mgr = LiveMatchManager()
    mgr.feed = LiveFeed([fake])
    m = mgr.matches.imported(_fx("espn", 50.0))
    pushed: list[Any] = []

    async def on_push(payload: Any) -> None:
        pushed.append(payload)

    mgr.subscribe(m.match_id, on_push)
    asyncio.run(mgr.poll_live_external_matches_once())
    assert pushed == []  # not stale yet: nothing changed, nothing to say
    m.fed_at -= 65
    asyncio.run(mgr.poll_live_external_matches_once())
    assert len(pushed) == 1 and pushed[0].match.feed_stale_seconds >= 60


# --- item 6, fix 8: scoreboards between summaries -------------------------------------------------------------------


def _board(
    eid: str,
    clock: str,
    score: tuple[int, int] = (1, 0),
    *,
    state: str = "in",
    reds: tuple[int, int] = (0, 0),
    shots: tuple[int, int] = (7, 4),
) -> dict[str, Any]:
    """An ESPN scoreboard entry (the fields the live refresh reads), teams "10" (home) and "20" (away)."""

    def side(where: str, tid: str, goals: int, n_shots: int) -> dict[str, Any]:
        stats = {"possessionPct": "58.0" if where == "home" else "42.0", "totalShots": str(n_shots),
                 "shotsOnTarget": str(n_shots // 2), "wonCorners": "3"}
        return {"homeAway": where, "team": {"id": tid}, "score": str(goals),
                "statistics": [{"name": k, "displayValue": v} for k, v in stats.items()]}

    details = [{"type": {"text": "Yellow Card"}, "team": {"id": "10"}, "redCard": False}]
    details += [{"type": {"text": "Red Card"}, "team": {"id": tid}, "redCard": True}
                for tid, n in (("10", reds[0]), ("20", reds[1])) for _ in range(n)]
    status = {"clock": 0.0, "displayClock": clock, "period": 2,
              "type": {"name": "STATUS_SECOND_HALF", "state": state, "completed": state == "post"}}
    return {"id": eid, "competitions": [{"status": status, "details": details,
                                         "competitors": [side("home", "10", score[0], shots[0]),
                                                         side("away", "20", score[1], shots[1])]}]}


def _known_summary(eid: str = "1") -> ExternalFixtureData:
    """A live summary at 50', 1-0, as the adapter remembers it."""
    goal = MatchEvent(id=f"espn-{eid}-g-0", minute=30.0, type="goal", team="home", player="Scorer")
    fx = replace(_fx("espn", 50.0, (1, 0), shots=(5, 3), events=[goal], mid=eid), league_slug="eng.1")
    fx.roster = [
        PlayerProfile(player_id="on", name="On", team="home", is_on_pitch=True, minutes_played=50.0, xg_per90=0.1,
                      xa_per90=0.1, penalty_conversion=0.75, gk_penalty_save_pct=0.2),
        PlayerProfile(player_id="bench", name="Bench", team="home", is_starter=False, is_on_pitch=False,
                      minutes_played=0.0, xg_per90=0.1, xa_per90=0.1, penalty_conversion=0.75, gk_penalty_save_pct=0.2),
    ]
    espn._remember_live_summary(eid, fx)
    return fx


def _refresh_with(monkeypatch: pytest.MonkeyPatch, boards: Any, ids: list[str]) -> tuple[list[Any], list[str], list[str]]:
    """EspnProvider.refresh against a fake ESPN: `boards` is the league scoreboard's events (or an HTTP status)."""
    asked: list[str] = []
    summaries: list[str] = []

    async def fake_get(_client: Any, path: str, params: Any = None) -> httpx.Response:
        asked.append(path)
        if isinstance(boards, int):
            return httpx.Response(boards)
        return httpx.Response(200, json={"events": boards})

    async def fake_summary(eid: str, **_kw: Any) -> ExternalFixtureData:
        summaries.append(eid)
        return _fx("espn", 61.0, (2, 0), mid=eid)

    monkeypatch.setattr(espn, "espn_get", fake_get)
    monkeypatch.setattr(espn, "fetch_espn_match_by_id_or_url", fake_summary)
    got = asyncio.run(espn.EspnProvider().refresh(ids))
    return got, asked, summaries


def test_a_recent_live_summary_is_brought_up_to_date_from_the_scoreboard(monkeypatch: pytest.MonkeyPatch) -> None:
    known = _known_summary()
    got, asked, summaries = _refresh_with(monkeypatch, [_board("1", "58'"), _board("2", "12'")], ["1"])
    assert summaries == [] and len(asked) == 1 and asked[0].endswith("/eng.1/scoreboard")
    (fx,) = got
    assert fx.current_minute == 58.0 and fx.events == known.events and fx.events_known
    stats = fx.live_stats
    assert (stats.home_shots, stats.away_shots, stats.home_sot, stats.home_possession, stats.home_corners) == (7, 4, 3, 58.0, 3)
    assert [p.minutes_played for p in fx.roster] == [58.0, 0.0]  # on-pitch minutes move on with the clock
    assert known.current_minute == 50.0 and known.roster[0].minutes_played == 50.0  # the remembered summary is kept
    assert (fx.lambda_home_pre, fx.lambda_away_pre) == (known.lambda_home_pre, known.lambda_away_pre)


@pytest.mark.parametrize(
    "boards",
    [
        pytest.param([_board("1", "58'", (2, 0))], id="a goal"),
        pytest.param([_board("1", "58'", reds=(0, 1))], id="a red card"),
        pytest.param([_board("1", "FT", state="post")], id="the final whistle"),
        pytest.param([_board("1", "")], id="no clock"),
        pytest.param([_board("2", "58'")], id="not on the scoreboard"),
        pytest.param(503, id="the scoreboard fails"),
    ],
)
def test_the_summary_is_fetched_when_the_scoreboard_cannot_stand_in(monkeypatch: pytest.MonkeyPatch, boards: Any) -> None:
    _known_summary()
    got, asked, summaries = _refresh_with(monkeypatch, boards, ["1"])
    assert summaries == ["1"] and len(asked) == 1 and got[0].current_minute == 61.0


def test_a_summary_is_fetched_at_least_once_a_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    _known_summary()
    espn._live_summaries["1"].fetched -= espn.LIVE_SUMMARY_MAX_AGE_SECONDS + 1  # substitutions only come with it
    got, asked, summaries = _refresh_with(monkeypatch, [_board("1", "58'")], ["1"])
    assert summaries == ["1"] and asked == []  # no recent summary in that league: no scoreboard request either


def test_a_match_without_a_recent_summary_does_not_wait_for_the_scoreboards(monkeypatch: pytest.MonkeyPatch) -> None:
    _known_summary("1")
    fetched_at: dict[str, float] = {}

    async def slow_board(_client: Any, path: str, params: Any = None) -> httpx.Response:
        await asyncio.sleep(0.5)
        return httpx.Response(200, json={"events": [_board("1", "58'")]})

    async def fake_summary(eid: str, **_kw: Any) -> ExternalFixtureData:
        fetched_at[eid] = time.perf_counter()
        return _fx("espn", 20.0, mid=eid)

    monkeypatch.setattr(espn, "espn_get", slow_board)
    monkeypatch.setattr(espn, "fetch_espn_match_by_id_or_url", fake_summary)
    started = time.perf_counter()
    got = asyncio.run(espn.EspnProvider().refresh(["1", "40002"]))
    assert sorted(f.current_minute for f in got) == [20.0, 58.0] and list(fetched_at) == ["40002"]
    assert fetched_at["40002"] - started < 0.2


def test_the_sync_reuses_a_recent_live_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    _known_summary()

    async def no_summary(eid: str, **_kw: Any) -> ExternalFixtureData:
        raise AssertionError("the summary was fetched again")

    monkeypatch.setattr(espn, "fetch_espn_match_by_id_or_url", no_summary)
    fx = asyncio.run(espn._espn_scoreboard_event(_board("1", "63'"), "eng.1", {}))
    assert fx is not None and fx.current_minute == 63.0 and fx.events_known and len(fx.events) == 1


def test_a_fetched_summary_is_remembered_while_the_match_is_live(monkeypatch: pytest.MonkeyPatch) -> None:
    parsed = [_fx("espn", 50.0, mid="401877526"), _fx("espn", 90.0, status="ft", mid="401877526")]

    async def fake_get(_client: Any, path: str, params: Any = None) -> httpx.Response:
        return httpx.Response(200, json={"header": {"league": {"slug": "eng.1"}}})

    async def no_standings(_client: Any, _slug: str) -> dict[str, Any]:
        return {}

    async def fake_parse(*_a: Any, **_kw: Any) -> ExternalFixtureData:
        return parsed.pop(0)

    monkeypatch.setattr(espn, "espn_get", fake_get)
    monkeypatch.setattr(espn, "fetch_league_standings_priors", no_standings)
    monkeypatch.setattr(espn, "parse_espn_summary_payload", fake_parse)
    asyncio.run(espn.fetch_espn_match_by_id_or_url("401877526", force_fresh=True))
    assert "401877526" in espn._live_summaries
    asyncio.run(espn.fetch_espn_match_by_id_or_url("401877526", force_fresh=True))
    assert "401877526" not in espn._live_summaries  # a finished match is fetched in full


# --- item 7: each poll's statistics ---------------------------------------------------------------------------------


def test_a_chart_point_is_drawn_the_same_after_later_polls() -> None:
    mgr = LiveMatchManager()
    for minute, shots in ((10.0, (2, 1)), (20.0, (5, 1))):
        mgr.matches.imported(_fx("espn", minute, shots=shots))
    at_20 = _point(mgr, "espn-1", 20.0)
    mgr.matches.imported(_fx("espn", 30.0, shots=(6, 9)))  # the away side takes over
    again = _point(mgr, "espn-1", 20.0)
    assert (again.home_win, again.draw, again.away_win) == (at_20.home_win, at_20.draw, at_20.away_win)


def test_a_poll_with_the_same_statistics_adds_nothing() -> None:
    """Polls come every 20 s and ESPN's statistics are fetched every 50 s: the repeats took most of a match's memory."""
    mgr = LiveMatchManager()
    for minute, shots in ((10.0, (2, 1)), (10.3, (2, 1)), (10.7, (2, 1)), (20.0, (5, 1)), (30.0, (5, 1))):
        mgr.matches.imported(_fx("espn", minute, shots=shots))
    m = mgr.matches.get("espn-1")
    assert [t for t, _ in m.stats_history] == [10.0, 20.0]
    assert m.live_stats_at(10.5).home_shots == 2 and m.live_stats_at(25.0).home_shots == 5  # type: ignore[union-attr]


def test_leakage_canary_a_minute_never_uses_a_later_polls_statistics() -> None:
    mgr = LiveMatchManager()
    for minute, shots in ((10.0, (2, 1)), (20.0, (5, 1)), (30.0, (6, 9))):
        mgr.matches.imported(_fx("espn", minute, shots=shots))
    m = mgr.matches.get("espn-1")
    seen = {t: m.live_stats_at(t) for t in (5.0, 10.0, 19.99, 20.0, 29.5)}
    assert seen[5.0] is None  # before the first poll: nothing was known
    assert seen[10.0].home_shots == 2 and seen[19.99].home_shots == 2  # type: ignore[union-attr]
    assert seen[20.0].home_shots == 5 and seen[29.5].away_shots == 1  # type: ignore[union-attr]
    # the scrubber at 25' prices with the 20' poll's statistics
    q25 = asyncio.run(mgr.query_match_minute("espn-1", 25.0))
    eng = m.build_engine(live_stats=seen[20.0], clock_minute=25.0)
    total, added = m.clock_at(25.0)
    ref = eng.query(minute=25.0, home_goals=0, away_goals=0, home_reds=0, away_reds=0, added_time=added)
    assert q25 is not None and q25.probabilities == ref.probabilities


# --- item 8: the score each poll showed, for feeds without events ----------------------------------------------------


def test_a_score_only_chart_keeps_its_points_and_its_past() -> None:
    mgr = LiveMatchManager()
    mgr.matches.imported(_fx("football-data.org", 20.0))
    mgr.matches.imported(_fx("football-data.org", 60.0, (1, 0)))
    at_60 = _point(mgr, "fd-1", 60.0)
    assert (at_60.home_goals, at_60.away_goals) == (1, 0)
    mgr.matches.imported(_fx("football-data.org", 61.0, (1, 0)))
    again = _point(mgr, "fd-1", 60.0)
    assert (again.home_win, again.home_goals) == (at_60.home_win, 1)
    early = _point(mgr, "fd-1", 30.0)
    assert (early.home_goals, early.away_goals) == (0, 0)  # the goal was first known at 60'
    q10 = asyncio.run(mgr.query_match_minute("fd-1", 10.0))
    assert q10 is not None and (q10.state.home_goals, q10.state.away_goals) == (0, 0)


def test_a_reversed_score_removes_the_goal_it_made() -> None:
    mgr = LiveMatchManager()
    mgr.matches.imported(_fx("football-data.org", 60.0, (1, 0)))
    assert [e.id for e in mgr.matches.get("fd-1").all_scripted_events] == [f"{POLL_EVENT_PREFIX}goal-home-1"]
    m = mgr.matches.imported(_fx("football-data.org", 62.0, (0, 0)))
    assert m.all_scripted_events == [] and m.var_rollback_count == 1
    assert (_point(mgr, "fd-1", 60.0).home_goals, m.snapshot().state.home_goals) == (0, 0)


def test_real_events_replace_the_ones_made_from_the_score() -> None:
    mgr = LiveMatchManager()
    mgr.matches.imported(_fx("espn", 50.0, (0, 0)))
    # ESPN's summary failed: its scoreboard entry shows a goal, so one is made at 52'
    mgr.matches.imported(replace(_fx("espn", 52.0, (1, 0)), events_known=False))
    assert [e.id for e in mgr.matches.get("espn-1").all_scripted_events] == [f"{POLL_EVENT_PREFIX}goal-home-1"]
    goal = MatchEvent(id="espn-g1", minute=51.0, type="goal", team="home", player="Scorer")
    m = mgr.matches.imported(_fx("espn", 53.0, (1, 0), events=[goal]))
    assert [e.id for e in m.all_scripted_events] == ["espn-g1"]


# --- item 12: the pre-match prior once the match has kicked off ------------------------------------------------------


def _rated(fx: ExternalFixtureData, rates: tuple[float, float], source: PriorSource) -> ExternalFixtureData:
    return replace(fx, lambda_home_pre=rates[0], lambda_away_pre=rates[1], prior=PreMatchPriorInfo(source=source))


def test_a_kicked_off_match_keeps_its_prior() -> None:
    mgr = LiveMatchManager()
    mgr.matches.imported(_rated(_fx("espn", 0.0, status="pre_match"), (1.45, 1.12), "standings"))
    mgr.matches.imported(_rated(_fx("espn", 10.0), (1.45, 1.12), "standings"))
    at_10 = _point(mgr, "espn-1", 10.0)
    # the hourly standings refresh moves the rates with no match event: they stay
    m = mgr.matches.imported(_rated(_fx("espn", 30.0), (1.70, 0.95), "standings"))
    assert (m.lambda_home_pre, m.lambda_away_pre, m.prior and m.prior.source) == (1.45, 1.12, "standings")
    assert _point(mgr, "espn-1", 10.0).home_win == at_10.home_win  # so the chart is not redrawn
    # finished: a finished fixture never uses standings, so the feed sends the fallback; the match keeps its prior
    m = mgr.matches.imported(_rated(_fx("espn", 90.0, status="ft"), (1.50, 1.15), "fallback"))
    assert (m.lambda_home_pre, m.lambda_away_pre, m.prior and m.prior.source) == (1.45, 1.12, "standings")
    assert m.prior_upgraded_at is None and "updated at" not in m.headline_en


def test_before_kick_off_the_prior_follows_each_poll() -> None:
    mgr = LiveMatchManager()
    mgr.matches.imported(_rated(_fx("espn", 0.0, status="pre_match"), (1.50, 1.15), "fallback"))
    m = mgr.matches.imported(_rated(_fx("espn", 0.0, status="pre_match"), (1.62, 1.01), "club_elo_glm"))
    assert (m.lambda_home_pre, m.prior_upgraded_at) == (1.62, None)
    m = mgr.matches.imported(_rated(_fx("espn", 1.0), (1.60, 1.03), "club_elo_glm"))
    assert m.lambda_home_pre == 1.60  # the first poll after kick-off is still the pre-match one


def test_only_an_upgrade_from_the_fallback_is_taken_and_the_headline_says_so() -> None:
    mgr = LiveMatchManager()
    # a cold start: the ratings index is still loading at the first poll, so the fixture has the fallback
    mgr.matches.imported(_rated(_fx("espn", 10.0), (1.50, 1.15), "fallback"))
    m = mgr.matches.imported(_rated(_fx("espn", 25.0), (1.80, 0.90), "club_elo_glm"))
    assert (m.lambda_home_pre, m.lambda_away_pre, m.prior_upgraded_at) == (1.80, 0.90, 25.0)
    assert "updated at 25'" in m.headline_en and "phút 25'" in m.headline_vi
    m = mgr.matches.imported(_rated(_fx("espn", 40.0), (1.20, 1.30), "standings"))
    assert (m.lambda_home_pre, m.lambda_away_pre, m.prior_upgraded_at) == (1.80, 0.90, 25.0)
    assert "updated at 25'" in m.headline_en
    # a score-only feed taking over keeps the rates too
    m = mgr.matches.imported(
        _rated(replace(_fx("football-data.org", 50.0), match_id="espn-1"), (1.50, 1.15), "fallback")
    )
    assert (m.lambda_home_pre, m.prior and m.prior.source) == (1.80, "club_elo_glm")
