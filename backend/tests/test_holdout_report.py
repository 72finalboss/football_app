"""The report-only holdouts (`scripts/holdout_report.py`, plan 07 items 4a and 5): which checkpoints exist, what each
input level keeps, how ESPN scoreboards become replays, and that a replay prices a checkpoint as the app does."""

from __future__ import annotations

import json
import math
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import espn_scoreboards as es  # noqa: E402
import fit_and_backtest as fb  # noqa: E402
import holdout_report as hr  # noqa: E402

from app.engine import inplay_model as im  # noqa: E402
from app.engine.match_timeline import MatchTimeline, expected_stoppage  # noqa: E402
from app.schemas.match_schema import LiveTacticalStats, MatchEvent, MatchStateSnapshot  # noqa: E402
from app.services.live_feed import ExternalFixtureData, ProviderCapabilities  # noqa: E402
from app.services.live_feed_ingestor import managed_from_external  # noqa: E402

KICKOFF = datetime(2025, 3, 1, 15, 0, tzinfo=UTC)


def _match(stoppage: float | None, events: list[MatchEvent] | None = None, result: tuple[int, int] = (1, 0)) -> hr.ReplayMatch:
    return hr.ReplayMatch(
        key="m1", group="g", prior=(1.5, 1.1), prior_source="test", result=result,
        timeline=MatchTimeline.from_feed(events or [], regulation_minutes=90), stoppage_played=stoppage,
    )


def test_a_stoppage_checkpoint_exists_only_while_the_match_is_still_being_played() -> None:
    minutes = (*hr.LATE_CHECKPOINTS, *hr.STOPPAGE_CHECKPOINTS)
    assert hr.checkpoints_for(_match(3.4), minutes) == [80.0, 85.0, 88.0, 91.0, 92.0, 93.0]
    assert hr.checkpoints_for(_match(6.0), minutes)[-1] == 95.0
    assert hr.checkpoints_for(_match(None), (*minutes, 90)) == [80.0, 85.0, 88.0, 90.0]  # stoppage unknown: none
    assert [hr.checkpoint_label(m) for m in (0.0, 88.0, 90.0, 93.0)] == ["0", "88", "90", "90+3"]


def test_the_espn_like_level_keeps_only_what_the_espn_path_fills() -> None:
    full = LiveTacticalStats(
        home_xg=1.4, away_xg=0.3, home_shots=9, away_shots=4, home_sot=4, away_sot=1, home_possession=61.0,
        away_possession=39.0, home_corners=5, away_corners=2, home_shots_10m=3, home_xg_5m_decay=0.4,
        home_box_shots_15m=2, home_field_tilt_15m=0.7,
    )
    kept = hr.feed_stats(full)
    assert (kept.home_shots, kept.away_sot, kept.home_possession, kept.away_corners) == (9, 1, 61.0, 2)
    assert (kept.home_xg, kept.home_shots_10m, kept.home_xg_5m_decay, kept.home_box_shots_15m) == (0.0, 0, 0.0, 0)
    assert kept.home_field_tilt_15m is None


def test_the_clustered_standard_error() -> None:
    values = np.array([1.0, 3.0, 2.0, 6.0])
    keys = np.array(["a", "a", "b", "c"], dtype=object)
    mean, se = hr.clustered_mean(values, keys)
    resid = np.array([4.0 - 2 * 3.0, 2.0 - 3.0, 6.0 - 3.0])
    assert mean == 3.0 and se == pytest.approx(math.sqrt(3 / 2 * float(np.sum(resid**2))) / 4)
    assert math.isnan(hr.clustered_mean(values, np.array(["a"] * 4, dtype=object))[1])


def _detail(text: str, clock: str, team: str, **flags: Any) -> dict[str, Any]:
    return {"type": {"text": text}, "clock": {"displayValue": clock}, "team": {"id": team}, **flags}


