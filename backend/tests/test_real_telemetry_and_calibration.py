"""Unit and integration tests for exact scoreline prediction, real telemetry, the 20s live poller and calibration."""

from __future__ import annotations

import asyncio
import math
import re
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.engine import inplay_model
from app.engine.bayesian_live_stats import build_attack_momentum_wave, momentum_diffs
from app.engine.fitted_params import get_fitted_params
from app.engine.penalty_shootout import compute_markov_penalty_shootout
from app.engine.shot_xg_model import compute_shot_geometry_and_xg
from app.engine.strength_model import compute_lambdas_from_season_stats
from app.engine.tactical_coach import compute_player_fatigue_factor, compute_player_swap_multipliers
from app.engine.trajectory import TrajectoryEngine
from app.engine.wpa_analytics import compute_shot_execution_wpa
from app.main import app
from app.schemas.analytics_schema import ShotEvent
from app.schemas.match_schema import (
    LiveTacticalStats,
    MatchEvent,
    MatchStateSnapshot,
    PlayerProfile,
    TeamSeasonStatsInput,
)
from app.services.live_feed import ExternalFixtureData, LiveFeed, ProviderCapabilities
from app.services.live_feed.espn import _espn_went_to_extra_time, extract_espn_event_id, parse_espn_summary_payload
from app.services.live_feed.provider import FixtureListing
from app.services.live_feed_ingestor import LiveMatchManager
from app.services.prematch_prior import PreMatchPrior


def test_explicit_exact_scoreline_prediction_invariants() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.62, lambda_away_pre=1.18)
    q = tr.query(minute=64.0, home_goals=2, away_goals=1, added_time=4)
    sp = q.scoreline_prediction
    assert sp is not None

    # 1. #1 Most Likely Score matches Top-5[0] and respects current score feasibility
    assert sp.most_likely_score.score == sp.top_5_scores[0].score
    assert sp.most_likely_score.home_goals >= 2
    assert sp.most_likely_score.away_goals >= 1
    assert len(sp.top_5_scores) == 5
    for a, b in zip(sp.top_5_scores, sp.top_5_scores[1:], strict=False):
        assert a.probability >= b.probability

    # 2. Compact 6x6 (0..5+) folded grid sums strictly to 1.0 and masks impossible rows/cols < (2, 1)
    grid = np.array(sp.score_grid_6x6, dtype=np.float64)
    assert grid.shape == (6, 6)
    assert grid.sum() == pytest.approx(1.0, abs=1e-4)
    assert np.all(grid[:2, :] == 0.0)
    assert np.all(grid[:, :1] == 0.0)

    # 3. Projected final goals = current goals + remaining expected goals
    assert sp.projected_final_goals.home == pytest.approx(2 + q.remaining_xg.home, abs=0.02)
    assert sp.projected_final_goals.away == pytest.approx(1 + q.remaining_xg.away, abs=0.02)

    # 4. Direct Empirical-Bayes season-stats prior shrinkage check
    season_res = compute_lambdas_from_season_stats(
        TeamSeasonStatsInput(matches_played=25, goals_for=60, goals_against=20),
        TeamSeasonStatsInput(matches_played=25, goals_for=28, goals_against=48),
    )
    assert season_res.lambda_home_pre > 2.0 > season_res.lambda_away_pre
    assert season_res.most_likely_score is not None


def test_geometric_shot_xg_monotonicity_and_modifiers() -> None:
    close_center = compute_shot_geometry_and_xg(94.0, 50.0, "home")
    box_edge = compute_shot_geometry_and_xg(83.0, 50.0, "home")
    long_wide = compute_shot_geometry_and_xg(72.0, 18.0, "home")
    assert close_center.xg > box_edge.xg > long_wide.xg
    assert close_center.distance_m < box_edge.distance_m < long_wide.distance_m
    assert close_center.goal_angle_deg > box_edge.goal_angle_deg

    # Away mirror symmetry (Away attacks x -> 0)
    away_close = compute_shot_geometry_and_xg(6.0, 50.0, "away")
    assert away_close.xg == pytest.approx(close_center.xg, abs=1e-6)

    # Header & defensive pressure reduce xG relative to open-play unpressured foot shot
    header_press = compute_shot_geometry_and_xg(91.0, 50.0, "home", is_header=True, under_pressure=True)
    open_foot = compute_shot_geometry_and_xg(91.0, 50.0, "home", is_header=False, under_pressure=False)
    assert open_foot.xg > header_press.xg

    pen = compute_shot_geometry_and_xg(89.5, 50.0, "home", is_penalty=True)
    assert 0.68 <= pen.xg <= 0.85


