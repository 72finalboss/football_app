"""The server's matches are shared by every viewer, so no client changes them: no route does it, the WebSocket only
pushes, and `GET /matches/{id}/seed` gives a device the data for its own copy."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.analytics_schema import MatchSeed
from app.schemas.match_schema import LiveTacticalStats, MatchEvent, MatchStateSnapshot
from app.services.live_feed_ingestor import LiveMatchManager, live_match_manager
from app.services.managed_match import ManagedMatch

REPLAY = "sb-3869685"  # WC 2022 final, from 78' (2-0)
FEED = "espn-read-only-test"

def _feed_match() -> ManagedMatch:
    return ManagedMatch(
        match_id=FEED,
        mode="external",
        league_vi="Giải",
        league_en="League",
        home_team="Rivertown",
        away_team="Hillford",
        home_short="RIV",
        away_short="HIL",
        lambda_home_pre=1.5,
        lambda_away_pre=1.1,
        current_minute=67.0,
        initial_minute=60.0,
        status="live",
        telemetry_source="espn",
        feed_note_vi="không có xG",
        feed_note_en="no xG",
        all_scripted_events=[MatchEvent(id="f1", minute=23.0, type="goal", team="home", player="X")],
        manual_state_override=MatchStateSnapshot(home_goals=1),
        manual_stats_override=LiveTacticalStats(home_shots=9, away_shots=4),
        stats_history=[(45.0, LiveTacticalStats(home_shots=5)), (67.0, LiveTacticalStats(home_shots=9, away_shots=4))],
    )


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> Any:
    matches = LiveMatchManager().matches
    matches.add(_feed_match())
    monkeypatch.setattr(live_match_manager, "matches", matches)
    with TestClient(app) as c:
        yield c


def test_no_route_changes_a_match() -> None:
    """Every route that is not a GET, by name: a new one that changes a match must not slip in."""
    routes = {f"{m.upper()} {path}" for path, ops in app.openapi()["paths"].items() for m in ops if m != "get"}
    assert routes == {
        "POST /api/v1/matches/sync-external",  # reads ESPN again
        "POST /api/v1/matches/import-espn",  # follows one ESPN match
        "POST /api/v1/matches/{match_id}/simulate-swap",  # a preview: applying it is refused, see below
        "POST /api/v1/strength/convert",  # a calculation
    }


def test_a_swap_is_previewed_but_never_applied(client: TestClient) -> None:
    lab = client.get(f"/api/v1/matches/{REPLAY}/coach-lab?side=home").json()
    out = next(p for p in lab["on_pitch_roster"] if p["position"] != "GK")
    inn = next(p for p in lab["bench_roster"] if p["position"] != "GK")
    req = {"side": "home", "player_out_id": out["player_id"], "player_in_id": inn["player_id"]}
    assert client.post(f"/api/v1/matches/{REPLAY}/simulate-swap", json=req).status_code == 200
    before = live_match_manager.matches.get(REPLAY)
    assert before is not None
    subs = len(before.substitutions)
    applied = client.post(f"/api/v1/matches/{REPLAY}/simulate-swap", json={**req, "apply_to_match": True})
    assert applied.status_code == 403
    assert len(before.substitutions) == subs
    assert (before.manual_rate_mult_home, before.manual_rate_mult_away) == (1.0, 1.0)


def test_a_replay_seed_is_the_whole_match_and_cacheable(client: TestClient) -> None:
    res = client.get(f"/api/v1/matches/{REPLAY}/seed")
    assert res.status_code == 200
    assert res.headers["cache-control"] == "public, max-age=86400"
    seed = MatchSeed.model_validate(res.json())
    m = live_match_manager.matches.get(REPLAY)
    assert m is not None
    assert seed.summary.match_id == REPLAY
    assert seed.current_minute == m.current_minute == 78.0
    # the match's own length and stoppage (the summary shows what is known at 78')
    assert (seed.total_minutes, seed.added_time) == (m.total_minutes, m.added_time)
    assert len(seed.all_events) == len(m.all_scripted_events) > len(client.get(f"/api/v1/matches/{REPLAY}/state").json()["events"])
    assert len(seed.shots) == len(m.all_scripted_shots)
    assert len(seed.roster) == len(m.base_roster) > 0
    assert seed.shootout_takers and seed.minute_telemetry and seed.substitutions


def test_a_feed_seed_is_a_snapshot_of_now(client: TestClient) -> None:
    res = client.get(f"/api/v1/matches/{FEED}/seed")
    assert res.status_code == 200
    assert res.headers["cache-control"] == "no-store"
    seed = MatchSeed.model_validate(res.json())
    assert seed.summary.feed_note_en == "no xG"
    assert seed.summary.feed_stale_seconds is None
    assert [p.minute for p in seed.stats_history] == [45.0, 67.0]
    assert seed.manual_state_override == MatchStateSnapshot(home_goals=1)
    assert client.get("/api/v1/matches/nope/seed").status_code == 404


def test_nothing_ticks_on_the_server(client: TestClient) -> None:
    assert not hasattr(live_match_manager, "_tick_loop")
    assert live_match_manager.matches.get(REPLAY) is not None
    assert all(not hasattr(live_match_manager, name) for name in (
        "control_match", "add_live_event", "add_pitch_shot", "rollback_var_event", "update_live_stats",
        "update_knockout_config", "update_match_roster", "create_custom_match", "restore_custom_matches_from_db",
    ))
