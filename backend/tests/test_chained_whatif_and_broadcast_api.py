"""Integration tests for Coach Lab, Real Roster Swaps, Broadcast Desk, Chained What-If, Alerts & Zero-Betting Verification."""

from fastapi.testclient import TestClient

from app.engine.calibration_loader import get_calibrated_params
from app.main import app


def test_coach_lab_broadcast_desk_and_analytics_endpoints() -> None:
    with TestClient(app) as client:
        # 1. Analytics endpoint on real StatsBomb Euro 2024 Final (Spain vs England)
        an = client.get("/api/v1/matches/sb-3943043/analytics")
        assert an.status_code == 200
        an_data = an.json()
        assert len(an_data["pitch_zones"]) == 4
        assert an_data["goal_threat"]["next_10m"] > 0.0
        assert an_data["knockout"]["enabled"] is True
        assert an_data["knockout"]["shootout_detail"] is not None
        assert len(an_data["knockout"]["shootout_detail"]["home_takers"]) == 5
        assert len(an_data["roster"]) >= 22
        assert an_data["mvp"] is not None

        # 2. Coach's Tactical Decision Lab with Real Starter -> Bench Player Swaps
        coach_h = client.get("/api/v1/matches/sb-3943043/coach-lab?side=home")
        assert coach_h.status_code == 200
        ch_data = coach_h.json()
        assert {p["posture"] for p in ch_data["postures"]} == set(get_calibrated_params()["formation_postures"])
        assert sum(1 for p in ch_data["postures"] if p["is_recommended"]) == 1
        assert len(ch_data["substitutions"]) == 5
        assert len(ch_data["player_swaps"]) == 5
        assert len(ch_data["on_pitch_roster"]) >= 10
        assert len(ch_data["bench_roster"]) >= 5
        assert len(ch_data["pivot_curve"]) >= 2

        coach_a = client.get("/api/v1/matches/sb-3943043/coach-lab?side=away")
        assert coach_a.status_code == 200
        assert coach_a.json()["focus_side"] == "away"

        # 3. Broadcast & Caster Desk (including Exact Scoreline Forecast talking point)
        desk = client.get("/api/v1/matches/sb-3943043/broadcast-desk")
        assert desk.status_code == 200
        d_data = desk.json()
        assert len(d_data["talking_points"]) >= 6
        assert any(tp["category"] == "scoreline" for tp in d_data["talking_points"])
        assert d_data["next_goal_swing"]["home_goal_swing_pct"] > 0.0
        assert "Báo Cáo" in d_data["briefing_markdown_vi"]
        assert "Briefing" in d_data["briefing_markdown_en"]


def test_chained_what_if_and_coach_alerts_lifecycle() -> None:
    with TestClient(app) as client:
        # 1. 2-step Chained What-If on Spain vs England (1-0 at 70')
        chain_resp = client.post(
            "/api/v1/matches/sb-3943043/what-if/chain",
            json={
                "lang": "vi",
                "steps": [
                    {"minute": 75, "event_type": "away_goal"},
                    {"minute": 83, "event_type": "home_red"},
                ],
            },
        )
        assert chain_resp.status_code == 200
        chain = chain_resp.json()
        assert len(chain["steps"]) == 2
        assert chain["cumulative_deltas"]["away_win"] > 0.10
        assert chain["cumulative_deltas"]["home_win"] < -0.50
        assert 0.0 < chain["joint_hold_likelihood"] <= 1.0
        assert len(chain["ghost_ribbon"]) >= 10

        # 2. Pure Coach/Caster Threshold Alert (goal_next_10m)
        al_create = client.post(
            "/api/v1/alerts",
            json={
                "match_id": "sb-3943043",
                "metric": "goal_next_10m",
                "operator": "gt",
                "threshold": 0.10,
                "note": "High 10m goal threat cue for broadcaster",
            },
        )
        assert al_create.status_code == 200
        al_id = al_create.json()["id"]
        assert al_create.json()["triggered"] is True

        # Clean up alert
        del_resp = client.delete(f"/api/v1/alerts/{al_id}")
        assert del_resp.status_code == 200


def test_no_betting_endpoints_exist() -> None:
    """Strictly verify all legacy betting/odds/markets/portfolio routes are removed."""
    with TestClient(app) as client:
        assert client.get("/api/v1/portfolio").status_code == 404
        assert client.get("/api/v1/matches/sb-3943043/markets").status_code == 404
        assert client.post("/api/v1/odds/convert", json={}).status_code == 404