def test_pure_event_driven_momentum_wave_zero_oscillation() -> None:
    # With zero shots, zero red cards, and zero minute telemetry, momentum MUST be strictly 0.0 (no sin/cos!)
    quiet_wave = build_attack_momentum_wave(
        current_minute=45.0,
        shots=[],
        events=[],
        live_stats=LiveTacticalStats(home_possession=68.0, away_possession=32.0),
        minute_telemetry={},
    )
    assert len(quiet_wave) == 45
    assert all(pt.pressure == 0.0 for pt in quiet_wave)

    # Home shot at minute 20 creates causal positive impulse at m=20 that decays smoothly on 21, 22...
    shot = ShotEvent(id="s1", minute=20.0, team="home", player="Olmo", x=90.0, y=50.0, xg=0.35, outcome="saved")
    wave_shot = build_attack_momentum_wave(current_minute=25.0, shots=[shot], events=[], minute_telemetry={})
    assert wave_shot[18].pressure == 0.0  # minute 19 (causal: zero before shot!)
    assert wave_shot[19].pressure > 25.0  # minute 20 spike
    assert 0.0 < wave_shot[21].pressure < wave_shot[19].pressure  # exponential decay


def test_exact_counterfactual_shot_wpa_martingale_identity() -> None:
    tr = TrajectoryEngine(lambda_home_pre=1.45, lambda_away_pre=1.30)
    sh_goal = ShotEvent(id="g1", minute=74.0, team="home", player="Oyarzabal", x=92.0, y=50.0, xg=0.32, outcome="goal")
    sh_miss = sh_goal.model_copy(update={"outcome": "saved"})

    wpa_if_goal, swing_g = compute_shot_execution_wpa(tr, sh_goal, added_time=4)
    wpa_if_miss, swing_m = compute_shot_execution_wpa(tr, sh_miss, added_time=4)

    assert swing_g == pytest.approx(swing_m, abs=1e-9)
    assert wpa_if_goal > 0.0
    assert wpa_if_miss < 0.0
    # Martingale zero-expectation identity: q * WPA(goal) + (1 - q) * WPA(miss) == 0
    q = sh_goal.xg
    expected_exec_wpa = q * wpa_if_goal + (1.0 - q) * wpa_if_miss
    assert expected_exec_wpa == pytest.approx(0.0, abs=1e-5)


def test_five_taker_markov_penalty_shootout_monotonicity() -> None:
    from app.engine.player_profiles import default_profile_fields

    def prof(pid: str, name: str, team: str, pos: str, **over: float) -> PlayerProfile:
        return PlayerProfile(player_id=pid, name=name, team=team, position=pos, **{**default_profile_fields(pos), **over})

    elite_home = [prof(f"h{i}", f"Home Taker {i}", "home", "FW", penalty_conversion=0.88) for i in range(1, 7)] + [
        prof("hgk", "Emiliano Martínez", "home", "GK", gk_penalty_save_pct=0.29)
    ]
    avg_away = [prof(f"a{i}", f"Away Taker {i}", "away", "MF", penalty_conversion=0.74) for i in range(1, 7)] + [
        prof("agk", "Away GK", "away", "GK", gk_penalty_save_pct=0.14)
    ]

    detail = compute_markov_penalty_shootout(elite_home + avg_away)
    assert detail.home_shootout_win_prob + detail.away_shootout_win_prob == pytest.approx(1.0, abs=1e-4)
    assert detail.home_shootout_win_prob > 0.65
    assert len(detail.home_takers) == 5 and len(detail.away_takers) == 5
    assert detail.home_gk_name == "Emiliano Martínez"