def _event(
    eid: str,
    details: list[dict[str, Any]] | None,
    score: tuple[int, int],
    status: str = "STATUS_FULL_TIME",
    linescores: tuple[list[int], list[int]] | None = None,
) -> dict[str, Any]:
    def side(where: str, tid: str, name: str, sc: int, ls: list[int] | None) -> dict[str, Any]:
        c: dict[str, Any] = {"homeAway": where, "score": str(sc), "team": {"id": tid, "displayName": name}}
        if ls is not None:
            c["linescores"] = [{"value": v} for v in ls]
        return c

    comp: dict[str, Any] = {
        "date": KICKOFF.strftime("%Y-%m-%dT%H:%MZ"),
        "status": {"type": {"state": "post", "name": status, "completed": True}},
        "competitors": [
            side("home", "10", "Home FC", score[0], linescores[0] if linescores else None),
            side("away", "20", "Away FC", score[1], linescores[1] if linescores else None),
        ],
    }
    if details is not None:
        comp["details"] = details
    return {"id": eid, "date": comp["date"], "competitions": [comp]}


def test_espn_scoreboards_become_replays_only_when_their_events_give_the_90_minute_score() -> None:
    ok = _event("1", [
        _detail("Goal", "12'", "10", scoringPlay=True),
        _detail("Yellow Card", "30'", "20"),
        _detail("Goal - Header", "45'+2'", "20", scoringPlay=True),
        _detail("Red Card", "70'", "20", redCard=True),
        _detail("Penalty - Scored", "90'+4'", "10", scoringPlay=True),
    ], (2, 1))
    aet = _event("2", [
        _detail("Goal", "80'", "10", scoringPlay=True),
        _detail("Goal", "90'+3'", "20", scoringPlay=True),
        _detail("Goal", "104'", "10", scoringPlay=True),  # extra time: after the 90' result
        _detail("Penalty - Scored", "120'", "20", scoringPlay=True, shootout=True),
    ], (2, 1), status="STATUS_FINAL_AET", linescores=([0, 1, 1], [0, 1, 0]))
    wrong = _event("3", [_detail("Goal", "12'", "10", scoringPlay=True)], (2, 0))  # a goal missing
    bare = _event("4", None, (0, 0))
    fixtures, skipped = hr.parse_replay_month("eng.1", {"events": [ok, aet, wrong, bare]})
    assert [f.event_id for f in fixtures] == ["1", "2"]
    assert skipped == {"details_do_not_give_the_score": 1, "no_details": 1}
    first, second = fixtures
    assert first.result == (2, 1) and second.result == (1, 1)
    goals = [(e.minute, e.added_minute, e.team) for e in first.events if e.type == "goal"]
    assert goals == [(12.0, 0, "home"), (45.0, 2, "away"), (90.0, 4, "home")]
    assert [(e.minute, e.team) for e in first.events if e.type == "red_card"] == [(70.0, "away")]
    timeline = MatchTimeline.from_feed(list(first.events), regulation_minutes=90)
    assert timeline.state_at(90.0) == MatchStateSnapshot(home_goals=1, away_goals=1, away_reds=1)
    assert timeline.state_at(94.0).home_goals == 2  # the 90'+4' penalty
    assert hr.replay_group("eng.1") == "club leagues" and hr.replay_group("uefa.champions") == "club cups"
    assert hr.replay_group("fifa.friendly") == "national teams"


def test_a_replayed_checkpoint_is_priced_as_the_app_prices_a_score_only_feed() -> None:
    """No skew between the report and the app: a score-only feed match at 63' (0-1, a home red card) and the replay
    of the same state get the same 1X2."""
    events = [
        MatchEvent(id="g", minute=20.0, type="goal", team="away"),
        MatchEvent(id="r", minute=55.0, type="red_card", team="home"),
    ]
    m = _match(None, events, result=(0, 1))
    rows = hr.build_rows([m], (63.0,), counts=False)
    replay = hr.outcome_probs(im.fitted(), rows, "score_only")[0]
    assert rows["added"][0] == expected_stoppage(63.0, 90)
    ext = ExternalFixtureData(
        match_id="fd-1", league_vi="L", league_en="L", home_team="Home FC", away_team="Away FC", home_short="HOM",
        away_short="AWA", current_minute=63.0, added_time=0, status="live",
        state=MatchStateSnapshot(home_goals=0, away_goals=1, home_reds=1), lambda_home_pre=1.5, lambda_away_pre=1.1,
        provider="football-data.org", provider_match_id="1", events=events, events_known=True,
    )
    served = managed_from_external(ext, ProviderCapabilities("football-data.org", False, frozenset())).snapshot()
    pr = served.query.probabilities
    assert (served.state.home_goals, served.state.away_goals, served.state.home_reds) == (0, 1, 1)
    assert replay == pytest.approx([pr.home_win, pr.draw, pr.away_win], abs=1e-6)


