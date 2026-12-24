"""Match timeline: the fit computes the same in-play features as the app, and every event sits on one match clock.

`fixtures/statsbomb_events_3942226.json.gz` holds the StatsBomb Open Data events of bundled match sb-3942226
(a 120-minute match with a 120+5' red card) trimmed to the fields the parser reads; parsing it gives exactly the
feed the full event file gives.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from app.engine.bayesian_live_stats import live_evidence, momentum_diffs
from app.engine.fitted_params import default_added_time
from app.engine.match_timeline import (
    MatchTimeline,
    TimelineShot,
    effective_minute,
    parse_statsbomb_events,
    statsbomb_clock,
)
from app.engine.trajectory import TrajectoryEngine
from app.services.live_feed_ingestor import LiveMatchManager
from app.services.managed_match import ManagedMatch, managed_from_statsbomb_bundle
from app.services.statsbomb_ingestor import load_bundled_statsbomb_dicts

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fit_and_backtest as fb  # noqa: E402

RAW = json.loads(gzip.decompress((Path(__file__).parent / "fixtures" / "statsbomb_events_3942226.json.gz").read_bytes()))
BUNDLE = next(b for b in load_bundled_statsbomb_dicts() if b["statsbomb_match_id"] == RAW["statsbomb_match_id"])
FEED = parse_statsbomb_events(RAW["events"], RAW["home_team"], RAW["away_team"], f"sb-{RAW['statsbomb_match_id']}")
FULL_TIME = float(FEED.regulation_minutes + FEED.added_time)
CHECKPOINTS = (0.0, 0.5, 15.0, 30.0, 45.0, 52.3, 60.0, 75.0, 85.0, 90.0, 95.0, 105.0, 110.0, 118.88, 119.0, 124.92, FULL_TIME)


def _app_row(mm: ManagedMatch, minute: float) -> dict[str, Any]:
    """The in-play model's inputs as the app computes them for a replay at `minute`."""
    mm.current_minute = minute
    stats = mm.current_live_stats()
    ev = live_evidence(stats)
    st = mm.current_state_snapshot()
    return {
        "minute": minute,
        "gh": st.home_goals,
        "ga": st.away_goals,
        "rh": st.home_reds,
        "ra": st.away_reds,
        "live": ev is not None,
        "h_xg": ev.xg_home if ev is not None else 0.0,
        "a_xg": ev.xg_away if ev is not None else 0.0,
        "poss_h": float(stats.home_possession),
        "mom_d": momentum_diffs(stats),
    }


def test_committed_bundle_is_the_parser_output() -> None:
    fields = json.loads(json.dumps(FEED.bundle_fields()))
    assert {k: BUNDLE[k] for k in fields} == fields


@pytest.mark.parametrize("minute", CHECKPOINTS)
def test_fit_and_app_compute_identical_features(minute: float) -> None:
    assert fb.checkpoint_row(FEED.timeline(), minute) == _app_row(managed_from_statsbomb_bundle(BUNDLE), minute)


def test_final_period_stoppage_red_card_counts_before_the_final_whistle() -> None:
    # stored as 124.9 + 5 before, it sat at 129.9', after the 127' final whistle, and never counted
    mm = managed_from_statsbomb_bundle(BUNDLE)
    mm.current_minute = FULL_TIME
    assert mm.current_state_snapshot().home_reds == 1
    assert [e.type for e in mm.active_events_monotonic()][-1] == "red_card"


def test_scrubbed_query_uses_the_live_stats_at_that_minute() -> None:
    mgr = LiveMatchManager()
    mm = managed_from_statsbomb_bundle(BUNDLE)
    mm.current_minute = FULL_TIME
    mgr._matches[mm.match_id] = mm
    q = asyncio.run(mgr.query_match_minute(mm.match_id, 60.0))
    assert q is not None
    # at 60' the replay is not yet known to go to extra time, nor its stoppage
    total_60, added_60 = mm.clock_at(60.0)
    assert (total_60, added_60) == (90, default_added_time()) != (mm.total_minutes, mm.added_time)
    at_60 = TrajectoryEngine(
        mm.lambda_home_pre, mm.lambda_away_pre, total_60, mm.active_events_monotonic(), mm.live_stats_at(60.0)
    ).query(60.0, added_time=added_60)
    assert q.probabilities == at_60.probabilities
    now = mm.build_engine().query(60.0, added_time=mm.added_time)
    assert q.bayesian_multiplier_home != now.bayesian_multiplier_home  # not the full-time statistics


def test_match_clock() -> None:
    assert effective_minute(45.0, 2, 90) == 45.0
    assert effective_minute(90.0, 3, 90) == 93.0
    assert effective_minute(90.0, 3, 120) == 90.0
    assert effective_minute(105.0, 1, 120) == 105.0
    assert effective_minute(120.0, 2, 120) == 122.0
    assert statsbomb_clock(1, 46.5, 90) == (45.0, 2)
    assert statsbomb_clock(2, 93.5, 90) == (93.5, 0)
    assert statsbomb_clock(2, 92.0, 120) == (90.0, 2)
    assert statsbomb_clock(3, 106.2, 120) == (105.0, 2)
    assert statsbomb_clock(4, 124.9, 120) == (124.9, 0)


def test_live_stats_use_only_what_happened_by_then() -> None:
    zero = dict.fromkeys(("h_passes", "a_passes", "h_f3", "a_f3", "h_cor", "a_cor"), 0)
    tl = MatchTimeline(
        counts={1: {**zero, "h_passes": 10, "h_f3": 2}, 2: {**zero, "a_passes": 30, "a_f3": 6}},
        shots=[TimelineShot(1.5, "home", 0.3, True, True)],
    )
    kickoff = tl.live_stats_at(0.0)
    assert (kickoff.home_possession, kickoff.home_field_tilt_15m, kickoff.home_xg) == (50.0, 0.5, 0.0)
    one = tl.live_stats_at(1.0)
    assert (one.home_possession, one.home_field_tilt_15m, one.home_shots) == (100.0, 1.0, 0)
    mid = tl.live_stats_at(1.5)  # the shot counts; minute 2's passes are not complete yet
    assert (mid.home_possession, mid.home_shots, mid.home_xg) == (100.0, 1, 0.3)
    two = tl.live_stats_at(2.0)
    assert (two.home_possession, two.home_field_tilt_15m) == (25.0, 0.25)
    assert MatchTimeline().live_stats_at(30.0).home_field_tilt_15m is None  # no per-minute counts in the feed