def test_player_fatigue_decay_and_swap_multipliers() -> None:
    fp = get_fitted_params()
    onset, floor = fp.fatigue_onset_minute, fp.fatigue_floor
    assert compute_player_fatigue_factor(onset) == 1.0
    assert compute_player_fatigue_factor(75.0) < compute_player_fatigue_factor(60.0) < 1.0
    assert compute_player_fatigue_factor(90.0) < compute_player_fatigue_factor(75.0)
    assert compute_player_fatigue_factor(200.0) == floor  # never extrapolated below the fitted floor

    tired_cf = PlayerProfile(
        player_id="p1", name="Tired Starter", team="home", position="FW",
        minutes_played=78.0, xg_per90=0.26, xa_per90=0.10, penalty_conversion=0.76, gk_penalty_save_pct=0.2,
    )
    fresh_bale = PlayerProfile(
        player_id="p2", name="Gareth Bale", team="home", position="FW", is_starter=False, is_on_pitch=False,
        minutes_played=0.0, xg_per90=0.58, xa_per90=0.25, penalty_conversion=0.76, gk_penalty_save_pct=0.2,
    )
    mate = PlayerProfile(
        player_id="p3", name="Midfielder", team="home", position="MF",
        minutes_played=78.0, xg_per90=0.10, xa_per90=0.12, penalty_conversion=0.76, gk_penalty_save_pct=0.2,
    )
    team_on_pitch = [tired_cf, mate]
    att_m, def_m, fat_pct = compute_player_swap_multipliers(tired_cf, fresh_bale, team_on_pitch)
    fat = compute_player_fatigue_factor(78.0)
    total = (0.26 + 0.10) * fat + (0.10 + 0.12) * fat
    assert fat_pct == pytest.approx((1.0 - fat) * 100.0, abs=0.06)
    # share-of-involvement identity: 1 + (in - out * fatigue) / on-pitch total
    assert att_m == pytest.approx(1.0 + ((0.58 + 0.25) - (0.26 + 0.10) * fat) / total, abs=1e-4)
    assert def_m == 1.0  # no fitted player-level defensive effect
    # swapping a player for an identical fresh copy only removes his fatigue
    same = tired_cf.model_copy(update={"player_id": "p4", "minutes_played": 0.0})
    att_same, _, _ = compute_player_swap_multipliers(tired_cf, same, team_on_pitch)
    assert att_same == pytest.approx(1.0 + (0.36 * (1.0 - fat)) / total, abs=1e-4)


