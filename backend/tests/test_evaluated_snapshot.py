"""`ManagedMatch.snapshot()`: one evaluation per (minute, version) that every response at that minute reads, and the
one place that decides between logged events and a manual / feed state (`ManagedMatch.state_at`)."""

from __future__ import annotations

import asyncio

import pytest

from app.schemas.match_schema import MatchEvent, MatchEventCreateRequest, MatchStateSnapshot
from app.services.live_feed_ingestor import LiveMatchManager, ManagedMatch


def _custom(events: list[MatchEvent], override: MatchStateSnapshot | None, minute: float = 60.0) -> ManagedMatch:
    return ManagedMatch(
        match_id="snap-test",
        mode="custom",
        league_vi="",
        league_en="",
        home_team="Rivertown",
        away_team="Hillford",
        home_short="RIV",
        away_short="HIL",
        lambda_home_pre=1.5,
        lambda_away_pre=1.1,
        current_minute=minute,
        initial_minute=minute,
        status="paused",
        all_scripted_events=events,
        manual_state_override=override,
    )


@pytest.fixture()
def manager() -> LiveMatchManager:
    return LiveMatchManager()


@pytest.fixture()
def replay(manager: LiveMatchManager) -> ManagedMatch:
    match = next(m for m in manager._matches.values() if m.all_scripted_events)
    match.current_minute = 70.0
    return match


def test_every_response_reads_the_same_evaluation(replay: ManagedMatch) -> None:
    full = replay.to_full_state()
    summary = replay.to_summary()
    analytics = replay.to_analytics()
    snap = replay.snapshot()

    assert summary.probabilities == full.current_query.probabilities == snap.query.probabilities
    assert full.match.probabilities == snap.query.probabilities
    assert summary.state == full.match.state == snap.state
    assert analytics.live_stats == summary.live_stats == snap.live_stats
    assert analytics.minute == summary.current_minute


def test_one_engine_build_per_minute_and_version(replay: ManagedMatch, monkeypatch: pytest.MonkeyPatch) -> None:
    builds: list[int] = []
    real = ManagedMatch.build_engine

    def counting(self: ManagedMatch, *args: object, **kwargs: object):  # type: ignore[no-untyped-def]
        builds.append(1)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(ManagedMatch, "build_engine", counting)

    replay.to_broadcast_desk()
    assert len(builds) == 1  # desk = analytics + coach lab + markers, all from one engine
    replay.to_full_state()
    replay.to_summary()
    replay.to_analytics()
    replay.to_coach_lab("away")
    assert len(builds) == 1

    replay.current_minute = 71.0
    replay.to_summary()
    assert len(builds) == 2


def test_every_change_to_the_match_invalidates_the_snapshot(replay: ManagedMatch) -> None:
    first = replay.snapshot()
    assert replay.snapshot() is first

    replay.manual_rate_mult_home = 1.2  # attribute assignment
    second = replay.snapshot()
    assert second is not first
    assert second.query.probabilities != first.query.probabilities

    replay.substitutions.append({"minute": 70.0, "team": "home", "player_out": "a", "player_in": "b"})
    replay.touch()  # in-place change
    assert replay.snapshot() is not second


def test_a_logged_event_reaches_every_response(manager: LiveMatchManager) -> None:
    match = _custom([], None)
    manager._matches[match.match_id] = match
    before = match.to_summary()
    full = asyncio.run(
        manager.add_live_event(match.match_id, MatchEventCreateRequest(minute=60.0, type="goal", team="home"))
    )
    assert full is not None
    assert full.match.state.home_goals == 1
    assert match.to_summary().probabilities == full.current_query.probabilities != before.probabilities


def test_cached_full_state_follows_the_match_version(manager: LiveMatchManager) -> None:
    match = _custom([], None)
    manager._matches[match.match_id] = match
    first = asyncio.run(manager.get_full_state_cached(match.match_id))
    match.manual_rate_mult_away = 1.4
    second = asyncio.run(manager.get_full_state_cached(match.match_id))
    assert first is not None and second is not None
    assert second.current_query.probabilities == match.snapshot().query.probabilities
    assert second.current_query.probabilities != first.current_query.probabilities


def _goal(minute: float, team: str = "home") -> MatchEvent:
    return MatchEvent(id=f"g{minute}", minute=minute, type="goal", team=team)  # type: ignore[arg-type]


def test_state_precedence_is_decided_in_one_place(manager: LiveMatchManager) -> None:
    override = MatchStateSnapshot(home_goals=2, away_goals=1, home_reds=0, away_reds=1)

    # no logged events: the manual state is the state, at every minute
    bare = _custom([], override)
    assert bare.state_at(10.0) == override
    assert bare.snapshot().state == override

    # logged events + a manual state: before now only the events count; from now on the manual state wins where it
    # is ahead of the events
    logged = _custom([_goal(20.0), _goal(30.0, "away"), _goal(50.0)], override)
    assert logged.state_at(40.0) == MatchStateSnapshot(home_goals=1, away_goals=1, home_reds=0, away_reds=0)
    assert logged.state_at(60.0) == MatchStateSnapshot(home_goals=2, away_goals=1, home_reds=0, away_reds=1)
    assert logged.snapshot().state == logged.state_at(60.0)

    # the scrubber query uses the same rule; a given field replaces only itself
    manager._matches[bare.match_id] = bare
    q = asyncio.run(manager.query_match_minute(bare.match_id, 30.0, home_goals=4))
    assert q is not None
    assert q.state == MatchStateSnapshot(home_goals=4, away_goals=1, home_reds=0, away_reds=1)
    manager._matches[logged.match_id] = logged
    now = asyncio.run(manager.query_match_minute(logged.match_id, 60.0))
    assert now is not None and now.probabilities == logged.snapshot().query.probabilities


def test_coach_lab_baseline_is_the_headline_win_probability(manager: LiveMatchManager) -> None:
    for match in manager._matches.values():
        for minute in (0.0, 30.0, 45.0, 60.0, 75.0, 85.0, 89.0, 92.0):
            match.current_minute = minute
            snap = match.snapshot()
            p = snap.query.probabilities
            for side, headline in (("home", p.home_win), ("away", p.away_win)):
                lab = snap.coach_lab(side)  # type: ignore[arg-type]
                assert lab.baseline_win_prob == round(headline, 4), (match.match_id, minute, side)
