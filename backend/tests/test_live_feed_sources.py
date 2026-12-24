"""Which feed a live match comes from, and what may update it (plan 07, items 2, 9 and 10):
- ESPN (full detail) is asked first; a competition it answered for is not asked of the score-only feeds, one it
  failed on is; one match listed by two feeds is kept once, and a match followed from a score-only feed switches to
  ESPN when ESPN comes back, keeping its id;
- the sync never overwrites newer or more detailed poll data, and a VAR notice means a real reversal;
- football-data.org's extra time, the break before it, shoot-outs and suspensions keep the match updating.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.engine.club_ratings import ClubPriorConfig, ClubRatingsIndex, ClubResult, team_id
from app.engine.fitted_params import get_fitted_params
from app.engine.trajectory import TrajectoryEngine
from app.main import app
from app.schemas.match_schema import MatchEvent, MatchStateSnapshot, MatchStatus
from app.services.live_feed import ExternalFixtureData, FeedUnavailableError, LiveFeed, ProviderCapabilities
from app.services.live_feed import football_data as fdp
from app.services.live_feed.provider import FixtureListing
from app.services.live_feed_ingestor import LiveMatchManager, live_match_manager
from app.services.prematch_prior import PreMatchPrior

KICKOFF = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)
ESPN_CAPS = ProviderCapabilities("ESPN", True, frozenset({"eng.1", "esp.1"}), ("eng.1", "esp.1"))
FD_CAPS = ProviderCapabilities("football-data.org", False, frozenset({"eng.1", "esp.1", "ned.1"}))
AF_CAPS = ProviderCapabilities("API-Football", False, live_only=True)


def _club_prior() -> PreMatchPrior:
    """A ratings index of four English clubs: team ids resolve any feed spelling ("Spurs", "Tottenham Hotspur FC")."""
    clubs = ("Man United", "Liverpool", "Tottenham", "Arsenal")
    rows, d = [], date(2025, 8, 9)
    for rnd in range(4):
        for i, h in enumerate(clubs):
            for a in clubs[i + 1 :]:
                home, away = (h, a) if rnd % 2 == 0 else (a, h)
                rows.append(ClubResult(d, team_id("E0", home), team_id("E0", away), 1, 1, "E0"))
                d += timedelta(days=3)
    return PreMatchPrior.with_indexes(club=ClubRatingsIndex(rows, config=ClubPriorConfig(glm_l2_tau=1.0)))


PRIOR = _club_prior()


class _Fake:
    def __init__(self, name: str, caps: ProviderCapabilities) -> None:
        self.name, self.capabilities = name, caps
        self.fixtures: list[ExternalFixtureData] = []
        self.answered: frozenset[str] | None = None
        self.error: str | None = None
        self.asked: list[Any] = []

    def configured(self) -> bool:
        return True

    async def list_fixtures(self, competitions: Any, on: Any) -> FixtureListing:
        self.asked.append(sorted(competitions) if competitions is not None else None)
        if self.error:
            raise FeedUnavailableError(self.error)
        return FixtureListing([_copy(f) for f in self.fixtures], self.answered)

    async def refresh(self, ids: Any) -> list[ExternalFixtureData]:
        return [_copy(f) for f in self.fixtures if f.provider_match_id in ids]


def _copy(fx: ExternalFixtureData, **over: Any) -> ExternalFixtureData:
    return ExternalFixtureData(**{**fx.__dict__, "identity": frozenset(), **over})


def _fx(
    provider: str,
    mid: str,
    home: str,
    away: str,
    *,
    minute: float = 30.0,
    score: tuple[int, int] = (1, 0),
    reds: tuple[int, int] = (0, 0),
    status: MatchStatus = "live",
    alt: tuple[str, str] = ("", ""),
    events: list[MatchEvent] | None = None,
    known: bool = True,
) -> ExternalFixtureData:
    prefix = {"espn": "espn", "football-data.org": "fd", "api-football": "ext"}[provider]
    return ExternalFixtureData(
        match_id=f"{prefix}-{mid}", league_vi="L", league_en="L", home_team=home, away_team=away,
        home_short=home[:3].upper(), away_short=away[:3].upper(), current_minute=minute, added_time=4, status=status,
        state=MatchStateSnapshot(home_goals=score[0], away_goals=score[1], home_reds=reds[0], away_reds=reds[1]),
        league_slug="eng.1", provider=provider, provider_match_id=mid, home_alt_name=alt[0], away_alt_name=alt[1],
        kickoff=KICKOFF, events=events or [], events_known=known and provider == "espn",
    )


def _feeds() -> tuple[_Fake, _Fake, _Fake, LiveFeed]:
    es, fd, af = _Fake("espn", ESPN_CAPS), _Fake("football-data.org", FD_CAPS), _Fake("api-football", AF_CAPS)
    return es, fd, af, LiveFeed([es, fd, af], prior=PRIOR)


def _manager(feed: LiveFeed) -> LiveMatchManager:
    mgr = LiveMatchManager()
    mgr.feed = feed
    return mgr


def _external(mgr: LiveMatchManager) -> dict[str, Any]:
    return {m.match_id: m for m in mgr.matches if m.mode == "external"}


# --- item 2: which feed lists what ----------------------------------------------------------------------------------


def test_default_feed_order_is_most_detailed_first() -> None:
    assert [p.name for p in LiveFeed(prior=PRIOR).providers] == ["espn", "football-data.org", "api-football"]


def test_espn_answered_so_score_only_feeds_are_not_asked_for_its_leagues() -> None:
    es, fd, af, feed = _feeds()
    es.fixtures = [_fx("espn", "1", "Manchester United", "Liverpool")]
    af.fixtures = [_fx("api-football", "9", "Man Utd", "Liverpool FC")]
    got = asyncio.run(feed.sync())
    assert es.asked == [["eng.1", "esp.1"]] and fd.asked == [["ned.1"]]  # only what ESPN does not carry
    assert [f.match_id for f in got] == ["espn-1"]  # API-Football's copy of the same match is dropped


def test_espn_refused_so_football_data_covers_its_leagues() -> None:
    es, fd, _af, feed = _feeds()
    es.error = "HTTP 403"
    fd.fixtures = [_fx("football-data.org", "5", "Man United", "Liverpool")]
    got = asyncio.run(feed.sync(["eng.1", "esp.1"]))
    assert fd.asked == [["eng.1", "esp.1"]] and [f.match_id for f in got] == ["fd-5"]


def test_a_league_espn_failed_on_falls_through_alone() -> None:
    es, fd, _af, feed = _feeds()
    es.answered = frozenset({"eng.1"})  # esp.1's scoreboard failed
    asyncio.run(feed.sync(["eng.1", "esp.1"]))
    assert fd.asked == [["esp.1"]]


def test_one_match_under_two_spellings_is_listed_once_from_the_first_feed() -> None:
    es, _fd, af, feed = _feeds()
    es.fixtures = [_fx("espn", "1", "Tottenham Hotspur", "Arsenal", alt=("Spurs", ""))]
    af.fixtures = [
        _fx("api-football", "9", "Tottenham Hotspur FC", "Arsenal FC"),  # resolved to the same clubs
        _fx("api-football", "10", "Liverpool", "Arsenal"),  # another match
    ]
    got = asyncio.run(feed.sync())
    assert [f.match_id for f in got] == ["espn-1", "ext-10"]
    # the same pairing a week later is another match
    af.fixtures = [_copy(_fx("api-football", "11", "Spurs", "Arsenal"), kickoff=KICKOFF + timedelta(days=7))]
    assert [f.match_id for f in asyncio.run(feed.sync())] == ["espn-1", "ext-11"]


def test_a_match_followed_from_football_data_switches_to_espn_and_keeps_its_id() -> None:
    es, fd, _af, feed = _feeds()
    mgr = _manager(feed)
    es.error = "HTTP 403"
    fd.fixtures = [_fx("football-data.org", "5", "Man United", "Liverpool", alt=("Manchester United FC", "Liverpool FC"))]
    asyncio.run(mgr.sync_external_matches())
    assert list(_external(mgr)) == ["fd-5"] and mgr.matches.get("fd-5").provider == "football-data.org"

    # ESPN is back, with a red card football-data.org does not carry
    es.error = None
    red = MatchEvent(id="r1", minute=31.0, type="red_card", team="away", player="X")
    es.fixtures = [_fx("espn", "77", "Manchester United", "Liverpool", minute=32.0, reds=(0, 1), events=[red])]
    asyncio.run(mgr.sync_external_matches())
    m = mgr.matches.get("fd-5")
    assert list(_external(mgr)) == ["fd-5"] and (m.provider, m.provider_match_id) == ("espn", "77")
    assert m.snapshot().state.away_reds == 1

    # the poller now refreshes it from ESPN, under the same id
    es.fixtures = [_copy(es.fixtures[0], current_minute=34.0)]
    asyncio.run(mgr.poll_live_external_matches_once())
    assert list(_external(mgr)) == ["fd-5"] and mgr.matches.get("fd-5").current_minute == 34.0
    # football-data.org listing it again does not take it back while ESPN keeps it updated
    es.error, fd.fixtures = "HTTP 403", [_copy(fd.fixtures[0], current_minute=40.0)]
    asyncio.run(mgr.sync_external_matches())
    assert mgr.matches.get("fd-5").provider == "espn" and mgr.matches.get("fd-5").current_minute == 34.0


def test_score_only_headline_says_red_cards_are_not_tracked() -> None:
    mgr = _manager(_feeds()[3])
    m = mgr.matches.imported(_fx("football-data.org", "5", "Man United", "Liverpool"))
    assert "no red cards" in m.headline_en and "không có thẻ đỏ" in m.headline_vi


# --- item 9: the sync never overwrites newer or more detailed poll data ---------------------------------------------


def _polled_espn_match(mgr: LiveMatchManager, minute: float = 62.0) -> None:
    red = MatchEvent(id="r1", minute=55.0, type="red_card", team="away", player="X")
    goal = MatchEvent(id="g1", minute=20.0, type="goal", team="home", player="Y")
    mgr.matches.imported(
        _fx("espn", "1", "Manchester United", "Liverpool", minute=minute, reds=(0, 1), events=[goal, red])
    )


def test_a_scoreboard_fallback_keeps_the_red_card_and_raises_no_notice() -> None:
    es, _fd, _af, feed = _feeds()
    mgr = _manager(feed)
    _polled_espn_match(mgr)
    before = mgr.matches.get("espn-1").snapshot().query.probabilities.home_win
    # the sync's summary failed: ESPN's scoreboard entry, with short names, no events and no cards
    es.fixtures = [_fx("espn", "1", "Man Utd", "Liverpool", minute=63.0, known=False)]
    asyncio.run(mgr.sync_external_matches())
    assert mgr.matches.get("espn-1").current_minute == 62.0  # the poller owns a match it has just updated
    mgr.matches.get("espn-1").fed_at -= 3600  # the poller has gone quiet: the scoreboard's score and clock are taken
    asyncio.run(mgr.sync_external_matches())
    m = mgr.matches.get("espn-1")
    assert m.current_minute == 63.0 and m.home_team == "Manchester United" and len(m.all_scripted_events) == 2
    assert m.snapshot().state.away_reds == 1 and m.var_rollback_count == 0 and not m.last_var_notice_en
    assert m.snapshot().query.probabilities.home_win == pytest.approx(before, abs=0.02)


def test_a_stale_sync_never_rolls_a_match_back() -> None:
    es, _fd, _af, feed = _feeds()
    mgr = _manager(feed)
    _polled_espn_match(mgr)  # 62', 1-0
    es.fixtures = [_fx("espn", "1", "Manchester United", "Liverpool", minute=60.0, score=(0, 0))]  # fetched at 60'
    asyncio.run(mgr.sync_external_matches())
    mgr.matches.get("espn-1").fed_at -= 3600
    asyncio.run(mgr.sync_external_matches())  # even when the poller is quiet: an older answer from the same feed
    m = mgr.matches.get("espn-1")
    assert m.current_minute == 62.0 and m.snapshot().state.home_goals == 1
    assert m.var_rollback_count == 0 and not m.last_var_notice_en
    # a clock with no number (ESPN's "HT" reads as 0') never moves a live match back either
    mgr.matches.imported(_fx("espn", "1", "Manchester United", "Liverpool", minute=0.0, events=[]))
    assert mgr.matches.get("espn-1").current_minute == 62.0


def test_an_answer_with_nothing_new_costs_no_new_evaluation(monkeypatch: pytest.MonkeyPatch) -> None:
    es, _fd, _af, feed = _feeds()
    mgr = _manager(feed)
    goals = [MatchEvent(id=f"g{i}", minute=20.0 + i, type="goal", team="home", player="Y") for i in range(2)]
    es.fixtures = [_fx("espn", "1", "Manchester United", "Liverpool", minute=94.0, score=(2, 0), status="ft", events=goals)]
    queries: list[float] = []
    real = TrajectoryEngine.query

    def counting(self: TrajectoryEngine, minute: float, *args: Any, **kwargs: Any) -> Any:
        queries.append(minute)
        return real(self, minute, *args, **kwargs)

    monkeypatch.setattr(TrajectoryEngine, "query", counting)
    first = asyncio.run(mgr.sync_external_matches())
    asked = len(queries)
    assert asked > 0
    assert asyncio.run(mgr.sync_external_matches()) == first and len(queries) == asked
    es.fixtures = [_copy(es.fixtures[0], state=MatchStateSnapshot(home_goals=3, away_goals=0))]  # a late correction
    asyncio.run(mgr.sync_external_matches())
    assert len(queries) > asked and _external(mgr)["espn-1"].snapshot().state.home_goals == 3


def test_a_page_shows_what_the_last_sync_found(monkeypatch: pytest.MonkeyPatch) -> None:
    es, _fd, _af, feed = _feeds()
    mgr = _manager(feed)
    monkeypatch.setattr(live_match_manager, "matches", mgr.matches)
    with TestClient(app) as client:
        for status, score, minute in (("pre_match", (0, 0), 0.0), ("ft", (3, 0), 94.0)):
            es.fixtures = [_fx("espn", "1", "Manchester United", "Liverpool", minute=minute, score=score, status=status)]  # type: ignore[arg-type]
            asyncio.run(mgr.sync_external_matches())
            shown = client.get("/api/v1/matches/espn-1/state").json()["match"]
            assert (shown["status"], shown["state"]["home_goals"]) == (status, score[0])


def test_a_knockout_match_listed_before_kick_off_shows_as_one_once_live() -> None:
    matches = _manager(_feeds()[3]).matches
    matches.found(_fx("espn", "1", "A", "B", minute=0.0, status="pre_match"), shared=True)  # the list does not say
    live = matches.polled(_copy(_fx("espn", "1", "A", "B", minute=1.0), knockout_enabled=True))
    assert live is not None and live.to_summary().knockout.enabled
    # a later answer without its summary does not take it back
    later = matches.polled(_fx("espn", "1", "A", "B", minute=2.0, known=False))
    assert later is not None and later.current_minute == 2.0 and later.to_summary().knockout.enabled


def test_a_real_reversal_still_raises_the_notice() -> None:
    mgr = _manager(_feeds()[3])
    mgr.matches.imported(_fx("espn", "1", "Manchester United", "Liverpool", minute=62.0, score=(2, 0)))
    m = mgr.matches.imported(_fx("espn", "1", "Manchester United", "Liverpool", minute=64.0, score=(1, 0)))
    assert m.var_rollback_count == 1 and "disallowed goal" in m.last_var_notice_en


def test_a_finished_match_never_goes_back_to_live() -> None:
    mgr = _manager(_feeds()[3])
    mgr.matches.imported(_fx("espn", "1", "A", "B", minute=94.0, status="ft"))
    m = mgr.matches.imported(_fx("espn", "1", "A", "B", minute=93.0))
    assert m.status == "ft"


# --- item 10: football-data.org extra time, shoot-outs and suspensions ----------------------------------------------


def _fd_raw(status: str, *, duration: str = "REGULAR", score: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": 555, "status": status, "utcDate": KICKOFF.isoformat().replace("+00:00", "Z"), "stage": "LAST_16",
        "competition": {"code": "CL", "name": "UEFA Champions League"},
        "homeTeam": {"name": "Arsenal FC", "shortName": "Arsenal"},
        "awayTeam": {"name": "Liverpool FC", "shortName": "Liverpool"},
        "score": {"duration": duration, "fullTime": {"home": 1, "away": 1}, **(score or {})},
    }


def _parse(status: str, after_min: float, **kw: Any) -> dict[str, Any]:
    p = fdp.parse_football_data_match(_fd_raw(status, **kw), now=KICKOFF + timedelta(minutes=after_min))
    assert p is not None, status
    return p


def test_football_data_statuses_through_extra_time() -> None:
    fp = get_fitted_params()
    p99 = fp.stoppage_2h_remaining.p99_min
    first = _parse("IN_PLAY", 30)
    assert (first["status"], first["total_minutes"], first["minute"]) == ("live", 90, 30.0)
    assert (_parse("PAUSED", 50)["minute"], _parse("PAUSED", 50)["total_minutes"]) == (45.0, 90)  # half-time
    before_et = _parse("PAUSED", 112)  # the break before extra time
    assert (before_et["status"], before_et["total_minutes"], before_et["minute"]) == ("live", 120, 90.0)
    et_score = {"regularTime": {"home": 1, "away": 1}, "extraTime": {"home": 1, "away": 0}, "fullTime": {"home": 2, "away": 1}}
    et = _parse("EXTRA_TIME", 130, duration="EXTRA_TIME", score=et_score)
    expected = 130 - fp.mean_stoppage_1h_min - 15 - fp.mean_stoppage_2h_min - 5
    assert et["total_minutes"] == 120 and et["minute"] == pytest.approx(expected) and et["minute_estimated"]
    assert (et["state"].home_goals, et["state"].away_goals) == (2, 1)
    assert _parse("EXTRA_TIME", 400, duration="EXTRA_TIME")["minute"] == pytest.approx(120 + p99)
    pens_score = {"regularTime": {"home": 1, "away": 1}, "extraTime": {"home": 0, "away": 0},
                  "penalties": {"home": 3, "away": 2}, "fullTime": {"home": 4, "away": 3}}
    pens = _parse("PENALTY_SHOOTOUT", 160, duration="PENALTY_SHOOTOUT", score=pens_score)
    assert pens["shootout"] and (pens["status"], pens["total_minutes"], pens["minute"], pens["added_time"]) == (
        "live", 120, 120.0, 0
    )
    assert (pens["state"].home_goals, pens["state"].away_goals) == (1, 1)  # the shoot-out's penalties are not goals
    # without the split, 'fullTime' less the penalties
    alone = _parse("PENALTY_SHOOTOUT", 160, duration="PENALTY_SHOOTOUT", score={"penalties": {"home": 3, "away": 2},
                                                                               "fullTime": {"home": 4, "away": 3}})
    assert (alone["state"].home_goals, alone["state"].away_goals) == (1, 1)
    suspended = _parse("SUSPENDED", 70)
    assert suspended["suspended"] and suspended["status"] == "live"
    done = _parse("FINISHED", 170, duration="EXTRA_TIME", score=et_score)
    assert (done["status"], done["total_minutes"], done["minute"]) == ("ft", 120, 120.0)


def test_a_football_data_match_keeps_updating_through_extra_time_and_a_shoot_out() -> None:
    mgr = _manager(_feeds()[3])
    level = {"regularTime": {"home": 1, "away": 1}, "extraTime": {"home": 0, "away": 0}, "fullTime": {"home": 1, "away": 1}}
    steps = [
        ("IN_PLAY", 80, "REGULAR"), ("IN_PLAY", 108, "REGULAR"), ("PAUSED", 112, "REGULAR"),
        ("EXTRA_TIME", 125, "EXTRA_TIME"), ("EXTRA_TIME", 140, "EXTRA_TIME"),
        ("PENALTY_SHOOTOUT", 160, "PENALTY_SHOOTOUT"), ("FINISHED", 170, "PENALTY_SHOOTOUT"),
    ]
    seen = []
    for status, after, duration in steps:
        raw = _fd_raw(status, duration=duration, score=level if duration != "REGULAR" else None)
        parsed = fdp.parse_football_data_match(raw, now=KICKOFF + timedelta(minutes=after))
        assert parsed is not None
        m = mgr.matches.imported(asyncio.run(fdp.football_data_fixture(parsed, PreMatchPrior.offline())))
        snap = m.snapshot()
        seen.append((m.status, m.total_minutes, m.current_minute))
        if status in ("EXTRA_TIME", "IN_PLAY", "PAUSED"):
            assert snap.query.phi_time > 0, status  # still being played
        else:
            assert snap.query.probabilities.draw == pytest.approx(1.0), status  # 1-1 after 120': settled
    assert [s[0] for s in seen] == ["live"] * 6 + ["ft"]
    assert [s[1] for s in seen] == [90, 90, 120, 120, 120, 120, 120]
    # within each length the clock only moves on (it is re-read once extra time is known: 90'+1' is 90')
    for (_s1, t1, m1), (_s2, t2, m2) in zip(seen, seen[1:], strict=False):
        assert m2 >= m1 or t2 != t1
    assert all(m >= 90.0 for _s, t, m in seen if t == 120)


def test_a_suspended_football_data_match_keeps_its_clock() -> None:
    mgr = _manager(_feeds()[3])

    def fixture(status: str, after: float) -> ExternalFixtureData:
        parsed = fdp.parse_football_data_match(_fd_raw(status), now=KICKOFF + timedelta(minutes=after))
        assert parsed is not None
        return asyncio.run(fdp.football_data_fixture(parsed, PreMatchPrior.offline()))

    before = mgr.matches.imported(fixture("IN_PLAY", 87)).current_minute
    m = mgr.matches.imported(fixture("SUSPENDED", 100))
    assert m.status == "live" and m.current_minute == before and "suspended" in m.headline_en