def test_espn_id_extractor_summary_parser_and_20s_live_poller() -> None:
    assert extract_espn_event_id("704649") == "704649"
    assert extract_espn_event_id("https://www.espn.com/soccer/match/_/gameId/704649/arsenal-liverpool") == "704649"
    assert extract_espn_event_id("https://www.espn.com/soccer/commentary/_/gameId/736192") == "736192"

    sample_summary = {
        "pickcenter": [{"provider": {"name": "IgnoredBookie"}, "overUnder": 2.5}],
        "header": {
            "league": {"slug": "uefa.champions", "name": "UEFA Champions League"},
            "competitions": [
                {
                    "status": {"displayClock": "67'", "type": {"state": "in"}},
                    "competitors": [
                        {"id": "86", "homeAway": "home", "score": "1", "team": {"id": "86", "displayName": "Real Madrid", "abbreviation": "RMA"}},
                        {"id": "160", "homeAway": "away", "score": "1", "team": {"id": "160", "displayName": "Borussia Dortmund", "abbreviation": "BVB"}},
                    ],
                }
            ],
        },
        "keyEvents": [
            {
                "type": {"text": "Goal"},
                "team": {"id": "160"},
                "clock": {"displayValue": "34'"},
                "participants": [{"athlete": {"displayName": "Donyell Malen"}}],
            },
            {
                "type": {"text": "Goal"},
                "team": {"id": "86"},
                "clock": {"displayValue": "60'"},
                "participants": [{"athlete": {"displayName": "Antonio Rüdiger"}}],
            },
        ],
        "boxscore": {
            "teams": [
                {"team": {"id": "86"}, "statistics": [{"name": "possessionPct", "displayValue": "58"}, {"name": "totalShots", "displayValue": "14"}, {"name": "shotsOnTarget", "displayValue": "6"}, {"name": "wonCorners", "displayValue": "7"}]},
                {"team": {"id": "160"}, "statistics": [{"name": "possessionPct", "displayValue": "42"}, {"name": "totalShots", "displayValue": "7"}, {"name": "shotsOnTarget", "displayValue": "3"}, {"name": "wonCorners", "displayValue": "3"}]},
            ]
        },
        "rosters": [
            {
                "homeAway": "home",
                "roster": [
                    {"starter": True, "jersey": "1", "position": {"abbreviation": "G"}, "athlete": {"id": "1", "displayName": "Thibaut Courtois"}},
                    {"starter": True, "jersey": "7", "position": {"abbreviation": "F"}, "athlete": {"id": "7", "displayName": "Vinícius Júnior"}},
                    {"starter": False, "jersey": "10", "position": {"abbreviation": "M"}, "athlete": {"id": "10", "displayName": "Luka Modrić"}},
                ],
            },
            {
                "homeAway": "away",
                "roster": [
                    {"starter": True, "jersey": "1", "position": {"abbreviation": "G"}, "athlete": {"id": "21", "displayName": "Gregor Kobel"}},
                    {"starter": True, "jersey": "9", "position": {"abbreviation": "F"}, "athlete": {"id": "29", "displayName": "Serhou Guirassy"}},
                ],
            },
        ],
    }
    standings = {
        "86": TeamSeasonStatsInput(matches_played=10, goals_for=24, goals_against=11),
        "160": TeamSeasonStatsInput(matches_played=10, goals_for=19, goals_against=14),
    }
    ext_initial = asyncio.run(parse_espn_summary_payload("704999", sample_summary, standings, PreMatchPrior.offline()))
    assert ext_initial is not None
    assert ext_initial.status == "live"
    assert ext_initial.current_minute == 67.0
    assert ext_initial.state.home_goals == 1 and ext_initial.state.away_goals == 1
    assert ext_initial.lambda_home_pre > ext_initial.lambda_away_pre
    assert len(ext_initial.roster) == 5

    # Verify LiveMatchManager 20-second live poller updates score, minute, and #1 predicted final scoreline!
    mgr = LiveMatchManager()
    mgr._upsert_external_fixture(ext_initial)
    before_summary = mgr.get_match("espn-704999").to_summary()  # type: ignore[union-attr]
    assert before_summary.auto_polling_seconds == 20
    assert before_summary.state.home_goals == 1

    ext_polled = ExternalFixtureData(
        match_id="espn-704999",
        espn_event_id="704999",
        league_slug="uefa.champions",
        league_vi=ext_initial.league_vi,
        league_en=ext_initial.league_en,
        home_team=ext_initial.home_team,
        away_team=ext_initial.away_team,
        home_short=ext_initial.home_short,
        away_short=ext_initial.away_short,
        current_minute=83.0,
        added_time=4,
        status="live",
        lambda_home_pre=ext_initial.lambda_home_pre,
        lambda_away_pre=ext_initial.lambda_away_pre,
        state=MatchStateSnapshot(home_goals=2, away_goals=1, home_reds=0, away_reds=1),
        events=ext_initial.events
        + [
            MatchEvent(id="g3", minute=82.0, type="goal", team="home", player="Vinícius Júnior"),
            MatchEvent(id="rc1", minute=83.0, type="red_card", team="away", player="BVB Defender"),
        ],
        live_stats=ext_initial.live_stats,
        roster=ext_initial.roster,
    )

    class _FakeEspn:
        name = "espn"
        capabilities = ProviderCapabilities(label="ESPN", full_detail=True)
        asked: list[list[str]] = []

        def configured(self) -> bool:
            return True

        async def list_fixtures(self, competitions: object, on: object) -> FixtureListing:
            return FixtureListing([])

        async def refresh(self, ids: list[str]) -> list[ExternalFixtureData]:
            self.asked.append(list(ids))
            return [ext_polled]

    fake = _FakeEspn()
    mgr.feed = LiveFeed([fake])
    polled_n = asyncio.run(mgr.poll_live_external_matches_once())
    assert polled_n == 1 and fake.asked == [["704999"]]

    after_summary = mgr.get_match("espn-704999").to_summary()  # type: ignore[union-attr]
    assert after_summary.current_minute == 83.0
    assert after_summary.state.home_goals == 2 and after_summary.state.away_reds == 1
    assert after_summary.most_likely_score is not None
    assert after_summary.most_likely_score.home_goals >= 2


