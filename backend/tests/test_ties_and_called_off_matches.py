"""Second legs count the first one, a match called off does not stay live, and a sync answers with what it found."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.schemas.match_schema import LiveTacticalStats, MatchEvent, MatchStateSnapshot
from app.services.live_feed import ExternalFixtureData, FeedUnavailableError, LiveFeed, ProviderCapabilities, espn
from app.services.live_feed import football_data as fdp
from app.services.live_feed.provider import FixtureListing
from app.services.live_feed_ingestor import LiveMatchManager
from app.services.match_list import MatchList
from app.services.prematch_prior import PreMatchPrior

KICKOFF = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)
OFFLINE = PreMatchPrior.offline()
MILAN, FEYENOORD = "103", "142"


# --- two-leg ties ---------------------------------------------------------------------------------------------------


def _comp(
    score: tuple[int, int], aggregate: tuple[int, int] | None, *, state: str = "in", leg: int | None = 2, clock: str = "60'",
    round_name: str = "Quarterfinals", name: str = "", completed: bool | None = None,
) -> dict[str, Any]:
    """The part of a scoreboard entry and of a summary's header ESPN writes the same way."""
    sides = []
    for i, (where, tid) in enumerate((("home", MILAN), ("away", FEYENOORD))):
        side: dict[str, Any] = {"homeAway": where, "score": str(score[i]), "team": {"id": tid, "displayName": f"Team {tid}"}}
        if aggregate is not None:
            side["aggregateScore"] = float(aggregate[i])
        sides.append(side)
    status = {"displayClock": clock, "period": 2, "type": {
        "name": name, "state": state, "completed": state == "post" if completed is None else completed}}
    comp = {"date": "2026-12-12T20:00Z", "status": status, "competitors": sides,
            "altGameNote": f"UEFA Champions League, {round_name}"}
    return comp if leg is None else {**comp, "leg": {"value": leg}}


def _met(home: str, away: str, score: tuple[int, int], day: str) -> dict[str, Any]:
    return {"date": day, "statusType": {"state": "post", "completed": True}, "competitors": [
        {"homeAway": "home", "team": {"id": home}, "score": str(score[0])},
        {"homeAway": "away", "team": {"id": away}, "score": str(score[1])}]}


# as the summary lists them, the last one first: a league match between the legs, the first leg (3-0), an older match
MEETINGS = [_met(FEYENOORD, MILAN, (1, 1), "2026-12-08"), _met(FEYENOORD, MILAN, (3, 0), "2026-12-04"),
            _met(MILAN, FEYENOORD, (5, 5), "2021-01-01")]


def _summary(comp: dict[str, Any], slug: str = "uefa.champions", meetings: list[dict[str, Any]] | None = None) -> ExternalFixtureData:
    round_name = comp["altGameNote"].split(", ")[1]
    goals = [int(c["score"]) for c in comp["competitors"]]
    payload = {
        "header": {"league": {"slug": slug, "name": "L"}, "season": {"name": f"2026-27 L, {round_name}"}, "competitions": [comp]},
        "keyEvents": [{"type": {"text": "Goal"}, "team": {"id": tid}, "clock": {"displayValue": f"{10 + n}'"}}
                      for tid, scored in zip((MILAN, FEYENOORD), goals, strict=True) for n in range(scored)],
        "seasonseries": [{"type": "head-to-head", "events": MEETINGS if meetings is None else meetings}],
    }
    fx = asyncio.run(espn.parse_espn_summary_payload("7", payload, {}, OFFLINE))
    assert fx is not None
    return fx


def _listed(comp: dict[str, Any], slug: str = "uefa.champions") -> ExternalFixtureData:
    fx = asyncio.run(espn._espn_scoreboard_event({"id": "7", "competitions": [comp]}, slug, {}, OFFLINE))
    assert fx is not None
    return fx


@pytest.mark.parametrize(
    ("score", "aggregate"),
    [
        pytest.param((0, 0), (0, 3), id="no goal yet: the aggregate is the first leg"),
        pytest.param((2, 1), (0, 3), id="an aggregate without this leg's goals"),
        pytest.param((2, 1), (2, 4), id="an aggregate with them"),
    ],
)
def test_a_second_leg_in_play_knows_the_first(score: tuple[int, int], aggregate: tuple[int, int]) -> None:
    fx = _summary(_comp(score, aggregate))
    assert fx.knockout_enabled and fx.first_leg == (0, 3)


