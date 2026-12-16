"""Live feed matches over time (plan 07, items 6, 7 and 8):
- the poller refreshes in parallel within a deadline, on a start-to-start schedule, picks up kick-offs, and a match
  its feed stops answering for is flagged as not updated;
- every chart point is drawn from what was known at its minute (each poll's statistics, and the score each poll
  showed for feeds without events), so no point changes after it is drawn and no earlier minute sees a later one.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from app.schemas.match_schema import LiveTacticalStats, MatchEvent, MatchStateSnapshot, MatchStatus
from app.services.cache_service import cache_service
from app.services.live_feed import ExternalFixtureData, LiveFeed, ProviderCapabilities, espn
from app.services.live_feed.provider import FixtureListing
from app.services.live_feed_ingestor import POLL_EVENT_PREFIX, LiveMatchManager
from app.services.live_feed_status import live_feed_status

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
    ribbon = mgr._matches[match_id].to_full_state().ribbon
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
    mgr._upsert_external_fixture(_fx("espn", 0.0, status="pre_match", kickoff=now - timedelta(minutes=2), mid="due"))
    mgr._upsert_external_fixture(_fx("espn", 0.0, status="pre_match", kickoff=now + timedelta(hours=1), mid="later"))
    mgr._upsert_external_fixture(_fx("espn", 0.0, status="pre_match", kickoff=now - timedelta(hours=5), mid="gone"))
    fake.fixtures = [_fx("espn", 1.0, mid="due")]
    asyncio.run(mgr.poll_live_external_matches_once())
    assert fake.refreshed == [["due"]] and mgr._matches["espn-due"].status == "live"


def test_a_match_its_feed_stops_answering_for_is_flagged() -> None:
    mgr = LiveMatchManager()
    m = mgr._upsert_external_fixture(_fx("espn", 50.0))
    assert m.to_summary().feed_stale_seconds is None and m.to_summary().feed_note_en is None
    m.fed_at -= 65  # three polls without an answer
    summary = m.to_summary()
    assert summary.feed_stale_seconds is not None and summary.feed_stale_seconds >= 60
    assert summary.feed_note_en is not None and summary.feed_note_en.startswith("not updated for 1 min")
    # an answer the match ignores (ESPN's "HT" reads as 0') still shows its feed is answering
    mgr._upsert_external_fixture(_fx("espn", 0.0))
    assert mgr._matches["espn-1"].to_summary().feed_stale_seconds is None
    # a score-only feed says so
    fd = mgr._upsert_external_fixture(_fx("football-data.org", 50.0))
    assert "score & clock only, no red cards" in (fd.to_summary().feed_note_en or "")


def test_a_stale_matchs_page_is_told_it_is_not_updated() -> None:
    fake = _Fake("espn", ESPN_CAPS)  # answers for nothing: the match's summary keeps failing
    mgr = LiveMatchManager()
    mgr.feed = LiveFeed([fake])
    m = mgr._upsert_external_fixture(_fx("espn", 50.0))
    pushed: list[Any] = []

    async def on_push(payload: Any) -> None:
        pushed.append(payload)

    mgr.subscribe(m.match_id, on_push)
    asyncio.run(mgr.poll_live_external_matches_once())
    assert pushed == []  # not stale yet: nothing changed, nothing to say
    m.fed_at -= 65
    asyncio.run(mgr.poll_live_external_matches_once())
    assert len(pushed) == 1 and pushed[0].match.feed_stale_seconds >= 60


# --- item 7: each poll's statistics ---------------------------------------------------------------------------------


def test_a_chart_point_is_drawn_the_same_after_later_polls() -> None:
    mgr = LiveMatchManager()
    for minute, shots in ((10.0, (2, 1)), (20.0, (5, 1))):
        mgr._upsert_external_fixture(_fx("espn", minute, shots=shots))
    at_20 = _point(mgr, "espn-1", 20.0)
    mgr._upsert_external_fixture(_fx("espn", 30.0, shots=(6, 9)))  # the away side takes over
    again = _point(mgr, "espn-1", 20.0)
    assert (again.home_win, again.draw, again.away_win) == (at_20.home_win, at_20.draw, at_20.away_win)


def test_leakage_canary_a_minute_never_uses_a_later_polls_statistics() -> None:
    mgr = LiveMatchManager()
    for minute, shots in ((10.0, (2, 1)), (20.0, (5, 1)), (30.0, (6, 9))):
        mgr._upsert_external_fixture(_fx("espn", minute, shots=shots))
    m = mgr._matches["espn-1"]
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
    mgr._upsert_external_fixture(_fx("football-data.org", 20.0))
    mgr._upsert_external_fixture(_fx("football-data.org", 60.0, (1, 0)))
    at_60 = _point(mgr, "fd-1", 60.0)
    assert (at_60.home_goals, at_60.away_goals) == (1, 0)
    mgr._upsert_external_fixture(_fx("football-data.org", 61.0, (1, 0)))
    again = _point(mgr, "fd-1", 60.0)
    assert (again.home_win, again.home_goals) == (at_60.home_win, 1)
    early = _point(mgr, "fd-1", 30.0)
    assert (early.home_goals, early.away_goals) == (0, 0)  # the goal was first known at 60'
    q10 = asyncio.run(mgr.query_match_minute("fd-1", 10.0))
    assert q10 is not None and (q10.state.home_goals, q10.state.away_goals) == (0, 0)


def test_a_reversed_score_removes_the_goal_it_made() -> None:
    mgr = LiveMatchManager()
    mgr._upsert_external_fixture(_fx("football-data.org", 60.0, (1, 0)))
    assert [e.id for e in mgr._matches["fd-1"].all_scripted_events] == [f"{POLL_EVENT_PREFIX}goal-home-1"]
    m = mgr._upsert_external_fixture(_fx("football-data.org", 62.0, (0, 0)))
    assert m.all_scripted_events == [] and m.var_rollback_count == 1
    assert (_point(mgr, "fd-1", 60.0).home_goals, m.snapshot().state.home_goals) == (0, 0)


def test_real_events_replace_the_ones_made_from_the_score() -> None:
    mgr = LiveMatchManager()
    mgr._upsert_external_fixture(_fx("espn", 50.0, (0, 0)))
    # ESPN's summary failed: its scoreboard entry shows a goal, so one is made at 52'
    mgr._upsert_external_fixture(replace(_fx("espn", 52.0, (1, 0)), events_known=False))
    assert [e.id for e in mgr._matches["espn-1"].all_scripted_events] == [f"{POLL_EVENT_PREFIX}goal-home-1"]
    goal = MatchEvent(id="espn-g1", minute=51.0, type="goal", team="home", player="Scorer")
    m = mgr._upsert_external_fixture(_fx("espn", 53.0, (1, 0), events=[goal]))
    assert [e.id for e in m.all_scripted_events] == ["espn-g1"]