def test_calibration_shot_logger_swap_simulation_and_catalog_endpoints() -> None:
    from app.engine.competitions import ESPN_SYNC_COMPETITIONS

    assert len(ESPN_SYNC_COMPETITIONS) >= 30

    with TestClient(app) as client:
        # 1. Calibration & Backtest report endpoint (1,940 StatsBomb matches + F1 / ROC-AUC / RPS / ECE)
        cal_resp = client.get("/api/v1/model/calibration")
        assert cal_resp.status_code == 200
        cal = cal_resp.json()
        assert cal["dataset_summary"]["total_matches"] >= 1900
        assert cal["exact_score_top1_prematch_pct"] > 10.0
        assert cal["exact_score_top1_inplay_pct"] > cal["exact_score_top1_prematch_pct"]
        assert cal["goal_mae_inplay"] < cal["goal_mae_prematch"]
        assert cal["macro_f1_overall"] is not None and cal["macro_f1_overall"] > 0.50
        assert cal["macro_roc_auc_overall"] is not None and cal["macro_roc_auc_overall"] > 0.72
        assert cal["rps_overall"] is not None and cal["rps_overall"] < 0.22
        assert cal["calibration_ece"] is not None and cal["calibration_ece"] < 0.10
        assert cal["shot_xg_pr_auc"] is not None and cal["shot_xg_pr_auc"] > 0.18
        assert len(cal["reliability_bins"]) >= 6

        # 2. All StatsBomb competitions & Euro 2024 catalog endpoint (cached locally)
        comp_resp = client.get("/api/v1/statsbomb/competitions")
        assert comp_resp.status_code == 200
        comps = comp_resp.json()
        assert len(comps) >= 5
        assert any(c["competition_id"] == 55 and c["season_id"] == 282 for c in comps)

        cat_resp = client.get("/api/v1/statsbomb/catalog?competition_id=55&season_id=282")
        assert cat_resp.status_code == 200
        cat = cat_resp.json()
        assert len(cat) == 51  # UEFA Euro 2024 has 51 matches
        assert any(item["statsbomb_match_id"] == 3943043 and item["is_bundled"] for item in cat)

        # 2b. OpenFootball Big-5 Club Season Presets
        presets_resp = client.get("/api/v1/team-presets?season=2026-27")
        assert presets_resp.status_code == 200
        presets = presets_resp.json()
        assert len(presets) >= 10
        assert all(p["matches_played"] >= 1 for p in presets[:10])

        # 3. Real Player-for-Player Swap simulation on UCL 2018 Final (Real Madrid vs Liverpool at 60', Gareth Bale on bench!)
        lab_resp = client.get("/api/v1/matches/sb-18245/coach-lab?side=home")
        assert lab_resp.status_code == 200
        lab = lab_resp.json()
        bale = next((p for p in lab["bench_roster"] if "Bale" in p["name"]), lab["bench_roster"][0])
        starter = next((p for p in lab["on_pitch_roster"] if p["position"] != "GK"), lab["on_pitch_roster"][0])

        swap_resp = client.post(
            "/api/v1/matches/sb-18245/simulate-swap",
            json={
                "side": "home",
                "player_out_id": starter["player_id"],
                "player_in_id": bale["player_id"],
                "apply_to_match": False,
            },
        )
        assert swap_resp.status_code == 200
        swap_data = swap_resp.json()
        assert "Bale" in swap_data["sub_in"]["name"]

        # 4. Tap-on-Pitch Geometric Shot Logger on custom match
        custom = client.post(
            "/api/v1/matches/custom",
            json={"home_team": "Arsenal", "away_team": "Chelsea", "initial_minute": 40.0},
        ).json()
        cid = custom["match"]["match_id"]
        sh_resp = client.post(
            f"/api/v1/matches/{cid}/shots",
            json={
                "minute": 42.0,
                "team": "home",
                "player": "Bukayo Saka",
                "x": 92.0,
                "y": 51.0,
                "outcome": "saved",
                "is_header": False,
                "under_pressure": False,
            },
        )
        assert sh_resp.status_code == 200
        assert sh_resp.json()["match"]["live_stats"]["home_shots"] == 1
        assert sh_resp.json()["match"]["live_stats"]["home_shots_10m"] == 1
        assert sh_resp.json()["match"]["live_stats"]["home_xg"] > 0.20


def test_team_name_canonicalization_and_cluster_se() -> None:
    from app.engine.team_names import canonical_club_name
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from fit_and_backtest import clustered_logloss_diff

    # 1. Canonical Big-5 club name normalization across ESPN, OpenFootball, and StatsBomb
    assert canonical_club_name("FC Bayern München") == "Bayern Munich"
    assert canonical_club_name("Manchester United FC") == "Man United"
    assert canonical_club_name("FC Internazionale Milano") == "Inter"
    assert canonical_club_name("Club Atlético de Madrid") == "Ath Madrid"
    assert canonical_club_name("Deportivo") == canonical_club_name("RC Deportivo La Coruña") == "La Coruna"  # ESPN
    assert canonical_club_name("Deportivo Alavés") == "Alaves"
    assert canonical_club_name("Paris Saint-Germain FC") == "Paris SG"

    # 2. Cluster-Robust SE paired Log-Loss difference
    mids = [m for m in range(30) for _ in range(4)]
    y_true = [0] * len(mids)
    probs_good = np.tile(np.array([[0.72, 0.18, 0.10]]), (len(mids), 1))
    probs_base = np.tile(np.array([[0.50, 0.25, 0.25]]), (len(mids), 1))
    # Add small per-match noise so cluster variance > 0
    rng = np.random.default_rng(42)
    probs_good = np.clip(probs_good + rng.normal(0.0, 0.02, probs_good.shape), 0.02, 0.96)
    probs_good /= probs_good.sum(axis=1, keepdims=True)
    cl = clustered_logloss_diff(mids, y_true, probs_good, probs_base)
    assert cl["n_matches"] == 30
    assert cl["n_rows"] == 120
    assert cl["diff"] > 0.20
    assert cl["n_sd"] > 5.0


