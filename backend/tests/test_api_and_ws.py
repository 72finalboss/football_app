"""End-to-end integration tests for FastAPI v3 REST endpoints, Real StatsBomb Matches, WebSockets & Custom Season Priors."""

from fastapi.testclient import TestClient

from app.main import app
from app.services.db_service import Base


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


def test_strength_conversion_and_what_if_on_a_server_match() -> None:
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

        # 2. Custom matches are made on the device now: the server says so (410), and lists none
        gone = client.post("/api/v1/matches/custom", json={"home_team": "Real Madrid", "away_team": "Bayern Munich"})
        assert gone.status_code == 410
        assert gone.json()["detail"].startswith("custom_match_on_device")
        assert all(m["mode"] != "custom" for m in client.get("/api/v1/matches").json())

        # 3. What-If in Vietnamese on a replay (the route stays for other clients; the app runs it on the device)
        wi_vi = client.post(
            "/api/v1/matches/sb-3869685/what-if",
            json={"question": "Nếu Argentina nâng tỉ số lên 3-0 ở phút 79 thì sao?", "lang": "vi"},
        )
        assert wi_vi.status_code == 200
        wi_data = wi_vi.json()
        assert wi_data["counterfactual"]["state"]["home_goals"] == 3
        assert wi_data["deltas"]["home_win"] > 0
        assert "Argentina" in wi_data["answer_vi"]

        # 4. Scrub historical query endpoint
        q_resp = client.get("/api/v1/matches/sb-3869685/query?minute=30")
        assert q_resp.status_code == 200
        assert q_resp.json()["minute"] == 30.0


def test_a_what_if_question_is_short_and_not_saved() -> None:
    with TestClient(app) as client:
        url = "/api/v1/matches/sb-3869685/what-if"
        assert client.post(url, json={"question": "What if France score? ".ljust(500, "x")}).status_code == 200
        assert client.post(url, json={"question": "x" * 501}).status_code == 422
    # nobody read the saved questions, and anyone could fill the database with them
    assert "what_if_logs" not in Base.metadata.tables


def test_websocket_streams_a_match_and_ignores_playback_commands() -> None:
    with TestClient(app) as client:
        # WC 2022 Final Argentina vs France starts at 78.0' (2-0) before Mbappe's 80' & 81' brace
        with client.websocket_connect("/ws/matches/sb-3869685") as ws:
            initial = ws.receive_json()
            assert initial["match"]["match_id"] == "sb-3869685"
            assert initial["match"]["current_minute"] == 78.0
            assert initial["match"]["state"]["home_goals"] == 2

            # playback runs on each viewer's device: a seek from an old app changes nothing for anyone
            ws.send_json({"action": "seek", "minute": 85.0})
            ws.send_json({"action": "play", "speed": 10})
            ws.send_json({"action": "ping"})
            assert ws.receive_json() == {"type": "pong"}  # nothing was pushed for the seek / play
        state = client.get("/api/v1/matches/sb-3869685/state").json()
        assert state["match"]["current_minute"] == 78.0
        assert state["match"]["status"] == "paused"
        assert state["match"]["state"]["away_goals"] == 0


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
