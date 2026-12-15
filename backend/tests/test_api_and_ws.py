"""End-to-end integration tests for FastAPI v3 REST endpoints, Real StatsBomb Matches, WebSockets & Custom Season Priors."""

from fastapi.testclient import TestClient

from app.main import app


def test_health_and_real_statsbomb_matches_endpoints() -> None:
    with TestClient(app) as client:
        assert client.get("/").json()["docs"] == "/docs"  # the hosted URL opened in a browser
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        h_data = health.json()
        assert h_data["status"] == "ok"
        assert h_data["version"] == "3.0.0"
        assert h_data["engine_query_latency_ms"] < 15.0
        assert h_data["active_matches"] >= 5

        matches_resp = client.get("/api/v1/matches")
        assert matches_resp.status_code == 200
        matches = matches_resp.json()
        ids = {m["match_id"] for m in matches}
        assert "sb-3943043" in ids  # Euro 2024 Final: Spain vs England
        assert "sb-3942226" in ids  # Euro 2024 QF: Spain vs Germany
        assert "sb-3869685" in ids  # WC 2022 Final: Argentina vs France
        assert "sb-2302764" in ids  # UCL 2005 Final: AC Milan vs Liverpool
        assert "sb-18245" in ids    # UCL 2018 Final: Real Madrid vs Liverpool

        # Every match summary must expose explicit #1 Most Likely Score & Projected Final Goals
        euro_final = next(m for m in matches if m["match_id"] == "sb-3943043")
        assert euro_final["most_likely_score"] is not None
        assert euro_final["projected_final_goals"] is not None

        state_resp = client.get("/api/v1/matches/sb-3943043/state")
        assert state_resp.status_code == 200
        st_data = state_resp.json()
        assert len(st_data["current_query"]["score_matrix_11x11"]) == 11
        sp = st_data["current_query"]["scoreline_prediction"]
        assert sp is not None
        assert len(sp["score_grid_6x6"]) == 6
        assert len(sp["top_5_scores"]) == 5
        assert len(st_data["ribbon"]) >= 60
        assert len(st_data["markers"]) >= 1


def test_custom_match_strength_conversion_events_and_what_if() -> None:
    with TestClient(app) as client:
        # 1. Convert Empirical Season Stats (MP, GF, GA) into pre-match xG & #1 Scoreline
        strength_resp = client.post(
            "/api/v1/strength/convert",
            json={
                "home_season_stats": {"matches_played": 28, "goals_for": 66, "goals_against": 24},
                "away_season_stats": {"matches_played": 28, "goals_for": 42, "goals_against": 39},
            },
        )
        assert strength_resp.status_code == 200
        strength_data = strength_resp.json()
        assert strength_data["lambda_home_pre"] > strength_data["lambda_away_pre"]
        assert strength_data["most_likely_score"] is not None

        # 2. Create custom match using Empirical Season Stats + CSV Squad Roster
        create_resp = client.post(
            "/api/v1/matches/custom",
            json={
                "home_team": "Real Madrid",
                "away_team": "Bayern Munich",
                "home_season_stats": {"matches_played": 30, "goals_for": 71, "goals_against": 26},
                "away_season_stats": {"matches_played": 30, "goals_for": 68, "goals_against": 33},
                "initial_minute": 55.0,
                "home_goals": 1,
                "away_goals": 0,
                "added_time": 4,
                "roster_csv": "home,Vinicius Junior,FW,true,0.52,0.34,0.84\nhome,Brahim Diaz,FW,false\naway,Harry Kane,FW,true,0.68,0.22,0.90",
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

        # 4. Run What-If query in Vietnamese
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
        # WC 2022 Final Argentina vs France starts at 78.0' (2-0) before Mbappe's 80' & 81' brace
        with client.websocket_connect("/ws/matches/sb-3869685") as ws:
            initial = ws.receive_json()
            assert initial["match"]["match_id"] == "sb-3869685"
            assert initial["match"]["state"]["home_goals"] == 2
            assert initial["match"]["state"]["away_goals"] == 0

            ws.send_json({"action": "seek", "minute": 85.0})
            updated = ws.receive_json()
            assert updated["match"]["current_minute"] == 85.0
            # By minute 85 in WC 2022 Final, France have equalized 2-2!
            assert updated["match"]["state"]["away_goals"] == 2

            ws.send_json({"action": "reset"})
            reset_msg = ws.receive_json()
            assert reset_msg["match"]["current_minute"] == 78.0


def test_sync_competitions_come_from_the_competition_table() -> None:
    from app.engine.competitions import DEFAULT_SYNC_SLUGS, ESPN_SYNC_COMPETITIONS

    with TestClient(app) as client:
        rows = client.get("/api/v1/live-feed/competitions").json()
    assert [r["slug"] for r in rows] == [c.slug for c in ESPN_SYNC_COMPETITIONS]  # every synced competition, in order
    assert {r["slug"] for r in rows if r["default_selected"]} == set(DEFAULT_SYNC_SLUGS)
    assert all(r["group"] for r in rows) and not any(r["name_en"].endswith("ESPN") or r["name_vi"].endswith("ESPN") for r in rows)
    by_slug = {r["slug"]: r for r in rows}
    assert by_slug["uefa.euro"]["group"] == "intl" and by_slug["uefa.champions"]["group"] == "cups_global"


def test_unhandled_errors_answer_json() -> None:
    """The frontend reads a reply without JSON as 'no backend' (a proxy with nothing behind it), so a crash must not
    answer plain text."""
    from app.main import create_app

    crashing = create_app()

    @crashing.get("/api/v1/boom")
    async def boom() -> None:
        raise RuntimeError("boom")

    res = TestClient(crashing, raise_server_exceptions=False).get("/api/v1/boom")  # no `with`: lifespan not started
    assert res.status_code == 500 and res.headers["content-type"].startswith("application/json")
    assert res.json() == {"detail": "Internal Server Error"}