def test_rolling_10m_shots_momentum_monotonicity() -> None:
    from app.engine.bayesian_live_stats import compute_bayesian_lambda_multipliers

    base_stats = LiveTacticalStats(
        home_xg=0.90,
        away_xg=0.90,
        home_shots=8,
        away_shots=8,
        home_sot=3,
        away_sot=3,
        home_possession=50.0,
        away_possession=50.0,
        home_shots_10m=0,
        away_shots_10m=0,
    )
    surge_home_stats = base_stats.model_copy(update={"home_shots_10m": 5, "away_shots_10m": 0})
    m_h0, m_a0, _ = compute_bayesian_lambda_multipliers(1.45, 1.30, 60.0, base_stats)
    m_h1, m_a1, _ = compute_bayesian_lambda_multipliers(1.45, 1.30, 60.0, surge_home_stats)
    assert m_h1 > m_h0
    assert m_a1 < m_a0


def test_v32_stoppage_curve_and_late_counter_attack_game_state() -> None:
    from app.engine import inplay_model

    # 1. At 85' with 4' stoppage time, empirical remaining fraction should sit cleanly near ~10.8% (matching 85'-90'+)
    rem_85_4 = inplay_model.remaining_share(85.0, total_minutes=90, added_time=4)
    assert 0.095 <= rem_85_4 <= 0.125
    # Zero added_time still collapses strictly to 0.0 at 90'
    assert inplay_model.remaining_share(90.0, total_minutes=90, added_time=0) == pytest.approx(0.0, abs=1e-9)
    # Stoppage time strictly increases remaining mass at 85'
    assert inplay_model.remaining_share(85.0, 90, 5) > inplay_model.remaining_share(85.0, 90, 0)

    # 2. Game-state factors are exactly the fitted effects: exp(early) before 65', a linear blend to exp(late) at 90'
    def game_state(home_goals: int, away_goals: int, minute: float) -> tuple[float, float]:
        r = inplay_model.rates(inplay_model.fitted(), 1.0, 1.0, minute, home_goals, away_goals, 0, 0)
        return float(r.home / r.phi), float(r.away / r.phi)

    gs = get_fitted_params().game_state_params
    lead_early, trail_early = game_state(1, 0, minute=40.0)
    assert lead_early == pytest.approx(math.exp(gs.lead1_early), rel=1e-9)
    assert trail_early == pytest.approx(math.exp(gs.trail1_base), rel=1e-9)
    lead_85, trail_85 = game_state(1, 0, minute=85.0)
    share = (85.0 - 65.0) / 25.0
    assert lead_85 == pytest.approx(math.exp(gs.lead1_early * (1 - share) + gs.lead1_counter_late * share), rel=1e-9)
    assert trail_85 == pytest.approx(math.exp(gs.trail1_base + gs.trail1_late * share), rel=1e-9)
    assert game_state(0, 1, minute=85.0) == pytest.approx((trail_85, lead_85), rel=1e-12)  # side-symmetric
    assert game_state(2, 2, minute=85.0) == pytest.approx((1.0, 1.0), rel=1e-12)