def test_a_second_leg_on_the_scoreboard_knows_the_first() -> None:
    before = _listed(_comp((0, 0), (0, 3), state="pre", clock="0'"))
    assert before.status == "pre_match" and before.knockout_enabled and before.first_leg == (0, 3)
    after = _listed(_comp((1, 1), (1, 4), state="post", clock="90'+4'"))  # full time: both legs
    assert after.status == "ft" and after.knockout_enabled and after.first_leg == (0, 3)


@pytest.mark.parametrize("round_name", ["Round of 16", "Knockout Round Playoffs", "Quarterfinals", "Semifinals"])
@pytest.mark.parametrize("slug", ["uefa.champions", "uefa.europa", "uefa.europa.conf", "afc.champions"])
def test_a_second_leg_has_qualification_odds_in_every_round(slug: str, round_name: str) -> None:
    before = _listed(_comp((0, 0), (0, 3), state="pre", clock="0'", round_name=round_name), slug)
    in_play = _summary(_comp((2, 1), (2, 4), round_name=round_name), slug)
    for fx in (before, in_play):
        assert fx.total_minutes == 90 and fx.knockout_enabled and fx.first_leg == (0, 3)
    # the first leg still has none, nor a tie away goals decide, nor a match that is no knockout
    assert not _summary(_comp((0, 0), (0, 0), leg=1, round_name=round_name), slug, meetings=[]).knockout_enabled
    assert not _summary(_comp((0, 0), (0, 3), round_name=round_name), "concacaf.champions").knockout_enabled
    assert not _summary(_comp((0, 0), None, leg=None, round_name="League Phase"), slug).knockout_enabled


def test_a_round_of_16_second_leg_shows_the_ties_odds_in_the_first_half() -> None:
    matches = _espn_list()
    matches.found(_listed(_comp((0, 0), (1, 1), state="pre", clock="0'", round_name="Round of 16")), shared=True)
    live = matches.polled(_summary(_comp((0, 0), (1, 1), clock="5'", round_name="Round of 16"), meetings=[]))
    assert live is not None and live.current_minute == 5.0
    odds = live.snapshot().analytics.knockout
    assert odds.enabled and odds.is_two_leg and (odds.aggregate_home, odds.aggregate_away) == (1, 1)
    assert odds.home_qualify_prob + odds.away_qualify_prob == pytest.approx(1.0, abs=1e-4)
    assert 0 < odds.penalties_prob < odds.extra_time_prob < 1  # level after 90 minutes: extra time, then penalties


def test_no_qualification_odds_when_they_would_be_wrong() -> None:
    first_leg = _summary(_comp((0, 0), (0, 0), leg=1), meetings=[])
    assert not first_leg.knockout_enabled and first_leg.first_leg is None  # another match is still to come
    unknown = _summary(_comp((2, 1), (2, 4)), meetings=[])  # is 2-4 with or without this leg's goals?
    assert not unknown.knockout_enabled and unknown.first_leg is None
    assert not _summary(_comp((2, 1), None)).knockout_enabled
    # away goals decide a level tie there, which the engine does not know
    for slug in ("concacaf.champions", "concacaf.central.american.cup", "caf.champions"):
        assert not _summary(_comp((0, 0), (0, 3)), slug=slug).knockout_enabled
    final = _summary(_comp((0, 0), None, leg=None, round_name="Final"))
    assert final.knockout_enabled and final.first_leg is None


def _espn_list() -> MatchList:
    return MatchList(lambda provider: ProviderCapabilities(provider, provider == "espn"))


def test_the_qualification_odds_count_the_first_leg() -> None:
    matches = _espn_list()
    matches.found(_listed(_comp((0, 0), (0, 3), state="pre", clock="0'")), shared=True)
    live = matches.polled(_summary(_comp((0, 0), (0, 3), clock="5'")))
    assert live is not None
    ko = live.to_summary().knockout
    assert ko.enabled and ko.is_two_leg and (ko.first_leg_home_goals, ko.first_leg_away_goals) == (0, 3)
    odds = live.snapshot().analytics.knockout
    assert (odds.aggregate_home, odds.aggregate_away) == (0, 3) and odds.home_qualify_prob < 0.1
    # a later answer that cannot tell does not take it back
    later = matches.polled(_summary(_comp((2, 1), (2, 4), clock="70'"), meetings=[]))
    assert later is not None and later.current_minute == 70.0
    odds = later.snapshot().analytics.knockout
    assert odds.enabled and (odds.aggregate_home, odds.aggregate_away) == (2, 4)


