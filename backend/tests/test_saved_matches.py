"""Finished matches of the shared list outlive a restart (`saved_matches`): written once finished, put back as they
were, small in memory until opened, and never in the way of what the feeds say now."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.schemas.match_schema import LiveTacticalStats, MatchEvent, MatchStateSnapshot
from app.services.db_service import DatabaseService
from app.services.live_feed import ExternalFixtureData, ProviderCapabilities
from app.services.match_list import MatchList
from app.services.packed_match import PackedMatch
from app.services.saved_matches import SavedMatches

KICKOFF = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)
TEAMS = frozenset({("E0:arsenal", "E0:spurs")})


def _fx(mid: str = "1", *, minute: float = 94.0, status: str = "ft", home: int = 1, **more: Any) -> ExternalFixtureData:
    fx = ExternalFixtureData(
        match_id=f"espn-{mid}", league_vi="L", league_en="L", home_team=f"Home {mid}", away_team=f"Away {mid}",
        home_short="HOM", away_short="AWA", current_minute=minute, added_time=4, status=status,  # type: ignore[arg-type]
        state=MatchStateSnapshot(home_goals=home), league_slug="eng.1", provider="espn", provider_match_id=mid,
        espn_event_id=mid, kickoff=KICKOFF, lambda_home_pre=1.9, lambda_away_pre=0.8,
        events=[MatchEvent(id=f"g{i}", minute=20.0 + i, type="goal", team="home", player="X") for i in range(home)],
        live_stats=LiveTacticalStats(home_shots=int(minute / 10), away_shots=2, home_possession=55.5, away_possession=44.5),
    )
    return replace(fx, **more)


def _list() -> MatchList:
    return MatchList(lambda provider: ProviderCapabilities(provider, provider == "espn"))


def _ids(matches: MatchList) -> set[str]:
    return {m.match_id for m in matches.shown()}


@pytest.fixture
async def db(empty_db_url: str) -> AsyncIterator[DatabaseService]:
    service = DatabaseService()
    await service.init(empty_db_url)
    yield service
    await service.close()


async def _restarted(db: DatabaseService) -> MatchList:
    """The match list of a server just started on this database."""
    matches = _list()
    assert await SavedMatches(matches, db).restore()
    return matches


async def test_a_finished_match_is_back_after_a_restart_as_it_was(db: DatabaseService) -> None:
    matches = _list()
    for minute in (10.0, 30.0, 60.0):
        matches.found(_fx(minute=minute, status="live"), shared=True)
        matches.polled(_fx(minute=minute, status="live"))
    before = matches.found(_fx(), shared=True)
    assert await SavedMatches(matches, db).save() == 1

    after = await _restarted(db)
    assert [m.to_summary() for m in after.shown()] == [before.to_summary()]
    assert after.is_shared("espn-1") and list(after) == []  # still packed: nobody has opened it
    page = after.get("espn-1")
    assert page == before and page.to_full_state() == before.to_full_state()
    assert [t for t, _ in page.stats_history] == [10.0, 30.0, 60.0, 94.0]
    assert _ids(after) == {"espn-1"} and [m.match_id for m in after] == ["espn-1"]  # opened, listed once
    assert not after.shown(since=KICKOFF + timedelta(days=1)) and after.shown(since=KICKOFF)


async def test_only_finished_matches_of_the_shared_list_are_saved_and_only_when_they_change(db: DatabaseService) -> None:
    matches = _list()
    matches.found(_fx("done"), shared=True)
    matches.found(_fx("playing", minute=50.0, status="live"), shared=True)
    matches.found(_fx("next", minute=0.0, status="pre_match", home=0), shared=True)
    matches.imported(_fx("follow"))  # one device's: nobody else sees it, and the database does not learn of it
    saved = SavedMatches(matches, db)
    assert await saved.save() == 1 and await db.saved_match_ids() == ["espn-done"]
    matches.found(_fx("done"), shared=True)  # the same answer again
    assert await saved.save() == 0
    matches.found(_fx("done", home=2), shared=True)  # a goal added after the whistle
    assert await saved.save() == 1
    assert [m.to_summary().state.home_goals for m in (await _restarted(db)).shown()] == [2]


async def test_what_the_feed_says_now_goes_before_a_saved_match(db: DatabaseService) -> None:
    old = _list()
    for mid in ("replayed", "finished", "followed"):
        old.found(_fx(mid), shared=True)
    old.found(_fx("twin", identity=TEAMS), shared=True)
    await SavedMatches(old, db).save()

    # the database answered late: the feeds came first
    matches = _list()
    matches.found(_fx("replayed", minute=5.0, status="live", home=0), shared=True)
    matches.found(_fx("finished", home=3, lambda_home_pre=1.0), shared=True)
    matches.imported(_fx("followed"))
    matches.found(_fx("other", identity=TEAMS), shared=True)
    assert await SavedMatches(matches, db).restore()

    assert _ids(matches) == {"espn-replayed", "espn-finished", "espn-followed", "espn-other"}
    playing = matches.get("espn-replayed")
    assert playing is not None and playing.status == "live"
    # a finished one: the saved match knows the rates from before kick-off, the next sync brings the score
    now = matches.found(_fx("finished", home=3, lambda_home_pre=1.0), shared=True)
    assert now.lambda_home_pre == 1.9 and now.to_summary().state.home_goals == 3


def _board(home: int, minute: float = 90.0, **more: Any) -> ExternalFixtureData:
    """The finished match as ESPN's scoreboard lists it: the score, a clock without stoppage, no events."""
    return _fx(minute=minute, home=home, added_time=0, events=[], events_known=False, **more)