def test_v32_decayed_xg_box_shots_field_tilt_and_espn_fallback() -> None:
    from app.engine.bayesian_live_stats import compute_bayesian_lambda_multipliers

    base = LiveTacticalStats(
        home_xg=0.80,
        away_xg=0.80,
        home_shots=7,
        away_shots=7,
        home_sot=3,
        away_sot=3,
        home_possession=50.0,
        away_possession=50.0,
    )
    # ESPN fallback (home_field_tilt_15m=None, decayed xG/box=0) stays strictly neutral
    espn_fallback = base.model_copy(update={"home_field_tilt_15m": None})
    m_h0, m_a0, _ = compute_bayesian_lambda_multipliers(1.40, 1.40, 55.0, espn_fallback)
    assert m_h0 == pytest.approx(m_a0, abs=1e-4)

    # Recent pressure (5m/15m decayed xG, box shots, field tilt) tilts the two rates by the fitted momentum weights:
    # home x exp(tilt), away x exp(-tilt), tilt = sum w_i tanh(diff_i / sd_i). The weights are fitted (plan 07 item 3:
    # on the final score), so the direction is the data's, not assumed here.
    surge_home = base.model_copy(
        update={
            "home_xg_5m_decay": 0.65,
            "away_xg_5m_decay": 0.05,
            "home_xg_15m_decay": 0.95,
            "away_xg_15m_decay": 0.15,
            "home_box_shots_15m": 4,
            "away_box_shots_15m": 0,
            "home_field_tilt_15m": 0.78,
        }
    )
    m_h1, m_a1, _ = compute_bayesian_lambda_multipliers(1.40, 1.40, 55.0, surge_home)
    p = inplay_model.fitted()
    tilt = float(inplay_model._momentum_tilt(momentum_diffs(surge_home), p.momentum_weights, p.momentum_scales))
    # with equal xG the posterior is lam (1 + kappa xG m / lam) / (1 + kappa e): each side moves with its own m
    assert np.sign(m_h1 - m_h0) == np.sign(tilt) == -np.sign(m_a1 - m_a0)
    assert m_h1 != pytest.approx(m_h0, abs=1e-3)


def test_v32_time_bucketed_temperature_scaling_invariants() -> None:
    import dataclasses

    from app.engine import inplay_model
    from app.engine.score_matrix import aggregate_match_probabilities

    params = dataclasses.replace(inplay_model.fitted(), rho=-0.05)
    raw = inplay_model.scenario_matrix(dataclasses.replace(params, temperatures=(1.0, 1.0, 1.0)), 1.1, 0.85, 2, 1, 1.0, 15.0)
    scaled = inplay_model.scenario_matrix(params, 1.1, 0.85, 2, 1, 1.0, 15.0)
    assert abs(inplay_model.temperature_at(15.0) - 1.0) > 1e-4  # the fitted 0'-30' temperature actually rescales

    # Feasibility mask & exact normalization preserved
    assert np.all(scaled[:2, :] == 0.0)
    assert np.all(scaled[:, :1] == 0.0)
    assert float(scaled.sum()) == pytest.approx(1.0, abs=1e-9)
    # Top-1 scoreline order preserved
    assert int(np.argmax(scaled)) == int(np.argmax(raw))
    # Triangle sums match H/D/A strictly
    probs = aggregate_match_probabilities(scaled)
    assert float(np.tril(scaled, k=-1).sum()) == pytest.approx(probs.home_win, abs=1e-5)
    assert float(np.trace(scaled)) == pytest.approx(probs.draw, abs=1e-5)
    assert float(np.triu(scaled, k=1).sum()) == pytest.approx(probs.away_win, abs=1e-5)