@pytest.mark.parametrize(
    ("read", "slug"),
    [(_summary, slug) for slug in ("fifa.world", "fifa.cwc", "uefa.euro", "caf.nations", "afc.asian.cup", "afc.champions")]
    + [(_listed, slug) for slug in ("fifa.cwc", "uefa.euro", "afc.champions")],  # the others are only imported, one by one
)
def test_a_single_match_has_qualification_odds_from_the_first_knockout_round(read: Any, slug: str) -> None:
    def knockout(round_name: str) -> bool:
        fx = read(_comp((0, 0), None, leg=None, clock="5'", round_name=round_name), slug)
        assert fx.total_minutes == 90 and fx.first_leg is None
        return bool(fx.knockout_enabled)

    assert all(knockout(r) for r in ("Round of 32", "Round of 16", "Quarterfinals", "Semifinals", "Final"))
    # nobody goes through from these, and the third place of the Africa Cup is played without extra time
    assert not any(knockout(r) for r in ("Group C", "Group Stage", "League Stage", "3rd-Place Match", "3rd-Place"))


@pytest.mark.parametrize("slug", ["fifa.world.u17", "concacaf.leagues.cup", "eng.league_cup"])
def test_no_odds_for_a_round_of_16_that_goes_straight_to_penalties(slug: str) -> None:
    assert not _summary(_comp((0, 0), None, leg=None, clock="5'", round_name="Round of 16"), slug).knockout_enabled


def test_a_round_of_16_match_shows_who_goes_through_in_the_first_half() -> None:
    matches = _espn_list()
    listed = matches.found(_listed(_comp((0, 0), None, state="pre", leg=None, clock="0'", round_name="Round of 16"), "uefa.euro"),
                           shared=True)
    assert listed.to_summary().knockout.enabled  # before kick-off already
    live = matches.polled(_summary(_comp((1, 0), None, leg=None, clock="20'", round_name="Round of 16"), "uefa.euro"))
    assert live is not None and live.current_minute == 20.0
    snapshot = live.snapshot()
    odds, result = snapshot.analytics.knockout, snapshot.query.probabilities
    assert odds.enabled and not odds.is_two_leg and (odds.aggregate_home, odds.aggregate_away) == (1, 0)
    assert odds.home_qualify_prob + odds.away_qualify_prob == pytest.approx(1.0, abs=1e-4)
    assert odds.extra_time_prob == pytest.approx(result.draw, abs=1e-3)  # a draw after 90 minutes is not the end
    assert result.home_win < odds.home_qualify_prob < result.home_win + result.draw


def test_football_data_says_knockout_only_where_one_match_decides() -> None:
    def knockout(code: str, stage: str) -> bool:
        parsed = fdp.parse_football_data_match({
            "id": 5, "status": "IN_PLAY", "utcDate": "2026-12-12T20:00:00Z", "stage": stage, "minute": 10,
            "competition": {"code": code, "name": code}, "homeTeam": {"name": "A"}, "awayTeam": {"name": "B"}, "score": {}})
        assert parsed is not None
        return bool(parsed["knockout"])

    assert knockout("CL", "FINAL") and knockout("WC", "LAST_16") and knockout("EC", "SEMI_FINALS")
    assert not knockout("CL", "QUARTER_FINALS") and not knockout("CLI", "LAST_16")  # it does not send the first leg
    assert not knockout("CL", "LEAGUE_STAGE") and not knockout("WC", "GROUP_STAGE") and not knockout("PL", "REGULAR_SEASON")


# --- matches called off ---------------------------------------------------------------------------------------------


def _live(minute: float, home: int = 1, **more: Any) -> ExternalFixtureData:
    fx = ExternalFixtureData(
        match_id="espn-7", league_vi="L", league_en="L", home_team="A", away_team="B", home_short="A", away_short="B",
        current_minute=minute, added_time=4, status="live", state=MatchStateSnapshot(home_goals=home), league_slug="eng.1",
        provider="espn", provider_match_id="7", espn_event_id="7", kickoff=KICKOFF, lambda_home_pre=1.9, lambda_away_pre=0.8,
        events=[MatchEvent(id="g", minute=20.0, type="goal", team="home", player="X")][:home],
        live_stats=LiveTacticalStats(home_shots=int(minute / 10), away_shots=2),
    )
    return replace(fx, **more)


def _off(name: str = "STATUS_ABANDONED", clock: str = "50'", score: tuple[int, int] = (1, 0)) -> dict[str, Any]:
    return _comp(score, None, state="post", leg=None, clock=clock, name=name, completed=False)


