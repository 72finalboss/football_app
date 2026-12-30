"""A finished match shows its goals at their real minutes, and the winner of its penalty shoot-out."""

from __future__ import annotations

import asyncio
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from app.engine.match_timeline import effective_minute, parse_statsbomb_events
from app.schemas.match_schema import KnockoutConfig, MatchEvent
from app.services.live_feed import ExternalFixtureData, ProviderCapabilities, espn
from app.services.managed_match import ManagedMatch, managed_from_statsbomb_bundle
from app.services.match_list import POLL_EVENT_PREFIX, MatchList
from app.services.prematch_prior import PreMatchPrior
from app.services.statsbomb_ingestor import load_bundled_statsbomb_dicts

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import espn_scoreboards as es  # noqa: E402

OFFLINE = PreMatchPrior.offline()
BOSNIA, ITALY = "452", "162"
SLUG = "fifa.worldq.uefa"


def _detail(clock: str, team: str, text: str = "Goal", player: str = "", **flags: Any) -> dict[str, Any]:
    return {
        "type": {"text": text}, "clock": {"displayValue": clock}, "team": {"id": team}, "scoringPlay": "Goal" in text,
        "redCard": text == "Red Card", "athletesInvolved": [{"displayName": player}] if player else [], **flags,
    }


# Bosnia-Herzegovina 1-1 Italy, 4-1 on penalties, as ESPN lists it
DETAILS = [
    _detail("15'", ITALY, player="Kean"),
    _detail("30'", ITALY, "Yellow Card"),
    _detail("41'", ITALY, "Red Card", "Bastoni"),
    _detail("79'", BOSNIA, player="Tabakovic"),
    _detail("120'", BOSNIA, "Penalty - Scored", "Dzeko", shootout=True, scoringPlay=True),
]


def _entry(
    details: list[dict[str, Any]] | None = None, score: tuple[int, int] = (1, 1), pens: tuple[Any, Any] | None = (4, 1),
    state: str = "post", clock: str = "120'", period: int = 5,
) -> dict[str, Any]:
    sides = [
        {"homeAway": where, "score": str(score[i]), "team": {"id": tid, "displayName": name}}
        | ({"shootoutScore": pens[i]} if pens else {})
        for i, (where, tid, name) in enumerate((("home", BOSNIA, "Bosnia"), ("away", ITALY, "Italy")))
    ]
    status = {"displayClock": clock, "period": period, "type": {"state": state, "completed": state == "post", "name": ""}}
    return {"id": "7", "competitions": [{
        "date": "2026-03-31T18:45Z", "status": status, "competitors": sides, "altGameNote": "World Cup Qualifying, Final",
        "details": DETAILS if details is None else details}]}


def _listed(**entry: Any) -> ExternalFixtureData:
    fx = asyncio.run(espn._espn_scoreboard_event(_entry(**entry), SLUG, {}, OFFLINE))
    assert fx is not None
    return fx


def _summary() -> ExternalFixtureData:
    comp = _entry()["competitions"][0]
    comp["status"] = {"type": {"name": "STATUS_FINAL_PEN", "state": "post", "completed": True}}  # it shows no clock
    key_events = [{**d, "period": {"number": 1}} for d in DETAILS[:4]]
    key_events.append({"type": {"text": "End Match"}, "clock": {"displayValue": "120'+2'"}, "period": {"number": 5}})
    payload = {"header": {"league": {"slug": SLUG, "name": "L"}, "competitions": [comp]}, "keyEvents": key_events}
    fx = asyncio.run(espn.parse_espn_summary_payload("7", payload, {}, OFFLINE))
    assert fx is not None
    return fx


def _list() -> MatchList:
    return MatchList(lambda provider: ProviderCapabilities(provider, provider == "espn"))


def _shown(match: ManagedMatch) -> list[tuple[str, str, float]]:
    return [(e.type, e.team, e.minute) for e in match.all_scripted_events]


REAL = [("goal", "away", 15.0), ("red_card", "away", 41.0), ("goal", "home", 79.0)]


def _made_from_the_score(**changes: Any) -> tuple[MatchList, ManagedMatch]:
    """A match list from before: Bosnia - Italy first seen after full time, its goals at the final minute."""
    matches = _list()
    before = replace(_listed(details=[]), shootout_winner=None, knockout_enabled=True)
    match = matches.found(replace(before, **changes), shared=True)
    assert {(e.id.startswith(POLL_EVENT_PREFIX), e.minute) for e in match.all_scripted_events} == {(True, match.current_minute)}
    return matches, match


