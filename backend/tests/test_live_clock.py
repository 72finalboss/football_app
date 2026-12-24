"""A match still being played is never settled (plan 07, item 1): the one stoppage rule feed matches and replays share
(`match_timeline.expected_stoppage`), its fitted table, and the path the app serves (`managed_from_external` ->
`EvaluatedSnapshot`) for every feed's clock in stoppage time."""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from app.engine.fitted_params import default_added_time, get_fitted_params
from app.engine.match_timeline import expected_stoppage
from app.schemas.match_schema import MatchStateSnapshot, MatchStatus
from app.services.live_feed.api_football import ApiFootballProvider, api_football_fixture
from app.services.live_feed.espn import EspnProvider, _final_clock, _parse_clock_minute
from app.services.live_feed.fixture import ExternalFixtureData
from app.services.live_feed.football_data import FootballDataProvider, estimate_minute, parse_football_data_match
from app.services.live_feed.provider import ProviderCapabilities
from app.services.managed_match import EvaluatedSnapshot
from app.services.match_list import managed_from_external
from app.services.prematch_prior import PreMatchPrior

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fit_and_backtest as fb  # noqa: E402

KICKOFF = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)
TABLE = get_fitted_params().stoppage_2h_remaining


def _fixture(
    minute: float,
    added: int,
    *,
    total: int = 90,
    status: MatchStatus = "live",
    score: tuple[int, int] = (1, 0),
    provider: str = "espn",
) -> ExternalFixtureData:
    return ExternalFixtureData(
        match_id="clock-test", league_vi="L", league_en="L", home_team="Home", away_team="Away", home_short="HOM",
        away_short="AWA", current_minute=minute, added_time=added, status=status,
        state=MatchStateSnapshot(home_goals=score[0], away_goals=score[1]), total_minutes=total,
        lambda_home_pre=1.45, lambda_away_pre=1.12, provider=provider, provider_match_id="1",
    )


def _served(ext: ExternalFixtureData, caps: ProviderCapabilities = EspnProvider.capabilities) -> EvaluatedSnapshot:
    return managed_from_external(ext, caps).snapshot()


def _espn(clock: str, state: str = "in") -> EvaluatedSnapshot:
    minute, added = _parse_clock_minute(clock, state)
    total = 120 if clock.startswith(("105", "120")) else 90
    if state == "post":
        minute, added = _final_clock(clock, minute, total, 0.0)
    return _served(_fixture(minute, added, total=total, status="ft" if state == "post" else "live"))


# --- clocks with no number (step 4) ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("clock", "status", "minute"),
    [
        ("HT", {"type": {"name": "STATUS_HALFTIME"}}, 45.0),
        ("HT", {"type": {"name": "STATUS_HALFTIME"}, "clock": 2700.0}, 45.0),
        ("", {"type": {"name": "STATUS_FIRST_HALF"}, "clock": 1830.0}, 30.5),
        ("", {"type": {"name": "STATUS_SECOND_HALF"}, "clock": 5400.0}, 90.0),
        ("HT", {"type": {"name": "STATUS_HALFTIME_ET"}, "clock": 6300.0}, 105.0),
        ("HT", {}, 0.0),  # nothing to go on: the ingestor keeps a tracked match at its last minute
        ("67'", {"type": {"name": "STATUS_HALFTIME"}, "clock": 2700.0}, 67.0),  # a shown number wins
    ],
)
def test_a_live_clock_with_no_number_reads_the_status(clock: str, status: dict, minute: float) -> None:
    assert _parse_clock_minute(clock, "in", status)[0] == minute


def test_a_match_first_seen_at_halftime_is_priced_at_45_not_at_kick_off() -> None:
    # a cold start during the break has no earlier minute to keep: with a 1-0 lead, "HT" used to price as at 0'
    at_45 = _served(_fixture(*_parse_clock_minute("45'", "in"))).query.probabilities.home_win
    at_ht = _served(_fixture(*_parse_clock_minute("HT", "in", {"type": {"name": "STATUS_HALFTIME"}}))).query.probabilities.home_win
    at_0 = _served(_fixture(0.0, default_added_time())).query.probabilities.home_win
    assert at_ht == pytest.approx(at_45) and at_ht > at_0 + 0.03


# --- the fitted table ---------------------------------------------------------------------------------------------


def test_fitted_stoppage_table_never_lets_the_time_left_grow() -> None:
    assert TABLE.played_min[0] == 0 and list(TABLE.played_min) == sorted(TABLE.played_min)
    remaining = TABLE.expected_remaining_min
    assert all(r > 0 for r in remaining) and all(b <= a for a, b in zip(remaining, remaining[1:], strict=False))
    assert all(b <= a for a, b in zip(TABLE.matches_still_playing, TABLE.matches_still_playing[1:], strict=False))
    assert TABLE.played_min[-1] <= TABLE.p99_min < TABLE.played_min[-1] + 1
    # at the period's end, the time still to come is the calibrated mean stoppage
    assert round(remaining[0]) == default_added_time()


def test_isotonic_fit_pools_rising_values_and_keeps_falling_ones() -> None:
    assert fb._isotonic_non_increasing([1.0, 3.0, 2.0], [1, 1, 1]) == pytest.approx([2.0, 2.0, 2.0])
    assert fb._isotonic_non_increasing([4.0, 1.0, 2.0], [1, 3, 1]) == pytest.approx([4.0, 1.25, 1.25])
    assert fb._isotonic_non_increasing([5.0, 3.0, 1.0], [2, 1, 9]) == pytest.approx([5.0, 3.0, 1.0])