@pytest.mark.parametrize("read", [_listed, _summary])
@pytest.mark.parametrize(
    ("name", "why"), [("STATUS_ABANDONED", "abandoned"), ("STATUS_POSTPONED", "postponed"), ("STATUS_CANCELED", "cancelled")]
)
def test_a_match_espn_called_off_reads_as_not_played(read: Any, name: str, why: str) -> None:
    fx = read(_off(name))
    assert (fx.status, fx.called_off, fx.current_minute) == ("pre_match", why, 0.0)
    assert fx.state == MatchStateSnapshot() and fx.events == [] and fx.live_stats == LiveTacticalStats()
    shown = _espn_list().imported(fx).to_summary()
    assert shown.called_off == why and why in shown.feed_note_en and shown.feed_note_vi


@pytest.mark.parametrize("answer", [_listed, _summary])
def test_a_match_abandoned_in_play_stops_being_live(answer: Any) -> None:
    matches = _espn_list()
    for minute in (10.0, 30.0, 50.0):
        matches.found(_live(minute), shared=True)
        matches.polled(_live(minute))
    stopped = matches.polled(answer(_off()))
    assert stopped is not None and stopped.status == "paused"
    shown = stopped.to_summary()
    assert (shown.current_minute, shown.state.home_goals, shown.var_rollback_count) == (50.0, 1, 0)
    assert shown.called_off == "abandoned" and "abandoned" in shown.feed_note_en and shown.auto_polling_seconds is None
    assert not matches.shown(since=KICKOFF + timedelta(days=1)) and matches.shown(since=KICKOFF)
    version = stopped.version
    assert matches.found(answer(_off()), shared=True) is stopped and stopped.version == version  # nothing new

    # it goes on after all
    again = matches.found(_live(51.0), shared=True)
    assert again.status == "live" and [t for t, _ in again.stats_history][:3] == [10.0, 30.0, 50.0]
    assert not again.feed_note_en and again.to_summary().called_off is None


@pytest.mark.parametrize(
    "restart",
    [
        pytest.param(_live(0.0, 0, status="pre_match", kickoff=KICKOFF + timedelta(days=5)), id="another day"),
        pytest.param(_live(3.0, 0), id="already playing"),
    ],
)
def test_an_abandoned_match_played_again_starts_over(restart: ExternalFixtureData) -> None:
    matches = _espn_list()
    matches.found(_live(50.0), shared=True)
    matches.polled(_listed(_off()))
    now = matches.found(restart, shared=True)
    assert (now.status, now.current_minute) == (restart.status, restart.current_minute) and now.kickoff == restart.kickoff
    assert now.to_summary().state == MatchStateSnapshot() and now.all_scripted_events == [] and now.var_rollback_count == 0
    assert matches.is_shared("espn-7")


def test_an_older_answer_still_does_not_stop_a_live_match() -> None:
    matches = _espn_list()
    matches.polled(_live(50.0))
    matches.imported(_live(50.0))
    late = matches.found(_live(0.0, 0, status="pre_match"), shared=True)  # fetched before kick-off
    assert late.status == "live" and late.current_minute == 50.0


# --- the poller and the sync ----------------------------------------------------------------------------------------


class _Espn:
    name = "espn"
    capabilities = ProviderCapabilities("ESPN", True, frozenset({"eng.1"}), ("eng.1",))

    def __init__(self) -> None:
        self.fixtures: list[ExternalFixtureData] = []
        self.refused = False

    def configured(self) -> bool:
        return True

    async def list_fixtures(self, competitions: Any, on: Any) -> FixtureListing:
        if self.refused:
            raise FeedUnavailableError("HTTP 403")
        return FixtureListing(list(self.fixtures))


def _manager() -> tuple[LiveMatchManager, _Espn]:
    mgr, es = LiveMatchManager(), _Espn()
    mgr.feed = LiveFeed([es], prior=OFFLINE)  # type: ignore[list-item]
    return mgr, es


def test_a_match_called_off_is_asked_for_only_around_its_kick_off() -> None:
    mgr, _es = _manager()
    mgr.matches.found(_live(50.0), shared=True)
    mgr.matches.polled(_listed(_off()))
    assert [m.match_id for m in mgr._due_for_poll(KICKOFF + timedelta(hours=1))] == ["espn-7"]  # it may go on
    assert mgr._due_for_poll(KICKOFF + timedelta(hours=4)) == []


def test_the_shared_sync_answers_with_what_it_found() -> None:
    mgr, es = _manager()
    es.fixtures = [_live(94.0, status="ft")]
    assert [m.match_id for m in asyncio.run(mgr.sync_external_matches())] == ["espn-7"]
    es.refused = True  # the match is still on the list, but this sync got nothing: the app says why
    assert asyncio.run(mgr.sync_external_matches()) == [] and mgr.matches.is_shared("espn-7")
