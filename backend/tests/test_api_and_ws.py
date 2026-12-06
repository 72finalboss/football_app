"""End-to-end integration tests for FastAPI REST endpoints, WebSockets, Cache, and DB."""

from fastapi.testclient import TestClient

from app.main import app


def test_health_and_curated_matches_endpoints() -> None:
    with TestClient(app) as client:
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        h_data = health.json()
        assert h_data["status"] == "ok"
        assert h_data["engine_query_latency_ms"] < 10.0
        assert h_data["active_matches"] >= 4

        matches_resp = client.get("/api/v1/matches")
        assert matches_resp.status_code == 200
        matches = matches_resp.json()
        ids = {m["match_id"] for m in matches}
        assert "live-epl-clash" in ids
        assert "replay-redcard-siege" in ids
        assert "replay-asean-finale" in ids
        assert "replay-istanbul-comeback" in ids

        state_resp = client.get("/api/v1/matches/live-epl-clash/state")
        assert state_resp.status_code == 200
        st_data = state_resp.json()
        assert len(st_data["current_query"]["score_matrix_11x11"]) == 11
        assert len(st_data["ribbon"]) >= 60
        assert len(st_data["markers"]) >= 1


def test_custom_match_strength_conversion_events_and_what_if() -> None:
    with TestClient(app) as client:
        # 1. Convert Attack & Defense ratings (1-100) into pre-match xG
        strength_resp = client.post(
            "/api/v1/strength/convert",
            json={"home_attack": 86, "home_defense": 82, "away_attack": 78, "away_defense": 76},
        )
        assert strength_resp.status_code == 200
        strength_data = strength_resp.json()
        assert strength_data["lambda_home_pre"] > strength_data["lambda_away_pre"]

        # 2. Create custom match using Attack & Defense ratings
        create_resp = client.post(
            "/api/v1/matches/custom",
            json={
                "home_team": "Real Madrid",
                "away_team": "Bayern Munich",
                "home_attack": 88,
                "home_defense": 82,
                "away_attack": 85,
                "away_defense": 79,
                "initial_minute": 55.0,
                "home_goals": 1,
                "away_goals": 0,
                "added_time": 4,
            },
        )
        assert create_resp.status_code == 200
        created = create_resp.json()
        custom_id = created["match"]["match_id"]
        assert created["match"]["state"]["home_goals"] == 1
        p_before = created["match"]["probabilities"]["home_win"]

        # 3. Log live away equalizer at minute 64
        ev_resp = client.post(
            f"/api/v1/matches/{custom_id}/events",
            json={"minute": 64.0, "type": "goal", "team": "away", "player": "Harry Kane"},
        )
        assert ev_resp.status_code == 200
        after_ev = ev_resp.json()
        assert after_ev["match"]["state"]["away_goals"] == 1
        assert after_ev["match"]["probabilities"]["home_win"] < p_before

        # 4. Run What-If query in Vietnamese & English
        wi_vi = client.post(
            f"/api/v1/matches/{custom_id}/what-if",
            json={
                "question": "Nếu Real Madrid nâng tỉ số lên 2-1 ở phút 75 thì sao?",
                "lang": "vi",
            },
        )
        assert wi_vi.status_code == 200
        wi_data = wi_vi.json()
        assert wi_data["counterfactual"]["state"]["home_goals"] == 2
        assert wi_data["deltas"]["home_win"] > 0.25
        assert "Real Madrid" in wi_data["answer_vi"]

        # 5. Scrub historical query endpoint
        q_resp = client.get(f"/api/v1/matches/{custom_id}/query?minute=30")
        assert q_resp.status_code == 200
        assert q_resp.json()["minute"] == 30.0


def test_websocket_live_stream_and_playback_controls() -> None:
    with TestClient(app) as client:
        with client.websocket_connect("/ws/matches/replay-redcard-siege") as ws:
            initial = ws.receive_json()
            assert initial["match"]["match_id"] == "replay-redcard-siege"

            ws.send_json({"action": "seek", "minute": 78.0})
            updated = ws.receive_json()
            assert updated["match"]["current_minute"] == 78.0
            # By minute 78 in replay-redcard-siege, PSG have turned 1-0 into 1-2
            assert updated["match"]["state"]["away_goals"] == 2

            ws.send_json({"action": "reset"})
            reset_msg = ws.receive_json()
            assert reset_msg["match"]["current_minute"] == 60.0