def test_fit_stoppage_remaining_is_the_mean_time_left_beyond_each_minute() -> None:
    rng = np.random.default_rng(7)
    stoppages = np.concatenate([rng.uniform(1.0, 6.0, 900), rng.uniform(6.0, 12.0, 100)])
    fit = fb.fit_stoppage_remaining(stoppages)
    assert fit["played_min"] == list(range(int(np.percentile(stoppages, 99)) + 1))
    assert fit["matches_still_playing"][2] == int(np.sum(stoppages > 2))
    # uniform on (1, 6): before the rising tail, the time left beyond k is the mean of the matches still playing
    assert fit["expected_remaining_min"][0] == pytest.approx(float(np.mean(stoppages)), abs=1e-3)
    assert fit["expected_remaining_min"][1] == pytest.approx(float(np.mean(stoppages[stoppages > 1] - 1)), abs=1e-3)
    assert all(b <= a for a, b in zip(fit["expected_remaining_min"], fit["expected_remaining_min"][1:], strict=False))


# --- the rule --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("regulation", [90, 120])
@pytest.mark.parametrize("at_least", [0, 4, 9])
def test_expected_stoppage_always_ends_after_the_minute(regulation: int, at_least: int) -> None:
    ends = []
    for minute in np.arange(0.0, regulation + 20.0, 0.25):
        stoppage = expected_stoppage(float(minute), regulation, at_least)
        assert regulation + stoppage > minute and stoppage >= at_least
        if minute < regulation:
            assert stoppage == max(default_added_time(), at_least)
        ends.append(regulation + stoppage)
    assert ends == sorted(ends)  # the expected end never moves earlier


def test_time_left_on_a_whole_minute_clock_never_grows() -> None:
    left = [90 + expected_stoppage(90.0 + k, 90) - (90.0 + k) for k in range(0, 16)]
    assert left[0] == default_added_time() and all(b <= a for a, b in zip(left, left[1:], strict=False))
    assert min(left) >= 1


# --- the served path, every feed -------------------------------------------------------------------------------------

_ESPN_STOPPAGE = ["90'", *(f"90'+{n}'" for n in range(1, 10)), "90'+12'"]


def test_espn_stoppage_never_settles_and_the_leader_only_gains() -> None:
    wins = []
    for clock in _ESPN_STOPPAGE:
        snap = _espn(clock)
        p = snap.query.probabilities
        assert snap.query.phi_time > 0, clock
        assert 0 < p.home_win < 1 and p.draw > 0, clock  # one goal still changes the result
        wins.append(p.home_win)
    assert wins == sorted(wins)


@pytest.mark.parametrize("clock", ["45'+2'", "105'+1'", "120'", "120'+2'", "120'+5'"])
def test_espn_other_stoppage_never_settles(clock: str) -> None:
    snap = _espn(clock)
    assert snap.query.phi_time > 0 and snap.query.probabilities.home_win < 1


@pytest.mark.parametrize("clock", ["90'+4'", "90'+7'", "120'+2'"])
def test_espn_final_whistle_settles_the_result(clock: str) -> None:
    p = _espn(clock, state="post").query.probabilities
    assert p.home_win == pytest.approx(1.0) and p.draw == pytest.approx(0.0)


@pytest.mark.parametrize("after_kickoff", [100, 111, 120, 130, 300])
def test_football_data_estimated_clock_never_settles(after_kickoff: int) -> None:
    minute = estimate_minute(KICKOFF, KICKOFF + timedelta(minutes=after_kickoff), paused=False)
    assert minute <= 90.0 + TABLE.p99_min
    snap = _served(_fixture(minute, default_added_time(), provider="football-data.org"), FootballDataProvider.capabilities)
    assert snap.query.phi_time > 0 and snap.query.probabilities.home_win < 1


def test_football_data_finished_match_is_settled() -> None:
    raw = {"id": 1, "status": "FINISHED", "utcDate": KICKOFF.isoformat(), "homeTeam": {"name": "Home"},
           "awayTeam": {"name": "Away"}, "score": {"fullTime": {"home": 1, "away": 0}}}
    parsed = parse_football_data_match(raw, now=KICKOFF + timedelta(hours=3))
    assert parsed is not None and parsed["status"] == "ft"
    ext = _fixture(parsed["minute"], parsed["added_time"], status="ft", provider="football-data.org")
    assert _served(ext, FootballDataProvider.capabilities).query.probabilities.home_win == pytest.approx(1.0)


@pytest.mark.parametrize("extra", [None, 0, 5])
def test_api_football_stoppage_never_settles(extra: int | None) -> None:
    item = {"fixture": {"id": 9, "date": "2026-12-12T15:00:00+00:00",
                        "status": {"short": "2H", "elapsed": 90, "extra": extra}},
            "league": {"id": 0, "name": "Test"}, "teams": {"home": {"name": "Home"}, "away": {"name": "Away"}},
            "goals": {"home": 1, "away": 0}}
    ext = asyncio.run(api_football_fixture(item, PreMatchPrior.offline()))
    assert ext is not None and ext.status == "live"
    snap = _served(ext, ApiFootballProvider.capabilities)
    assert snap.query.phi_time > 0 and snap.query.probabilities.home_win < 1


@pytest.mark.parametrize("total", [90, 120])
@pytest.mark.parametrize("score", [(0, 0), (1, 0), (0, 2), (3, 3)])
def test_no_live_minute_is_ever_settled(total: int, score: tuple[int, int]) -> None:
    """The invariant: whatever the feed's stoppage figure, a match still being played has goal time left."""
    for minute in np.arange(0.0, total + 16.0, 1.0):
        for feed_added in (0, default_added_time()):
            ext = _fixture(float(minute), feed_added, total=total, score=score)
            assert _served(ext).query.phi_time > 0, (minute, feed_added)
