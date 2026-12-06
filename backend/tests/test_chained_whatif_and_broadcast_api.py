"""Integration tests for Coach Lab, Broadcast Desk, Chained What-If, Smart Alerts & strict zero-betting API verification."""

from fastapi.testclient import TestClient

from app.main import app


def test_coach_lab_broadcast_desk_and_analytics_endpoints() -> None:
    with TestClient(app) as client:
        # 1. Analytics endpoint with Pitch Zones, Finishing & Goal Threat
        an = client.get("/api/v1/matches/replay-ucl-knockout-2leg/analytics")
        assert an.status_code == 200
        an_data = an.json()
        assert len(an_data["pitch_zones"]) == 4
        assert an_data["goal_threat"]["next_10m"] > 0.0
        assert an_data["knockout"]["enabled"] is True
        assert an_data["mvp"] is not None

        # 2. Coach's Tactical Decision Lab (both home & away focus)
        coach_h = client.get("/api/v1/matches/replay-ucl-knockout-2leg/coach-lab?side=home")
        assert coach_h.status_code == 200
        ch_data = coach_h.json()
        assert len(ch_data["postures"]) == 4
        assert sum(1 for p in ch_data["postures"] if p["is_recommended"]) == 1
        assert len(ch_data["substitutions"]) == 5
        assert len(ch_data["pivot_curve"]) >= 2

        coach_a = client.get("/api/v1/matches/replay-ucl-knockout-2leg/coach-lab?side=away")
        assert coach_a.status_code == 200
        assert coach_a.json()["focus_side"] == "away"

        # 3. Broadcast & Caster Desk
        desk = client.get("/api/v1/matches/replay-ucl-knockout-2leg/broadcast-desk")
        assert desk.status_code == 200
        d_data = desk.json()
        assert len(d_data["talking_points"]) >= 5
        assert d_data["next_goal_swing"]["home_goal_swing_pct"] > 0.0
        assert "Báo Cáo" in d_data["briefing_markdown_vi"]
        assert "Briefing" in d_data["briefing_markdown_en"]


def test_chained_what_if_and_coach_alerts_lifecycle() -> None:
    with TestClient(app) as client:
        # 1. 2-step Chained What-If
        chain_resp = client.post(
            "/api/v1/matches/replay-ucl-knockout-2leg/what-if/chain",
            json={
                "lang": "vi",
                "steps": [
                    {"minute": 77, "event_type": "away_goal"},
                    {"minute": 84, "event_type": "home_red"},
                ],
            },
        )
        assert chain_resp.status_code == 200
        chain = chain_resp.json()
        assert len(chain["steps"]) == 2
        assert chain["cumulative_deltas"]["away_win"] > 0.30
        assert 0.0 < chain["joint_hold_likelihood"] <= 1.0
        assert len(chain["ghost_ribbon"]) >= 10

        # 2. Pure Coach/Caster Threshold Alert (home_concede_10m)
        al_create = client.post(
            "/api/v1/alerts",
            json={
                "match_id": "replay-ucl-knockout-2leg",
                "metric": "goal_next_10m",
                "operator": "gt",
                "threshold": 0.15,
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
        assert client.get("/api/v1/matches/live-epl-clash/markets").status_code == 404
        assert client.post("/api/v1/odds/convert", json={}).status_code == 404