# --- goals at their minutes -----------------------------------------------------------------------------------------


def test_a_match_first_seen_after_full_time_has_its_goals_at_their_minutes() -> None:
    matches = _list()
    match = matches.found(_listed(), shared=True)
    assert _shown(match) == REAL and match.all_scripted_events[0].player == "Kean"
    now = match.state_at(match.current_minute)
    assert (now.home_goals, now.away_goals, now.home_reds, now.away_reds) == (1, 1, 0, 1)
    assert match.state_at(50.0).away_goals == 1 and match.state_at(50.0).home_goals == 0
    assert matches.found(_listed(), shared=True) is match  # the next sync brings nothing new to save


@pytest.mark.parametrize("last_minute", [120.0, 122.0])
def test_a_match_known_with_its_goals_at_the_final_minute_is_repaired_by_the_next_sync(last_minute: float) -> None:
    matches, _ = _made_from_the_score(current_minute=last_minute)
    match = matches.found(_listed(), shared=True)
    assert _shown(match) == REAL and match.shootout_winner == "home" and match.current_minute == last_minute
    assert match.state_at(last_minute).away_reds == 1 and match.var_rollback_count == 0
    assert matches.found(_listed(), shared=True) is match


@pytest.mark.parametrize("details", [[], DETAILS[:3], [*DETAILS, _detail("88'", ITALY)]], ids=["none", "too few", "too many"])
def test_a_list_that_does_not_give_the_score_is_not_used(details: list[dict[str, Any]]) -> None:
    fx = _listed(details=details)
    assert fx.events == [] and fx.state.away_reds == 0
    match = _list().found(fx, shared=True)
    assert _shown(match) == [("goal", "home", 120.0), ("goal", "away", 120.0)]


def test_the_events_of_a_summary_stay_at_the_next_sync() -> None:
    matches = _list()
    known = matches.found(_summary(), shared=True)
    assert _shown(known) == REAL and known.shootout_winner == "home" and known.current_minute == 122.0
    match = matches.found(_listed(), shared=True)
    assert match is known and [e.id for e in match.all_scripted_events] == ["espn-7-g-0", "espn-7-rc-2", "espn-7-g-3"]


def test_a_red_card_the_list_lacks_is_kept() -> None:
    matches, before = _made_from_the_score()
    red = MatchEvent(id="espn-7-rc-9", minute=60.0, type="red_card", team="home")
    before.all_scripted_events = [*before.all_scripted_events, red]
    match = matches.found(_listed(), shared=True)
    assert ("red_card", "home", 60.0) in _shown(match) and match.state_at(120.0).home_reds == 1


def test_a_goal_in_the_last_stoppage_comes_before_the_final_whistle() -> None:
    details = [_detail("90'+3'", ITALY), _detail("120'+2'", BOSNIA, "Own Goal", "Barella", ownGoal=True)]
    fx = _listed(details=details, pens=None)
    assert fx.events[1].team == "home" and fx.events[1].player == "Barella (OG)"
    assert fx.current_minute == 122.0 and fx.added_time == 2
    match = _list().found(fx, shared=True)
    assert [effective_minute(e.minute, e.added_minute, 120) for e in match.all_scripted_events] == [90.0, 122.0]
    assert match.snapshot().analytics.knockout.penalties_prob == 1.0  # level, with no winner known


def test_a_match_in_play_is_not_given_the_list() -> None:
    fx = _listed(details=DETAILS[:3], score=(0, 1), state="in", clock="60'", period=2)
    assert fx.status == "live" and fx.events == [] and fx.shootout_winner is None


def test_the_fit_reads_the_same_list_up_to_the_90th_minute() -> None:
    details = [_detail("45'+30'", ITALY), _detail("90'+4'", BOSNIA), _detail("101'", ITALY), *DETAILS[4:]]
    events = es.regulation_events(_entry(details=details), BOSNIA, ITALY)
    assert events is not None
    assert [(e.id, e.minute, e.added_minute, e.team) for e in events] == [("r0", 45.0, 30, "away"), ("r1", 90.0, 4, "home")]