def _score(matches: MatchList) -> list[int]:
    return [m.to_summary().state.home_goals for m in matches.shown()]


@pytest.mark.parametrize("listed_first", [True, False])
@pytest.mark.parametrize("corrected", [2, 0])
async def test_a_final_score_corrected_after_the_match_was_saved_is_shown(
    db: DatabaseService, corrected: int, listed_first: bool
) -> None:
    old = _list()
    old.found(_fx(minute=97.0), shared=True)  # 1-0, its last event in the 97th minute
    await SavedMatches(old, db).save()

    matches = _list()
    if listed_first:
        matches.found(_board(corrected), shared=True)
    saved = SavedMatches(matches, db)
    assert await saved.restore()
    if listed_first:
        assert _score(matches) == [corrected]  # at once, not at the next sync
    for _ in range(3):
        now = matches.found(_board(corrected), shared=True)
    assert _score(matches) == [corrected] and now.current_minute == 97.0 and now.var_rollback_count == 0
    assert len(now.all_scripted_events) == corrected and now.lambda_home_pre == 1.9
    assert await saved.save() == 1 and await saved.save() == 0  # settled: not a new version at every sync
    assert _score(await _restarted(db)) == [corrected]


def test_a_summary_that_takes_a_late_goal_back_ends_earlier_and_is_taken() -> None:
    matches = _list()
    matches.found(_fx(minute=97.0, home=2), shared=True)
    now = matches.found(_fx(minute=94.0, home=1), shared=True)
    assert now.to_summary().state.home_goals == 1 and now.current_minute == 94.0
    assert matches.found(_board(1), shared=True) is now  # the same score, an earlier clock: nothing new


def _followed_live(matches: MatchList, minutes: tuple[float, ...]) -> None:
    for minute in minutes:
        matches.found(_fx(minute=minute, status="live"), shared=True)
        matches.polled(_fx(minute=minute, status="live"))
    matches.found(_fx(), shared=True)