def test_a_replay_knows_its_stoppage_from_the_final_clock() -> None:
    """Stoppage checkpoints of the feed replay: the final clock "90'+k'" gives k - 0.5 minutes played; a final clock
    of "90'" (none recorded) gives none, so the match has no 90'+k checkpoint."""
    long_ = _event("5", [_detail("Goal", "90'+5'", "10", scoringPlay=True)], (1, 0))
    long_["status"] = {"displayClock": "90'+7'", "type": {"completed": True}}
    bare = _event("6", [_detail("Goal", "12'", "10", scoringPlay=True)], (1, 0))
    bare["status"] = {"displayClock": "90'", "type": {"completed": True}}
    fixtures, _ = hr.parse_replay_month("eng.1", {"events": [long_, bare]})
    assert [f.stoppage_played for f in fixtures] == [6.5, None]
    assert hr.STOPPAGE_REPORT_FROM.isoformat() == "2025-08-01"  # after the served table's 2024/25 matches


def test_goal_timing_bins_espn_goals_as_the_fit_bins_statsbomb_ones(tmp_path: Path) -> None:
    """The served goal-timing curve (plan 07 item 12) comes from the scoreboards' goal minutes: "67'" is 66:xx, so
    65'-70'; "45'+2'" is first-half stoppage; "90'+3'" second-half stoppage. Only matches whose details give the score
    and whose final clock records the stoppage count, each once."""
    goals = [
        _detail("Goal", "5'", "10", scoringPlay=True),  # 4:xx -> 0'-5'
        _detail("Goal", "45'", "20", scoringPlay=True),  # 44:xx -> 40'-45'
        _detail("Goal", "45'+2'", "10", scoringPlay=True),
        _detail("Goal", "67'", "10", scoringPlay=True),
        _detail("Goal", "90'+3'", "20", scoringPlay=True),
    ]
    ok = _event("1", goals, (3, 2))
    ok["status"] = {"displayClock": "90'+6'", "type": {"completed": True}}
    unrecorded = _event("2", [_detail("Goal", "12'", "10", scoringPlay=True)], (1, 0))
    unrecorded["status"] = {"displayClock": "90'", "type": {"completed": True}}
    wrong = _event("3", [_detail("Goal", "30'", "10", scoringPlay=True)], (2, 0))  # a goal is missing
    wrong["status"] = {"displayClock": "90'+4'", "type": {"completed": True}}
    for month in ("202409", "202410"):  # the same match listed in two months counts once
        (tmp_path / "eng.1").mkdir(exist_ok=True)
        (tmp_path / "eng.1" / f"{month}.json").write_text(
            json.dumps({"events": [ok, unrecorded, wrong]}), encoding="utf-8"
        )
    got = es.goal_timing(["202409", "202410"], cache=tmp_path)
    assert got["n_matches"] == 1 and got["mean_stoppage_2h"] == 5.5
    assert (got["stop_1h_goals"], got["stop_2h_goals"]) == (1.0, 1.0)
    assert {int(i): v for i, v in enumerate(got["bins_5m"]) if v} == {0: 1.0, 8: 1.0, 13: 1.0}

    t = fb.goal_timing_summary(got["bins_5m"], got["stop_1h_goals"], got["stop_2h_goals"], got["mean_stoppage_2h"])
    # first-half stoppage folded into 40'-45': regular time is 4 goals and sums to 1
    assert t["shares_5m"][8] == 0.5 and sum(t["shares_5m"]) == pytest.approx(1.0)
    assert t["weight_per_min"] == round((1 / 4) / 5.5, 5) and t["n_goals"] == 5
    assert t["weight_se"] == round((1 / 4) / 5.5, 5)  # one stoppage goal: the weight itself