def test_v32_var_state_rollback_api_and_espn_auto_detection() -> None:
    from app.services.live_feed_ingestor import live_match_manager

    with TestClient(app) as client:
        # Create a clean custom match to test lossless VAR state rollback
        created = client.post(
            "/api/v1/matches/custom",
            json={
                "home_team": "VAR Test Home",
                "away_team": "VAR Test Away",
                "lambda_home_pre": 1.60,
                "lambda_away_pre": 1.25,
                "initial_minute": 62.0,
                "home_goals": 1,
                "away_goals": 0,
                "added_time": 4,
            },
        )
        assert created.status_code == 200
        before = created.json()
        mid = before["match"]["match_id"]
        assert before["match"]["var_rollback_depth"] == 0

        # Empty rollback stack returns 409
        empty_rb = client.post(f"/api/v1/matches/{mid}/var-rollback", json={"reason": "No event"})
        assert empty_rb.status_code == 409

        # Log a live goal -> score becomes 2-0, xG increases, rollback depth becomes 1
        after_goal = client.post(
            f"/api/v1/matches/{mid}/events",
            json={"minute": 64.0, "type": "goal", "team": "home", "player": "Striker"},
        )
        assert after_goal.status_code == 200
        g_data = after_goal.json()
        assert g_data["match"]["state"]["home_goals"] == 2
        # a manually logged goal adds no invented shot / xG (only real shot data moves xG)
        assert g_data["match"]["live_stats"]["home_xg"] == pytest.approx(before["match"]["live_stats"]["home_xg"])
        assert g_data["match"]["var_rollback_depth"] == 1

        # Trigger VAR rollback -> restores exact pre-goal score, xG, shots & sets audit notice
        rolled = client.post(
            f"/api/v1/matches/{mid}/var-rollback",
            json={"reason": "Offside confirmed by VAR"},
        )
        assert rolled.status_code == 200
        r_data = rolled.json()
        assert r_data["match"]["state"]["home_goals"] == 1
        assert r_data["match"]["live_stats"]["home_xg"] == pytest.approx(
            before["match"]["live_stats"]["home_xg"], abs=1e-6
        )
        assert r_data["match"]["var_rollback_depth"] == 0
        assert r_data["match"]["var_rollback_count"] == 1
        assert "VAR" in r_data["match"]["last_var_notice_vi"]
        assert "Offside" in r_data["match"]["last_var_notice_en"]

    # Also verify automatic ESPN VAR overturn detection when score decreases between polls
    ext_goal = ExternalFixtureData(
        match_id="espn-var-unit-test",
        espn_event_id="999999",
        league_vi="Test League",
        league_en="Test League",
        home_team="Alpha FC",
        away_team="Beta FC",
        home_short="ALP",
        away_short="BET",
        lambda_home_pre=1.50,
        lambda_away_pre=1.20,
        current_minute=71.0,
        total_minutes=90,
        added_time=4,
        status="live",
        state=MatchStateSnapshot(home_goals=2, away_goals=1, home_reds=0, away_reds=0),
        live_stats=LiveTacticalStats(home_shots=10, away_shots=6),
    )
    live_match_manager._upsert_external_fixture(ext_goal)
    ext_overturned = ExternalFixtureData(
        **{
            **ext_goal.__dict__,
            "current_minute": 73.0,
            "state": MatchStateSnapshot(home_goals=1, away_goals=1, home_reds=0, away_reds=0),
        }
    )
    refreshed = live_match_manager._upsert_external_fixture(ext_overturned)
    assert refreshed.var_rollback_count == 1
    assert "VAR" in refreshed.last_var_notice_vi
    assert "1–1" in refreshed.last_var_notice_en
    live_match_manager._matches.pop("espn-var-unit-test", None)


def test_strict_zero_betting_source_code_audit() -> None:
    """Guarantee zero betting/gambling/bookmaker terminology across backend/app."""
    app_root = Path(__file__).resolve().parents[1] / "app"
    banned_pattern = re.compile(
        r"\b(bookmaker|bookie|kelly_criterion|paper_trad|wager|betting|gambling|asian_handicap|over_under_line|stake_size|bankroll)\b",
        re.IGNORECASE,
    )
    for py_file in app_root.rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        hit = banned_pattern.search(content)
        assert hit is None, f"Found banned betting keyword '{hit.group(0)}' in {py_file}"


@pytest.mark.parametrize(
    ("status", "clock", "extra_time"),
    [
        ({"period": 2}, "90'+8'", False),  # a long second-half stoppage is still regulation
        ({"period": 3}, "95'", True),
        ({"period": 5}, "120'", True),  # shootout
        ({}, "90'+7'", False),  # no period: the clock's notation decides
        ({}, "105'", True),
        ({}, "67'", False),
        # a finished match's summary has no period and no clock: its status name tells
        ({"type": {"name": "STATUS_FINAL_AET", "state": "post"}}, "", True),
        ({"type": {"name": "STATUS_FINAL_PEN", "state": "post"}}, "", True),
        ({"type": {"name": "STATUS_FULL_TIME", "state": "post"}}, "", False),
    ],
)
def test_espn_extra_time_is_read_from_the_feed(status: dict, clock: str, extra_time: bool) -> None:
    assert _espn_went_to_extra_time(status, clock) is extra_time


def test_espn_extra_time_is_read_from_key_event_periods() -> None:
    assert _espn_went_to_extra_time({}, "", max_event_period=4) is True
    assert _espn_went_to_extra_time({}, "", max_event_period=2) is False


def test_trajectory_accepts_zero_rate_and_rejects_invalid_ones() -> None:
    zero = TrajectoryEngine(lambda_home_pre=0.0, lambda_away_pre=1.2).query(minute=0.0, home_goals=0, away_goals=0)
    assert zero.probabilities.home_win == pytest.approx(0.0, abs=1e-9)  # no floor: a zero rate stays zero
    for bad in (-0.1, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            TrajectoryEngine(lambda_home_pre=bad, lambda_away_pre=1.2)