# --- the winner of a shoot-out --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("pens", "winner"), [((4, 1), "home"), ((4.0, 5.0), "away"), (("3", "4"), "away"), (None, None)])
def test_the_side_that_won_the_shoot_out_goes_through(pens: tuple[Any, Any] | None, winner: str | None) -> None:
    fx = _listed(pens=pens)
    assert fx.shootout_winner == winner
    odds = _list().found(fx, shared=True).snapshot().analytics.knockout
    assert odds.enabled
    if winner is None:
        assert 0.3 < odds.home_qualify_prob < 0.7 and odds.shootout_detail is not None
    else:
        assert (odds.home_qualify_prob, odds.away_qualify_prob) == ((1.0, 0.0) if winner == "home" else (0.0, 1.0))
        assert odds.shootout_detail is None and odds.penalties_prob == 1.0 and odds.extra_time_prob == 0.0


def test_a_cup_that_goes_straight_to_penalties_has_no_extra_time_left_after_them() -> None:
    fx = replace(_listed(details=[DETAILS[0], DETAILS[3]], clock="90'", period=2), knockout_enabled=True)
    assert fx.total_minutes == 90
    odds = _list().found(fx, shared=True).snapshot().analytics.knockout
    assert (odds.home_qualify_prob, odds.extra_time_prob, odds.home_qualify_et) == (1.0, 0.0, 0.0)


def test_the_winner_stays_when_a_later_answer_lacks_it() -> None:
    matches = _list()
    matches.found(_listed(), shared=True)
    assert matches.found(_listed(pens=None), shared=True).shootout_winner == "home"


@pytest.mark.parametrize(("match_id", "winner"), [("sb-3869685", "home"), ("sb-2302764", "away")])
def test_a_replay_tells_who_won_on_penalties_at_the_final_whistle_and_not_before(match_id: str, winner: str) -> None:
    bundle = next(b for b in load_bundled_statsbomb_dicts() if b["match_id"] == match_id)
    assert bundle["shootout_winner"] == winner
    replay, unaware = managed_from_statsbomb_bundle(bundle), managed_from_statsbomb_bundle({**bundle, "shootout_winner": None})
    end = float(replay.total_minutes + replay.added_time)
    for minute in (80.0, 118.0, end - 0.1):
        replay.current_minute = unaware.current_minute = minute
        assert replay.snapshot().analytics.knockout == unaware.snapshot().analytics.knockout
        assert replay.to_coach_lab("home") == unaware.to_coach_lab("home")
    replay.current_minute = end
    odds = replay.snapshot().analytics.knockout
    assert (odds.home_qualify_prob, odds.shootout_detail) == (1.0 if winner == "home" else 0.0, None)
    # the coach panel says the same, and no substitution can change it
    for side in ("home", "away"):
        lab = replay.to_coach_lab(side)
        assert lab.baseline_qualify_prob == (1.0 if winner == side else 0.0)
        # 2022: every substitution used; the 2005 line-ups list only players who took part. Nobody is left who can come on
        assert lab.player_swaps == lab.bench_roster == []
        assert ("have used all 6 substitutions" in lab.headline_call_en) == (match_id == "sb-3869685")
        fresh = managed_from_statsbomb_bundle({**bundle, "substitutions": []})
        fresh.current_minute = end
        assert {s.qualify_delta for s in fresh.to_coach_lab(side).player_swaps} == {0.0}
    assert replay.to_seed().shootout_winner == winner


@pytest.mark.parametrize(("home", "away", "winner"), [("GGXG", "GXXG", "home"), ("XG", "GG", "away"), ("", "", None)])
def test_statsbomb_shoot_out_kicks_give_the_winner(home: str, away: str, winner: str | None) -> None:
    kicks = [
        {"type": {"name": "Shot"}, "period": 5, "minute": 120, "team": {"name": team}, "player": {"name": f"{team} {i}"},
         "shot": {"outcome": {"name": "Goal" if kick == "G" else "Saved"}}}
        for team, taken in (("H", home), ("A", away)) for i, kick in enumerate(taken)
    ]
    feed = parse_statsbomb_events(kicks, "H", "A", "sb-1")
    assert feed.shootout_winner == winner and feed.bundle_fields()["shootout_winner"] == winner and feed.events == []


def test_a_second_leg_level_on_aggregate_goes_to_the_shoot_out_winner() -> None:
    match = _list().found(_listed(details=[], score=(2, 0), pens=(2, 4)), shared=True)
    match.knockout_config = KnockoutConfig(enabled=True, is_two_leg=True, first_leg_home_goals=0, first_leg_away_goals=2)
    odds = match.snapshot().analytics.knockout
    assert (odds.aggregate_home, odds.aggregate_away) == (2, 2) and odds.away_qualify_prob == 1.0