@pytest.mark.parametrize("old_saves_first", [True, False])
async def test_two_servers_at_a_deploy_keep_the_fuller_version(db: DatabaseService, old_saves_first: bool) -> None:
    # the host keeps the old server running for a while after the new one has started, and restored
    old, new = _list(), _list()
    old_saved, new_saved = SavedMatches(old, db), SavedMatches(new, db)
    assert await old_saved.restore() and await new_saved.restore()
    _followed_live(old, (10.0, 30.0, 60.0))
    new.found(_board(1, lambda_home_pre=1.5), shared=True)
    for saved in (old_saved, new_saved) if old_saves_first else (new_saved, old_saved):
        await saved.save()
    # the new server goes on alone, and has something new to write
    new.found(_board(2, lambda_home_pre=1.5), shared=True)
    await new_saved.save()

    for matches in (new, await _restarted(db)):
        page = matches.get("espn-1")
        assert page is not None and page.lambda_home_pre == 1.9
        assert [t for t, _ in page.stats_history][:3] == [10.0, 30.0, 60.0]
        assert [e.minute for e in page.all_scripted_events] == [20.0, 94.0]  # the goal seen live, and the late one
        assert page.to_summary().state.home_goals == 2


async def test_a_poorer_version_from_the_other_server_does_not_replace_a_fuller_one(db: DatabaseService) -> None:
    full, poor = _list(), _list()
    full_saved, poor_saved = SavedMatches(full, db), SavedMatches(poor, db)
    assert await full_saved.restore() and await poor_saved.restore()
    poor.found(_board(1, lambda_home_pre=1.5), shared=True)
    await poor_saved.save()
    _followed_live(full, (10.0, 30.0, 60.0))
    assert await full_saved.save() == 1
    page = (await _restarted(db)).get("espn-1")
    assert page is not None and page == full.get("espn-1") and len(page.stats_history) == 4


async def test_a_sync_finds_a_restored_match_and_does_not_list_it_twice(db: DatabaseService) -> None:
    old = _list()
    # known from a score-only feed first: ESPN took it over, and it kept its id
    old.found(_fx("7", minute=50.0, status="live", match_id="fd-7", provider="fd", identity=TEAMS), shared=True)
    assert old.found(_fx("1", identity=TEAMS), shared=True).match_id == "fd-7"
    await SavedMatches(old, db).save()

    matches = await _restarted(db)
    assert matches.found(_fx("1", home=2, identity=TEAMS), shared=True).to_summary().state.home_goals == 2
    assert _ids(matches) == {"fd-7"}
    # and from a feed the saved match says nothing about: recognised by its teams
    again = await _restarted(db)
    assert again.found(_fx("9", match_id="af-9", provider="af", identity=TEAMS), shared=False).match_id == "fd-7"
    assert _ids(again) == {"fd-7"}


async def test_nothing_is_saved_before_the_saved_matches_are_back(
    empty_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    down = DatabaseService()  # not reached yet
    matches = _list()
    matches.found(_fx(), shared=True)
    saved = SavedMatches(matches, down)
    assert await saved.restore() is False
    with pytest.raises(RuntimeError):
        await saved.save()
    await down.init(empty_db_url)  # it answers
    assert await saved.restore() is True and await saved.save() == 1
    await down.close()


async def test_a_saved_match_that_cannot_be_read_does_not_keep_the_others_out(
    db: DatabaseService, caplog: pytest.LogCaptureFixture
) -> None:
    matches = _list()
    matches.found(_fx("good"), shared=True)
    await SavedMatches(matches, db).save()
    await db.save_matches([("espn-bad", KICKOFF, '{"match_id": 5}')])
    with caplog.at_level(logging.ERROR):
        assert _ids(await _restarted(db)) == {"espn-good"}
    assert "espn-bad" in caplog.text and set(await db.saved_match_ids()) == {"espn-bad", "espn-good"}


async def test_a_match_saved_by_an_older_version_gets_the_defaults_of_newer_fields(db: DatabaseService) -> None:
    body = (
        '{"match_id": "espn-1", "mode": "external", "league_vi": "L", "league_en": "L", "home_team": "H", "away_team": "A", '
        '"home_short": "H", "away_short": "A", "lambda_home_pre": 1.5, "lambda_away_pre": 1.0, "current_minute": 90, '
        '"initial_minute": 90, "status": "ft", "a_field_since_removed": 1}'
    )
    match = PackedMatch.of(body).open()
    assert match.status == "ft" and match.stats_history == [] and match.kickoff is None
