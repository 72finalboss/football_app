"""Integration tests for Chained What-If, Markets, Analytics, Bayesian Stats, Knockout, Portfolio, and Alerts."""

from fastapi.testclient import TestClient

from app.main import app


def test_markets_analytics_bayesian_update_and_knockout_endpoints() -> None:
    with TestClient(app) as client:
        # 1. Verify 2-leg UCL Knockout match is seeded with radar & knockout metadata
        matches = client.get("/api/v1/matches").json()
        ko_match = next(m for m in matches if m["match_id"] == "replay-ucl-knockout-2leg")
        assert ko_match["knockout"]["enabled"] is True
        assert ko_match["knockout"]["is_two_leg"] is True
        assert "radar" in ko_match

        # 2. Fetch Derived Markets (+EV, Asian Handicap, Goal Timing, Knockout)
        mkt_resp = client.get("/api/v1/matches/replay-ucl-knockout-2leg/markets?kelly_fraction=0.25")
        assert mkt_resp.status_code == 200
        mkts = mkt_resp.json()
        assert len(mkts["main_markets"]) >= 8
        assert len(mkts["asian_handicaps"]) >= 8
        assert len(mkts["knockout_markets"]) == 4
        assert mkts["goal_timing"]["next_10m"] > 0.1

        # 3. Fetch Tactical Analytics (Shot-Map, Momentum Wave, Bayesian Summary, Player WPA)
        ana_resp = client.get("/api/v1/matches/replay-ucl-knockout-2leg/analytics")
        assert ana_resp.status_code == 200
        ana = ana_resp.json()
        assert len(ana["momentum_wave"]) >= 70
        assert len(ana["shots"]) >= 7
        assert ana["mvp"] is not None
        assert ana["knockout"]["extra_time_prob"] > 0.35

        # 4. Update live Bayesian tactical stats & verify probability reacts upward for Home
        before_state = client.get("/api/v1/matches/live-epl-clash/state").json()
        p_home_before = before_state["current_query"]["probabilities"]["home_win"]
        upd = client.post(
            "/api/v1/matches/live-epl-clash/stats",
            json={
                "home_xg": 3.4,
                "away_xg": 0.15,
                "home_shots": 22,
                "away_shots": 2,
                "home_sot": 11,
                "away_sot": 0,
                "home_big_chances": 6,
                "away_big_chances": 0,
                "home_possession": 72.0,
                "away_possession": 28.0,
                "home_dangerous_attacks": 85,
                "away_dangerous_attacks": 15,
                "home_corners": 10,
                "away_corners": 1,
            },
        )
        assert upd.status_code == 200
        after_state = upd.json()
        assert after_state["current_query"]["bayesian_multiplier_home"] > 1.15
        assert after_state["current_query"]["probabilities"]["home_win"] >= p_home_before

        # Reset live-epl-clash stats cleanly
        client.post("/api/v1/matches/live-epl-clash/control", json={"action": "reset"})


def test_chained_what_if_waterfall_portfolio_brier_and_alerts() -> None:
    with TestClient(app) as client:
        # 1. Execute 3-step Chained What-If waterfall
        chain_resp = client.post(
            "/api/v1/matches/replay-asean-finale/what-if/chain",
            json={
                "lang": "vi",
                "steps": [
                    {"minute": 70, "event_type": "away_goal"},
                    {"minute": 76, "event_type": "home_red"},
                    {"minute": 85, "event_type": "hold"},
                ],
            },
        )
        assert chain_resp.status_code == 200
        ch = chain_resp.json()
        assert len(ch["steps"]) == 3
        assert ch["steps"][0]["score_after"] == "2–2"
        assert ch["steps"][1]["reds_after"] == "1–0"
        assert ch["cumulative_deltas"]["home_win"] < -0.45
        assert len(ch["ghost_ribbon"]) >= 12

        # 2. Place Paper Trade, settle it, verify P&L + Brier Score, and clean up
        trade_resp = client.post(
            "/api/v1/portfolio/trades",
            json={
                "match_id": "replay-asean-finale",
                "match_label": "Việt Nam vs Thái Lan",
                "market_key": "1x2_home",
                "selection_label": "Việt Nam thắng (1)",
                "entry_minute": 66.0,
                "model_prob": 0.74,
                "user_prob": 0.80,
                "taken_odds": 1.50,
                "stake": 50.0,
            },
        )
        assert trade_resp.status_code == 200
        trade_id = trade_resp.json()["id"]

        settled = client.post(
            f"/api/v1/portfolio/trades/{trade_id}/settle",
            json={"outcome": "won"},
        )
        assert settled.status_code == 200
        assert settled.json()["pnl"] == 25.0

        port = client.get("/api/v1/portfolio").json()
        assert port["total_trades"] >= 1
        assert port["model_brier_score"] is not None
        assert port["user_brier_score"] is not None

        del_trade = client.delete(f"/api/v1/portfolio/trades/{trade_id}")
        assert del_trade.status_code == 200

        # 3. Create Smart Threshold Alert that immediately evaluates against live state
        alert_resp = client.post(
            "/api/v1/alerts",
            json={
                "match_id": "replay-asean-finale",
                "metric": "home_win_prob",
                "operator": "gt",
                "threshold": 0.50,
                "note": "Vietnam strong lead",
            },
        )
        assert alert_resp.status_code == 200
        al = alert_resp.json()
        assert al["triggered"] is True
        assert al["current_value"] is not None

        del_alert = client.delete(f"/api/v1/alerts/{al['id']}")
        assert del_alert.status_code == 200
