"""Keep the offline TypeScript engine (`frontend/src/lib/offline/`) in step with the Python engine.

Run after `scripts/fit_and_backtest.py`:
    python scripts/sync_offline_engine.py

Updates
  * `frontend/src/lib/offline/calibrated_params.json`, a copy of `app/engine/calibrated_params.json` that the offline
    engine reads its fitted constants from (the backend reads the JSON itself, through `app/engine/fitted_params.py`),
    and
  * `frontend/src/lib/offline/__fixtures__/engine.json`: inputs and outputs of the real backend functions, which the
    frontend parity test (`frontend/src/lib/offline/parity.test.ts`) replays through the offline engine, and
  * `frontend/src/lib/offline/__fixtures__/replay.json`: whole matches as the backend's `ManagedMatch` keeps them
    (the bundled replays, custom matches with a line-up, feed matches with a statistics history) and everything a
    viewer is shown of them at several minutes, which the frontend replays from the same seeds on the device.
    `tests/test_offline_fixtures.py` fails when the committed fixtures are stale.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.chatbot.intent_parser import ScenarioNotUnderstoodError, parse_what_if_intent  # noqa: E402
from app.chatbot.scenario_simulator import run_chained_what_if  # noqa: E402
from app.engine.knockout_engine import evaluate_knockout_qualification  # noqa: E402
from app.engine.shot_xg_model import compute_shot_geometry_and_xg  # noqa: E402
from app.engine.strength_model import compute_lambdas_from_season_stats  # noqa: E402
from app.engine.trajectory import TrajectoryEngine  # noqa: E402
from app.schemas.analytics_schema import ShotEvent, SwapSimulateRequest  # noqa: E402
from app.schemas.match_schema import (  # noqa: E402
    KnockoutConfig,
    LiveTacticalStats,
    MatchEvent,
    MatchStateSnapshot,
    TeamSeasonStatsInput,
)
from app.schemas.whatif_schema import ChainedScenarioStep, ChainedWhatIfRequest, WhatIfQueryRequest  # noqa: E402
from app.services.live_feed_ingestor import LiveMatchManager  # noqa: E402
from app.services.managed_match import (  # noqa: E402
    ManagedMatch,
    managed_from_statsbomb_bundle,
    parse_roster_csv,
)
from app.services.statsbomb_ingestor import load_bundled_statsbomb_dicts  # noqa: E402

CAL_PATH = BACKEND / "app/engine/calibrated_params.json"
OFFLINE_DIR = REPO / "frontend/src/lib/offline"
FRONTEND_PARAMS_PATH = OFFLINE_DIR / "calibrated_params.json"
FIXTURES_PATH = OFFLINE_DIR / "__fixtures__/engine.json"
REPLAY_FIXTURES_PATH = OFFLINE_DIR / "__fixtures__/replay.json"

# Live-statistics variants of the fixture grid: none, a feed with measured xG and momentum, a feed with shot counts only
LIVE_STATS_VARIANTS: dict[str, LiveTacticalStats | None] = {
    "none": None,
    "xg_feed": LiveTacticalStats(
        home_xg=1.12, away_xg=0.35, home_shots=9, away_shots=4, home_sot=4, away_sot=1,
        home_possession=58.0, away_possession=42.0, home_corners=5, away_corners=2,
        home_shots_10m=3, away_shots_10m=1, home_xg_5m_decay=0.21, away_xg_5m_decay=0.02,
        home_xg_15m_decay=0.48, away_xg_15m_decay=0.11, home_box_shots_15m=2, away_box_shots_15m=1,
        home_field_tilt_15m=0.64,
    ),
    "shot_counts": LiveTacticalStats(
        home_shots=6, away_shots=11, home_sot=2, away_sot=5, home_possession=41.0, away_possession=59.0,
        home_corners=1, away_corners=6,
    ),
}
LAMBDA_PAIRS: list[tuple[float, float]] = [(1.45, 1.12), (2.1, 0.75)]
QUERY_MINUTES_90 = [0.0, 30.0, 45.0, 60.0, 89.0, 92.5, 96.0]
QUERY_SCORES = [(0, 0), (1, 0), (0, 2), (2, 2)]
QUERY_REDS = [(0, 0), (0, 1)]
QUERY_ADDED_TIME_90 = 4
QUERY_MINUTES_120 = [0.0, 60.0, 95.0, 104.5, 121.0]
QUERY_ADDED_TIME_120 = 2


def _engine_input(lam_h: float, lam_a: float, total_minutes: int, stats_key: str) -> dict[str, Any]:
    stats = LIVE_STATS_VARIANTS[stats_key]
    return {
        "lambda_home_pre": lam_h,
        "lambda_away_pre": lam_a,
        "total_minutes": total_minutes,
        "live_stats": stats.model_dump(mode="json") if stats is not None else None,
    }


def _engine(inp: dict[str, Any]) -> TrajectoryEngine:
    stats = inp["live_stats"]
    return TrajectoryEngine(
        lambda_home_pre=inp["lambda_home_pre"],
        lambda_away_pre=inp["lambda_away_pre"],
        total_minutes=inp["total_minutes"],
        live_stats=LiveTacticalStats(**stats) if stats is not None else None,
    )


def _query_case(engine_in: dict[str, Any], minute: float, state: tuple[int, int, int, int], added: int) -> dict[str, Any]:
    g_h, g_a, r_h, r_a = state
    q = _engine(engine_in).query(minute, g_h, g_a, r_h, r_a, added_time=added)
    return {
        "input": {
            "engine": engine_in,
            "minute": minute,
            "state": {"home_goals": g_h, "away_goals": g_a, "home_reds": r_h, "away_reds": r_a},
            "added_time": added,
        },
        "output": q.model_dump(mode="json"),
    }


def _query_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for lam_h, lam_a in LAMBDA_PAIRS:
        for stats_key in LIVE_STATS_VARIANTS:
            engine_in = _engine_input(lam_h, lam_a, 90, stats_key)
            for minute in QUERY_MINUTES_90:
                for g_h, g_a in QUERY_SCORES:
                    for r_h, r_a in QUERY_REDS:
                        cases.append(_query_case(engine_in, minute, (g_h, g_a, r_h, r_a), QUERY_ADDED_TIME_90))
    engine_in = _engine_input(0.9, 1.6, 120, "xg_feed")
    for minute in QUERY_MINUTES_120:
        for g_h, g_a in ((1, 1), (2, 1)):
            cases.append(_query_case(engine_in, minute, (g_h, g_a, 1, 0), QUERY_ADDED_TIME_120))
    return cases


# What-If questions, each asked at 60' of every score: the scenario understood, or why there is none
WHAT_IF_STATES = {"0-0": (0, 0, 0, 0), "2-0": (2, 0, 0, 0), "1-2": (1, 2, 0, 1)}
WHAT_IF_QUESTIONS = [
    "asdf qwerty", "Who will win?", "What if France score at minute 200?", "Nếu Pháp ghi bàn ở phút 97 thì sao?",
    "What if France win 5-0?", "What if France beat Argentina 3-2?", "What if Argentina lose to France 2-3?",
    "What if it is 1-0 at 80'?", "2-1 ở phút 80", "Nếu tỉ số lên 3-2 thì sao?", "Nếu France thua 2-4 thì sao?",
    "Còn phút 80 thì sao?", "What about the 85th minute?", "What if France score in the 80th minute?",
    "What if the 2-0 score holds until minute 85?", "Nếu giữ nguyên tỉ số 2-0 này đến phút 75 thì sao?",
    "What if it stays 3-0 until 80'?", "Giữ nguyên tỉ số thêm 10-15 phút nữa thì sao?",
    "What is France's win probability if it is 3-2 at 80'?", "What if France score 20 goals?",
    "Nếu đội khách bị thẻ đỏ và đội chủ nhà ghi 2 bàn ở phút 70 thì sao?", "What if FRA equalize at minute 75?",
    "Cần ghi thêm mấy bàn trước phút 80 để chắc chắn thắng trên 95%?", "How many more goals needed before minute 80 to exceed 95% win probability?",
    "Until what minute must the home team hold on to exceed 85% win probability?", "Hold the lead for another 40 minutes",
    # a formation is no score, and what does not happen is no event
    "What if France switch to 4-3-3 at minute 70?", "What if France go 4 - 2 - 3 - 1 and score?", "What if nobody scores until minute 80?",
    "Nếu không ai ghi bàn thì sao?", "What if France score and nobody else scores?", "What if France don’t score?", "Nếu France không ghi được bàn nào đến phút 80?",
    "Nếu đội khách không bị thủng lưới thì sao?", "What if there is no red card?", "What if France score but Argentina don't?",
    # whose goal or card it is, and how many
    "Nếu Pháp ghi bàn thì sao?", "What if they win 5-0?", "What are France's chances if Argentina score?", "Nếu Argentina ghi bàn thì France có gỡ hòa được không?",
    "Nếu Argentina bị France ghi bàn thì sao?", "What if France score 2 more goals?", "Nếu đội khách bị hai thẻ đỏ thì sao?", "Nếu Argentina chỉ còn 10 người thì sao?",
    "What if France score an own goal?", "What if France take the lead?", "Nếu Argentina bị dẫn trước thì sao?", "What if France go 4-2 up?", "What if it is 4-2 to France?",
    "What if the hosts beat France 4-2?", "What are France's chances if they score?", "If they score, can France equalize?", "If Mbappé scores, can Argentina still win?",
    "What if both teams score?", "What if Messi scores against France?", "What if France score and then get a red card?", "What if France score and equalize?",
    "What if France score a hat-trick?", "What if France score a few goals?", "What if France lose a man at 70'?", "Nếu tỉ số là 3-2 phút 85 thì sao?", "What if fra score?",
    # something the model does not know, and the minute
    "Nếu đội khách thay người ở phút 70 thì sao?", "What if there is a goal at 80'?", "Nếu đến phút 80 thì tỉ số là 3-2?", "What if France score at 80’?",
    "What if France score in 5 minutes?", "Nếu France ghi bàn trong 10 phút cuối thì sao?", "What if France score in stoppage time?",
    "What if France score 2 at 80?", "What if France score at 70' and Argentina equalize at 80'?", "What if France score with 5 minutes left?",
    "Nếu hết trận tỉ số là 3-3 thì sao?", "What if France score and hold the lead until 80'?", "What if the score doesn't change until 80'?",
    "What if Argentina double their lead at 70'?", "Nếu France lật ngược tỉ số 4-3 thì sao?", "Nếu France thắng đậm với tỉ số 4-2 thì sao?",
]
# (home, away, their codes, question), at 0-0: one name inside the other, a part of a name, a code that is a word too
WHAT_IF_NAMES = [
    ("Niger", "Nigeria", "NIG", "NGA", "What if Nigeria score?"), ("Guinea", "Guinea-Bissau", "GUI", "GNB", "What if Guinea score?"),
    ("Borussia Dortmund", "Bayern Munich", "BVB", "BAY", "What if Bayern score?"), ("Real Madrid", "Real Sociedad", "RMA", "RSO", "What if Real score?"),
    ("Manchester United", "Manchester City", "MAN", "MNC", "What if Man City have a man sent off?"), ("Brazil", "Haiti", "BRA", "HAI", "Nếu Brazil bị hai thẻ đỏ thì sao?"),
    ("Bosnia and Herzegovina", "France", "BIH", "FRA", "What if France beat Bosnia and Herzegovina 2-0?"),
]


def _what_if_parse_cases() -> list[dict[str, Any]]:
    asked = [(state, ("Argentina", "France", "ARG", "FRA"), q) for state in WHAT_IF_STATES.values() for q in WHAT_IF_QUESTIONS]
    asked += [(WHAT_IF_STATES["0-0"], tuple(names), q) for *names, q in WHAT_IF_NAMES]
    out: list[dict[str, Any]] = []
    for state, names, question in asked:
        teams = dict(zip(("home_team", "away_team", "home_short", "away_short"), names, strict=True))
        snap = MatchStateSnapshot(**dict(zip(("home_goals", "away_goals", "home_reds", "away_reds"), state, strict=True)))
        case: dict[str, Any] = {
            "input": {"question": question, "minute": 60.0, "state": snap.model_dump(mode="json"), "total_minutes": 90,
                      "added_time": 4, **teams},
            "scenario": None,
            "not_understood": None,
        }
        try:
            spec = asyncio.run(
                parse_what_if_intent(WhatIfQueryRequest(question=question), 60.0, snap, **teams, total_minutes=90, added_time=4)
            )
            case["scenario"] = spec.model_dump(mode="json")
        except ScenarioNotUnderstoodError as err:
            case["not_understood"] = [err.message_vi, err.message_en]
        out.append(case)
    return out


def _shot_xg_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    flag_sets = [
        {},
        {"is_header": True},
        {"is_set_piece": True, "under_pressure": True},
    ]
    spots = [(70.0, 50.0), (85.0, 30.0), (94.0, 62.0), (99.0, 50.0), (99.5, 99.5), (100.0, 46.0), (88.0, 5.0)]
    for x, y in spots:
        for team in ("home", "away"):
            for flags in flag_sets:
                x_team = x if team == "home" else 100.0 - x
                cases.append({"x": x_team, "y": y, "team": team, "is_penalty": False, **flags})
    cases.append({"x": 89.0, "y": 50.0, "team": "home", "is_penalty": True})
    cases.append({"x": -5.0, "y": 120.0, "team": "away", "under_pressure": True})
    out: list[dict[str, Any]] = []
    for c in cases:
        flags = {k: bool(c.get(k, False)) for k in ("is_header", "is_set_piece", "is_penalty", "under_pressure")}
        res = compute_shot_geometry_and_xg(c["x"], c["y"], c["team"], **flags)
        out.append(
            {
                "input": {"x": c["x"], "y": c["y"], "team": c["team"], **flags},
                "output": {
                    "xg": res.xg,
                    "distance_m": res.distance_m,
                    "goal_angle_rad": res.goal_angle_rad,
                    "goal_angle_deg": res.goal_angle_deg,
                },
            }
        )
    return out


def _strength_cases() -> list[dict[str, Any]]:
    records = [
        ({"matches_played": 20, "goals_for": 38, "goals_against": 18}, {"matches_played": 20, "goals_for": 22, "goals_against": 30}),
        ({"matches_played": 34, "goals_for": 81, "goals_against": 25}, {"matches_played": 34, "goals_for": 40, "goals_against": 52}),
        ({"matches_played": 5, "goals_for": None, "goals_against": 9}, {"matches_played": 6, "goals_for": 11, "goals_against": None}),
        ({"matches_played": 0, "goals_for": None, "goals_against": None}, {"matches_played": 0, "goals_for": None, "goals_against": None}),
    ]
    out: list[dict[str, Any]] = []
    for home, away in records:
        res = compute_lambdas_from_season_stats(TeamSeasonStatsInput(**home), TeamSeasonStatsInput(**away))
        out.append({"input": {"home": home, "away": away}, "output": res.model_dump(mode="json")})
    return out


def _knockout_cases() -> list[dict[str, Any]]:
    specs: list[tuple[dict[str, Any], float, tuple[int, int, int, int], int, dict[str, Any]]] = [
        (_engine_input(1.45, 1.12, 90, "xg_feed"), 80.0, (1, 1, 0, 0), 4, {"enabled": True}),
        (_engine_input(2.1, 0.75, 90, "none"), 70.0, (0, 1, 0, 0), 3,
         {"enabled": True, "is_two_leg": True, "first_leg_home_goals": 2, "first_leg_away_goals": 1, "home_penalty_skill": 0.55}),
        (_engine_input(1.45, 1.12, 90, "shot_counts"), 88.0, (2, 2, 1, 0), 5, {"enabled": True, "home_penalty_skill": 0.4}),
        (_engine_input(0.9, 1.6, 120, "none"), 105.0, (1, 1, 0, 0), 2, {"enabled": True}),
        (_engine_input(1.45, 1.12, 90, "none"), 60.0, (1, 0, 0, 0), 4, {"enabled": False}),
        # second-half stoppage of a 90-minute knockout match: still regulation, extra time follows a level score
        (_engine_input(1.45, 1.12, 90, "xg_feed"), 92.5, (1, 1, 0, 0), 5, {"enabled": True}),
    ]
    out: list[dict[str, Any]] = []
    for engine_in, minute, state, added, ko in specs:
        g_h, g_a, r_h, r_a = state
        q = _engine(engine_in).query(minute, g_h, g_a, r_h, r_a, added_time=added)
        cfg = KnockoutConfig(**ko)
        res = evaluate_knockout_qualification(
            q, engine_in["lambda_home_pre"], engine_in["lambda_away_pre"], cfg, total_minutes=engine_in["total_minutes"]
        )
        out.append(
            {
                "input": {
                    "engine": engine_in,
                    "minute": minute,
                    "state": {"home_goals": g_h, "away_goals": g_a, "home_reds": r_h, "away_reds": r_a},
                    "added_time": added,
                    "knockout": cfg.model_dump(mode="json"),
                },
                "output": res.model_dump(mode="json"),
            }
        )
    return out


def _chain_cases() -> list[dict[str, Any]]:
    specs: list[tuple[dict[str, Any], float, tuple[int, int, int, int], int, list[tuple[float, str]]]] = [
        (_engine_input(1.45, 1.12, 90, "xg_feed"), 60.0, (1, 0, 0, 0), 4,
         [(70.0, "away_goal"), (80.0, "hold"), (88.0, "home_red")]),
        (_engine_input(2.1, 0.75, 90, "none"), 30.0, (0, 0, 0, 0), 3,
         [(45.0, "home_goal"), (65.0, "away_goal"), (75.0, "hold"), (92.0, "home_goal")]),
        (_engine_input(0.9, 1.6, 90, "shot_counts"), 30.0, (0, 1, 1, 0), 4, [(20.0, "hold"), (99.0, "away_red")]),
    ]
    out: list[dict[str, Any]] = []
    for engine_in, minute, state, added, steps in specs:
        g_h, g_a, r_h, r_a = state
        cur = MatchStateSnapshot(home_goals=g_h, away_goals=g_a, home_reds=r_h, away_reds=r_a)
        req = ChainedWhatIfRequest(
            steps=[ChainedScenarioStep(minute=m, event_type=et) for m, et in steps],  # type: ignore[arg-type]
            lang="en",
            added_time=added,
        )
        res = run_chained_what_if(
            _engine(engine_in), req, minute, cur, home_team="Rivertown", away_team="Hillford", added_time=added
        )
        out.append(
            {
                "input": {
                    "engine": engine_in,
                    "current_minute": minute,
                    "state": cur.model_dump(mode="json"),
                    "added_time": added,
                    "home_team": "Rivertown",
                    "away_team": "Hillford",
                    "steps": [{"minute": m, "event_type": et} for m, et in steps],
                },
                "output": res.model_dump(mode="json"),
            }
        )
    return out


def _managed_match(spec: dict[str, Any]) -> ManagedMatch:
    stats = spec["live_stats"]
    override = spec["manual_state_override"]
    return ManagedMatch(
        match_id=spec["match_id"],
        mode=spec.get("mode", "custom"),
        league_vi="",
        league_en="",
        home_team=spec["home_team"],
        away_team=spec["away_team"],
        home_short=spec["home_short"],
        away_short=spec["away_short"],
        lambda_home_pre=spec["lambda_home_pre"],
        lambda_away_pre=spec["lambda_away_pre"],
        current_minute=spec["current_minute"],
        initial_minute=spec["current_minute"],
        total_minutes=spec["total_minutes"],
        added_time=spec["added_time"],
        status="paused",
        all_scripted_events=[MatchEvent(**e) for e in spec["events"]],
        manual_stats_override=LiveTacticalStats(**stats),
        manual_state_override=MatchStateSnapshot(**override) if override is not None else None,
    )


def _match_cases() -> list[dict[str, Any]]:
    """Ribbon, markers and scrubbed `GET /matches/{id}/query` answers of whole matches (first-half stoppage-time
    events included: the engine counts them at 45')."""
    events = [
        {"id": "e1", "minute": 12.0, "added_minute": 0, "type": "goal", "team": "home", "player": "A. Vance"},
        {"id": "e2", "minute": 45.0, "added_minute": 2, "type": "goal", "team": "away", "player": ""},
        {"id": "e3", "minute": 45.0, "added_minute": 3, "type": "red_card", "team": "home", "player": "K. Osei"},
        {"id": "e4", "minute": 67.4, "added_minute": 0, "type": "goal", "team": "away", "player": "L. Brandt"},
        {"id": "e5", "minute": 90.0, "added_minute": 2, "type": "goal", "team": "home", "player": "M. Ruiz"},
        {"id": "e6", "minute": 90.0, "added_minute": 5, "type": "goal", "team": "away", "player": "late"},
    ]
    et_events = [
        {"id": "x1", "minute": 34.0, "added_minute": 0, "type": "goal", "team": "away", "player": "R. Lind"},
        {"id": "x2", "minute": 90.0, "added_minute": 3, "type": "goal", "team": "home", "player": "J. Okafor"},
        {"id": "x3", "minute": 96.0, "added_minute": 0, "type": "red_card", "team": "away", "player": "P. Duarte"},
        {"id": "x4", "minute": 105.0, "added_minute": 1, "type": "goal", "team": "home", "player": "T. Silva"},
    ]
    specs: list[tuple[dict[str, Any], list[dict[str, Any]]]] = [
        (
            {
                "match_id": "fixture-replay", "home_team": "Rivertown", "away_team": "Hillford", "home_short": "RIV",
                "away_short": "HIL", "lambda_home_pre": 1.45, "lambda_away_pre": 1.12, "current_minute": 93.0,
                "total_minutes": 90, "added_time": 4, "events": events,
                "live_stats": LIVE_STATS_VARIANTS["xg_feed"].model_dump(mode="json"),  # type: ignore[union-attr]
                "manual_state_override": None,
            },
            [{"minute": 0.0}, {"minute": 12.0}, {"minute": 45.0}, {"minute": 46.5}, {"minute": 67.0}, {"minute": 92.0},
             {"minute": 93.0}, {"minute": 80.0, "home_goals": 3, "away_reds": 1}, {"minute": 50.0, "added_time": 7}],
        ),
        (
            {
                "match_id": "fixture-midgame", "home_team": "Rivertown", "away_team": "Hillford", "home_short": "RIV",
                "away_short": "HIL", "lambda_home_pre": 2.1, "lambda_away_pre": 0.75, "current_minute": 0.0,
                "total_minutes": 90, "added_time": 3, "events": [],
                "live_stats": LiveTacticalStats().model_dump(mode="json"),
                "manual_state_override": {"home_goals": 1, "away_goals": 2, "home_reds": 0, "away_reds": 1},
            },
            [{"minute": 0.0}, {"minute": 30.0}, {"minute": 30.0, "home_reds": 1}, {"minute": 30.0, "home_goals": 4}],
        ),
        # replays: a real length and stoppage the model must not use before they are known (`ManagedMatch.clock_at`)
        (
            {
                "match_id": "fixture-et-replay", "mode": "replay", "home_team": "Rivertown", "away_team": "Hillford",
                "home_short": "RIV", "away_short": "HIL", "lambda_home_pre": 1.3, "lambda_away_pre": 1.2,
                "current_minute": 100.0, "total_minutes": 120, "added_time": 2, "events": et_events,
                "live_stats": LIVE_STATS_VARIANTS["xg_feed"].model_dump(mode="json"),  # type: ignore[union-attr]
                "manual_state_override": None,
            },
            [{"minute": 0.0}, {"minute": 60.0}, {"minute": 90.0}, {"minute": 90.5}, {"minute": 97.0},
             {"minute": 100.0}, {"minute": 80.0, "added_time": 6}],
        ),
        (
            {
                "match_id": "fixture-stoppage-replay", "mode": "replay", "home_team": "Rivertown",
                "away_team": "Hillford", "home_short": "RIV", "away_short": "HIL", "lambda_home_pre": 1.45,
                "lambda_away_pre": 1.12, "current_minute": 95.5, "total_minutes": 90, "added_time": 7,
                "events": events[:5],
                "live_stats": LIVE_STATS_VARIANTS["shot_counts"].model_dump(mode="json"),  # type: ignore[union-attr]
                "manual_state_override": None,
            },
            [{"minute": 45.0}, {"minute": 88.0}, {"minute": 91.0}, {"minute": 94.0}, {"minute": 95.5}],
        ),
        # feed matches in stoppage time ("90'+4'", "90'+6'"): the feed's stoppage figure is only a lower bound, so the
        # leader's win is never certain before the final whistle (`ManagedMatch.clock_at`)
        *(
            (
                {
                    "match_id": f"fixture-feed-90+{shown}", "mode": "external", "home_team": "Rivertown",
                    "away_team": "Hillford", "home_short": "RIV", "away_short": "HIL", "lambda_home_pre": 1.45,
                    "lambda_away_pre": 1.12, "current_minute": 90.0 + shown, "total_minutes": 90,
                    "added_time": max(4, shown), "events": events[:1],
                    "live_stats": LIVE_STATS_VARIANTS["shot_counts"].model_dump(mode="json"),  # type: ignore[union-attr]
                    "manual_state_override": {"home_goals": 1, "away_goals": 0, "home_reds": 0, "away_reds": 0},
                },
                [{"minute": 60.0}, {"minute": 91.0}, {"minute": 92.5}, {"minute": 90.0 + shown}],
            )
            for shown in (4, 6)
        ),
    ]
    mgr = LiveMatchManager()
    out: list[dict[str, Any]] = []
    for spec, scrubs in specs:
        managed = _managed_match(spec)
        mgr.matches.add(managed)
        full = managed.to_full_state()
        scrub_out = []
        for s in scrubs:
            q = asyncio.run(mgr.query_match_minute(managed.match_id, **s))
            assert q is not None
            scrub_out.append({"params": s, "output": q.model_dump(mode="json")})
        out.append(
            {
                "input": spec,
                "output": {
                    "events": [e.model_dump(mode="json") for e in full.events],
                    "markers": [m.model_dump(mode="json") for m in full.markers],
                    "ribbon": [p.model_dump(mode="json") for p in full.ribbon],
                    "current_query": full.current_query.model_dump(mode="json"),
                    "state": full.match.state.model_dump(mode="json"),
                    "radar": full.match.radar.model_dump(mode="json"),
                    # the summary's length and stoppage, as known now: what a frontend seed is built from
                    "clock": {"total_minutes": full.match.total_minutes, "added_time": full.match.added_time},
                    "scrubs": scrub_out,
                },
            }
        )
    return out


# --- whole matches (replay.json) -----------------------------------------------------------------------------------

ROSTER_CSV = """team,name,position,is_starter,xg_per90,xa_per90,penalty_conversion
# a comment line and a blank line are skipped

home,R. Keeper,GK,1
home,A. Vance,FW,1,0.52,0.18,0.84
home,K. Osei,MF,1
home,M. Ruiz,DF,yes,,,
home,"T. Silva, Jr.",FW,0,0.61,0.12,0.9
home,J. Okafor,MF,bench
away,H. Stopper,GK,1
away,L. Brandt,FW,1,0.44,0.2,0.8
away,P. Duarte,MF,starter
away,R. Lind,DF,1,9.9,0.1,0.7
away,S. Bench,ST,0
away,Y. Spare,MF,no,0.3,0.25
"""

ROSTER_CSV_CASES: list[tuple[str, str, str]] = [
    (ROSTER_CSV, "Rivertown", "Hillford"),
    (
        "rivertown,N. One,gk,1\nHILLFORD,N. Two,FW,1,abc,1e-1,1.5\n2,N. Three\nh,,MF,1\nx,N. Four,DF,y\nhome\n"
        "1,N. Five,MF,xi,0.2,0.3,0.75\n",
        "Rivertown",
        "Hillford",
    ),
    ("side,name\n# no players\n", "Home", "Away"),
]


def _seed(m: ManagedMatch) -> dict[str, Any]:
    """The match as `GET /matches/{id}/seed` gives it to the device (the test turns it into the engine's seed)."""
    return m.to_seed().model_dump(mode="json")


def _first_swap(m: ManagedMatch, side: str) -> dict[str, str] | None:
    """A starter -> bench swap of `side` from the line-up now (an outfield player each way when there is one)."""
    roster = [p for p in m.snapshot().roster if p.team == side]
    on = [p for p in roster if p.is_on_pitch and p.position != "GK"]
    off = [p for p in roster if not p.is_on_pitch and p.position != "GK"]
    if not on or not off:
        return None
    return {"side": side, "player_out_id": on[0].player_id, "player_in_id": off[-1].player_id}


def _snapshot_case(
    mgr: LiveMatchManager, m: ManagedMatch, minute: float, scrubs: list[dict[str, Any]], swaps: bool
) -> dict[str, Any]:
    m.current_minute = minute
    swap_params = [p for p in (_first_swap(m, "home"), _first_swap(m, "away")) if p] if swaps else []
    swap_out = []
    for prm in swap_params:
        rec = asyncio.run(mgr.simulate_swap(m.match_id, SwapSimulateRequest(**prm)))  # type: ignore[arg-type]
        assert rec is not None
        swap_out.append({"params": prm, "output": rec.model_dump(mode="json")})
    scrub_out = []
    for prm in scrubs:
        q = asyncio.run(mgr.query_match_minute(m.match_id, **prm))
        assert q is not None
        scrub_out.append({"params": prm, "output": q.model_dump(mode="json")})
    return {
        "match_id": m.match_id,
        "minute": minute,
        "output": {
            "full_state": m.to_full_state().model_dump(mode="json"),
            "analytics": m.to_analytics().model_dump(mode="json"),
            "coach_home": m.to_coach_lab("home").model_dump(mode="json"),
            "coach_away": m.to_coach_lab("away").model_dump(mode="json"),
            "desk": m.to_broadcast_desk().model_dump(mode="json"),
            "scrubs": scrub_out,
            "swaps": swap_out,
        },
    }


def _feed_stats(minute: float, scale: float) -> LiveTacticalStats:
    """A feed's running statistics at `minute` (shot counts, xG and possession growing through the match)."""
    f = minute / 90.0
    return LiveTacticalStats(
        home_xg=round(1.4 * f * scale, 2), away_xg=round(0.6 * f, 2), home_shots=int(12 * f * scale),
        away_shots=int(7 * f), home_sot=int(5 * f), away_sot=int(2 * f), home_possession=57.0,
        away_possession=43.0, home_corners=int(6 * f), away_corners=int(3 * f),
    )


def _custom_matches() -> list[ManagedMatch]:
    roster = parse_roster_csv(ROSTER_CSV, "Rivertown", "Hillford")
    with_line_up = ManagedMatch(
        match_id="fixture-custom-lineup", mode="custom", league_vi="Giải thử", league_en="Fixture League",
        home_team="Rivertown", away_team="Hillford", home_short="RIV", away_short="HIL", lambda_home_pre=1.38,
        lambda_away_pre=1.05, current_minute=70.0, initial_minute=0.0, added_time=5, status="paused",
        telemetry_source="custom_xg", headline_vi="Tự tạo", headline_en="Custom",
        all_scripted_events=[
            MatchEvent(id="c1", minute=30.0, type="goal", team="home", player="A. Vance"),
            MatchEvent(id="c2", minute=55.0, type="red_card", team="away", player="P. Duarte"),
            MatchEvent(id="c3", minute=62.0, type="goal", team="away", player="L. Brandt"),
        ],
        all_scripted_shots=[
            ShotEvent(id="s1", minute=12.0, team="home", player="A. Vance", x=88.0, y=46.0, xg=0.21, outcome="saved"),
            ShotEvent(id="s2", minute=30.0, team="home", player="A. Vance", x=92.0, y=52.0, xg=0.38, outcome="goal"),
            ShotEvent(id="s3", minute=48.5, team="away", player="R. Lind", x=24.0, y=70.0, xg=0.05, outcome="off_target"),
            ShotEvent(id="s4", minute=62.0, team="away", player="L. Brandt", x=9.0, y=49.0, xg=0.44, outcome="goal"),
            ShotEvent(id="s5", minute=66.0, team="home", player="", x=83.0, y=20.0, xg=0.07, outcome="blocked"),
        ],
        base_roster=roster,
        substitutions=[{"minute": 64.0, "team": "home", "player_out": "K. Osei", "player_in": "J. Okafor"}],
        manual_rate_mult_home=1.06,
        manual_rate_mult_away=0.97,
        manual_stats_override=LIVE_STATS_VARIANTS["xg_feed"],
        knockout_config=KnockoutConfig(
            enabled=True, is_two_leg=True, first_leg_home_goals=1, first_leg_away_goals=0, home_penalty_skill=0.55
        ),
    )
    no_line_up = ManagedMatch(
        match_id="fixture-custom-state", mode="custom", league_vi="", league_en="", home_team="Rivertown",
        away_team="Hillford", home_short="RIV", away_short="HIL", lambda_home_pre=1.6, lambda_away_pre=1.2,
        current_minute=60.0, initial_minute=60.0, added_time=3, status="paused", telemetry_source="custom_xg",
        manual_state_override=MatchStateSnapshot(home_goals=2, away_goals=1, home_reds=0, away_reds=1),
        knockout_config=KnockoutConfig(enabled=True, home_penalty_skill=0.4),
    )
    return [with_line_up, no_line_up]


def _feed_matches() -> list[tuple[ManagedMatch, float]]:
    events = [
        MatchEvent(id="f1", minute=23.0, type="goal", team="home", player="X. Feed"),
        MatchEvent(id="f2", minute=52.0, type="goal", team="away", player=""),
    ]
    out: list[tuple[ManagedMatch, float]] = []
    for match_id, minute, added, total, status, shootout, ko in (
        ("fixture-feed-live", 67.0, 0, 90, "live", False, False),
        ("fixture-feed-stoppage", 92.5, 4, 90, "live", False, False),
        ("fixture-feed-shootout", 122.0, 2, 120, "live", True, True),
        ("fixture-feed-finished", 94.0, 4, 90, "ft", False, False),
    ):
        history = [(t, _feed_stats(t, 1.0 + 0.002 * t)) for t in (15.0, 30.0, 45.0, 60.0, 67.0, 80.0, 92.5, 110.0, 122.0) if t <= minute]
        m = ManagedMatch(
            match_id=match_id, mode="external", league_vi="Giải", league_en="League", home_team="Rivertown",
            away_team="Hillford", home_short="RIV", away_short="HIL", lambda_home_pre=1.5, lambda_away_pre=1.1,
            current_minute=minute, initial_minute=minute, total_minutes=total, added_time=added, status=status,
            telemetry_source="espn", feed_note_vi="không có xG", feed_note_en="no xG", all_scripted_events=list(events),
            manual_state_override=MatchStateSnapshot(home_goals=1, away_goals=1 if total == 90 else 1),
            manual_stats_override=history[-1][1], stats_history=history, shootout=shootout,
            knockout_config=KnockoutConfig(enabled=ko),
        )
        out.append((m, minute))
    return out


def build_replay_fixtures() -> dict[str, list[dict[str, Any]]]:
    mgr = LiveMatchManager()
    seeds: list[dict[str, Any]] = []
    cases: list[dict[str, Any]] = []

    def add(m: ManagedMatch, minutes: list[float], scrubs: list[dict[str, Any]]) -> None:
        mgr.matches.add(m)
        seeds.append(_seed(m))
        for i, minute in enumerate(minutes):
            last = i == len(minutes) - 1
            cases.append(_snapshot_case(mgr, m, minute, scrubs if last else [], swaps=last))

    for bundle in load_bundled_statsbomb_dicts():
        m = managed_from_statsbomb_bundle(bundle)
        end = float(m.total_minutes + m.added_time)
        add(
            m,
            [m.initial_minute, 91.5, end],
            [{"minute": 30.0}, {"minute": 45.0}, {"minute": 46.5}, {"minute": 91.0},
             {"minute": 100.0, "home_goals": 3}, {"minute": 60.0, "added_time": 6}],
        )
    for m in _custom_matches():
        add(m, [m.current_minute], [{"minute": 20.0}, {"minute": 50.0}, {"minute": 75.0, "away_reds": 2}])
    for m, minute in _feed_matches():
        add(m, [minute], [{"minute": 10.0}, {"minute": 40.0}, {"minute": 61.0}, {"minute": minute},
                          {"minute": 70.0, "away_goals": 3}])
    roster = [
        {"input": {"csv": csv_text, "home_team": h, "away_team": a},
         "output": [p.model_dump(mode="json") for p in parse_roster_csv(csv_text, h, a)]}
        for csv_text, h, a in ROSTER_CSV_CASES
    ]
    return {"seeds": seeds, "snapshots": cases, "roster_csv": roster}


def build_fixtures() -> dict[str, list[dict[str, Any]]]:
    return {
        "query": _query_cases(),
        "shot_xg": _shot_xg_cases(),
        "what_if_parse": _what_if_parse_cases(),
        "strength": _strength_cases(),
        "knockout": _knockout_cases(),
        "chain": _chain_cases(),
        "match": _match_cases(),
    }


def render_fixtures(fixtures: dict[str, list[dict[str, Any]]]) -> str:
    """One case per line (diff-friendly), keys sorted."""
    blocks = []
    for name in sorted(fixtures):
        rows = ",\n".join("    " + json.dumps(c, sort_keys=True, ensure_ascii=False, separators=(",", ":")) for c in fixtures[name])
        blocks.append(f'  "{name}": [\n{rows}\n  ]')
    return "{\n" + ",\n".join(blocks) + "\n}\n"


def write_offline_engine_files() -> None:
    FIXTURES_PATH.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(CAL_PATH, FRONTEND_PARAMS_PATH)
    FIXTURES_PATH.write_text(render_fixtures(build_fixtures()), encoding="utf-8", newline="\n")
    REPLAY_FIXTURES_PATH.write_text(render_fixtures(build_replay_fixtures()), encoding="utf-8", newline="\n")


def main() -> None:
    cal = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    write_offline_engine_files()
    print(
        f"Synced {FRONTEND_PARAMS_PATH.relative_to(REPO)}, {FIXTURES_PATH.relative_to(REPO)} and "
        f"{REPLAY_FIXTURES_PATH.relative_to(REPO)} to schema {cal['schema_version']}"
    )


if __name__ == "__main__":
    main()
