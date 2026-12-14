"""Prospective ledger: predictions only before kick-off, append-only storage, 90' results, forward-in-time scoring."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.analytics_schema import ProspectiveScorecardResponse
from app.services import prospective_ledger as pl
from app.services.db_service import DatabaseService, ProspectivePredictionRecord
from app.services.prematch_prior import PreMatchPrior

KICKOFF = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)
FALLBACK = PreMatchPrior.offline().fallback("ksa.1")


def _event(
    eid: str = "701",
    state: str = "pre",
    name: str = "STATUS_SCHEDULED",
    score: tuple[str, str] = ("0", "0"),
    linescores: tuple[list[int], list[int]] | None = None,
    kickoff: datetime = KICKOFF,
) -> dict[str, Any]:
    def _comp(side: str, tid: str, team: str, sc: str, ls: list[int] | None) -> dict[str, Any]:
        c: dict[str, Any] = {"homeAway": side, "score": sc, "team": {"id": tid, "displayName": team, "shortDisplayName": team}}
        if ls is not None:
            c["linescores"] = [{"value": v} for v in ls]
        return c

    return {
        "id": eid,
        "date": kickoff.strftime("%Y-%m-%dT%H:%MZ"),
        "competitions": [
            {
                "date": kickoff.strftime("%Y-%m-%dT%H:%MZ"),
                "neutralSite": False,
                "status": {"type": {"state": state, "name": name}},
                "competitors": [
                    _comp("home", "1", "Hilal", score[0], linescores[0] if linescores else None),
                    _comp("away", "2", "Nassr", score[1], linescores[1] if linescores else None),
                ],
            }
        ],
    }


def _fx(**kw: Any) -> pl.ScoreboardFixture:
    return pl.parse_scoreboard_events("ksa.1", {"events": [_event(**kw)]})[0]


def test_scoreboard_parsing_and_kickoff_time() -> None:
    fx = _fx()
    assert fx.kickoff_utc == KICKOFF and fx.state == "pre" and fx.home_name == "Hilal"
    assert pl.parse_espn_kickoff("2024-06-14T19:00Z") == datetime(2024, 6, 14, 19, 0, tzinfo=UTC)
    assert pl.parse_espn_kickoff("2024-06-14") is None  # no time of day -> cannot prove "before kick-off"
    assert pl.parse_scoreboard_events("ksa.1", {"events": [{"id": "9", "competitions": [{}]}]}) == []


def test_regulation_result_handles_extra_time_and_non_final_states() -> None:
    assert pl.regulation_result(_fx(state="post", name="STATUS_FULL_TIME", score=("2", "1"))) == (2, 1, 0)
    assert pl.regulation_result(_fx(state="post", name="STATUS_FINAL", score=("1", "1"))) == (1, 1, 1)
    # extra time: final score includes ET, so the 90' result needs per-period linescores
    aet = _fx(state="post", name="STATUS_FINAL_AET", score=("2", "1"), linescores=([0, 1, 1, 0], [1, 0, 0, 0]))
    assert pl.regulation_result(aet) == (1, 1, 1)
    assert pl.regulation_result(_fx(state="post", name="STATUS_FINAL_PEN", score=("1", "1"))) is None
    assert pl.regulation_result(_fx(state="post", name="STATUS_POSTPONED")) is None
    assert pl.regulation_result(_fx(state="in", name="STATUS_SECOND_HALF", score=("3", "0"))) is None


def test_prediction_rows_only_before_kickoff() -> None:
    fx = _fx()
    row = pl.build_prediction_row(fx, KICKOFF - timedelta(minutes=1), FALLBACK)
    assert row is not None
    assert sum((row["p_home"], row["p_draw"], row["p_away"])) == pytest.approx(1.0, abs=1e-3)
    assert row["prior_source"] == "fallback" and row["predicted_at"] < row["kickoff_utc"]
    assert pl.build_prediction_row(fx, KICKOFF, FALLBACK) is None
    assert pl.build_prediction_row(fx, KICKOFF + timedelta(minutes=5), FALLBACK) is None
    assert pl.build_prediction_row(_fx(state="in"), KICKOFF - timedelta(hours=1), FALLBACK) is None


def _db(tmp_path: Path) -> DatabaseService:
    db = DatabaseService()
    asyncio.run(db.init(f"sqlite+aiosqlite:///{(tmp_path / 'ledger.db').as_posix()}"))
    assert db.health_status()["connected"]
    return db


def test_ledger_storage_is_append_only_and_rejects_late_predictions(tmp_path: Path) -> None:
    db = _db(tmp_path)

    async def scenario() -> list[dict[str, Any]]:
        fx = _fx()
        early = pl.build_prediction_row(fx, KICKOFF - timedelta(days=1), FALLBACK)
        assert early is not None
        assert await db.add_prospective_prediction(early)
        assert not await db.add_prospective_prediction({**early, "predicted_at": KICKOFF - timedelta(hours=5)})  # unchanged
        later = {**early, "predicted_at": KICKOFF - timedelta(hours=1), "lambda_home": 2.0, "p_home": 0.6, "p_draw": 0.25, "p_away": 0.15}
        assert await db.add_prospective_prediction(later)
        assert not await db.add_prospective_prediction({**later, "predicted_at": KICKOFF, "lambda_home": 3.0})
        # a row that somehow got stored after kick-off (clock bug / manual insert) is ignored when scoring
        assert db._session_factory is not None
        async with db._session_factory() as session:
            session.add(ProspectivePredictionRecord(**{**later, "predicted_at": KICKOFF + timedelta(minutes=30), "p_home": 0.99, "p_draw": 0.005, "p_away": 0.005}))
            await session.commit()

        res = pl.build_result_row(_fx(state="post", name="STATUS_FULL_TIME", score=("2", "0")), KICKOFF + timedelta(hours=2))
        assert res is not None and await db.record_prospective_result(res)
        flipped = pl.build_result_row(_fx(state="post", name="STATUS_FULL_TIME", score=("0", "2")), KICKOFF + timedelta(hours=3))
        assert flipped is not None and not await db.record_prospective_result(flipped)  # first final result is kept
        return await db.load_prospective_pairs()

    pairs = asyncio.run(scenario())
    asyncio.run(db.close())
    assert len(pairs) == 1
    assert pairs[0]["probs"] == (0.6, 0.25, 0.15)  # the last prediction made BEFORE kick-off
    assert pairs[0]["outcome"] == 0


def test_scorecard_math() -> None:
    t0 = KICKOFF - timedelta(hours=1)
    pairs = [
        {"probs": (0.5, 0.3, 0.2), "base_probs": (0.45, 0.27, 0.28), "outcome": o, "prior_source": src,
         "model_version": "3.4.0", "kickoff_utc": KICKOFF, "predicted_at": t0}
        for o, src in ((0, "club_elo_glm"), (2, "club_elo_glm"), (1, "fallback"))
    ]
    card = pl.score_prospective_pairs(pairs)
    brier = ((0.25 + 0.09 + 0.04) + (0.25 + 0.09 + 0.64) + (0.25 + 0.49 + 0.04)) / 3
    assert card["n_matches"] == 3 and card["brier"] == pytest.approx(round(brier, 4))
    assert card["by_prior_source"]["club_elo_glm"]["n_matches"] == 2
    assert pl.score_prospective_pairs([{**pairs[0], "predicted_at": KICKOFF}]) == {"n_matches": 0}

    # the API's response model takes both the empty card and a full one
    ledger = {"database_connected": False, "prediction_rows": 3, "result_rows": 3, "last_sweep_counts": {}}
    typed = ProspectiveScorecardResponse.model_validate({**card, "ledger": ledger})
    assert typed.by_prior_source["fallback"].n_matches == 1 and typed.brier == card["brier"]
    assert typed.first_kickoff_utc == KICKOFF and typed.model_versions == ["3.4.0"]
    empty = ProspectiveScorecardResponse.model_validate({"n_matches": 0, "ledger": ledger})
    assert empty.brier is None and empty.by_prior_source == {}


def test_scorecard_endpoint_answers_without_a_ledger() -> None:
    with TestClient(app) as client:
        resp = client.get("/api/v1/model/prospective-scorecard")
    assert resp.status_code == 200
    body = resp.json()
    assert body["n_matches"] >= 0 and set(body["ledger"]) >= {"database_connected", "prediction_rows", "result_rows"}


def test_sweep_logs_upcoming_fixtures_then_their_results(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = _db(tmp_path)
    monkeypatch.setattr(pl, "db_service", db)
    late_kickoff = KICKOFF - timedelta(hours=3)  # ESPN still says 'pre' but kick-off time has passed: never logged
    phase = {"events": [_event(), _event(eid="702", kickoff=late_kickoff)]}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/scoreboard"):
            return httpx.Response(200, text=json.dumps(phase))
        return httpx.Response(404)

    async def scenario() -> tuple[dict[str, int], dict[str, int], list[dict[str, Any]]]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            ledger = pl.ProspectiveLedger(prior=PreMatchPrior.offline())
            first = await ledger.sweep_once(client=client, now=KICKOFF - timedelta(hours=2), slugs=["ksa.1"])
            phase["events"] = [_event(state="post", name="STATUS_FULL_TIME", score=("1", "1"))]
            second = await ledger.sweep_once(client=client, now=KICKOFF + timedelta(hours=3), slugs=["ksa.1"])
            return first, second, await db.load_prospective_pairs()

    first, second, pairs = asyncio.run(scenario())
    asyncio.run(db.close())
    assert first == {"fixtures": 2, "predictions_added": 1, "results_added": 0}
    assert second["results_added"] == 1
    assert [p["event_id"] for p in pairs] == ["701"] and pairs[0]["outcome"] == 1
    assert pl.score_prospective_pairs(pairs)["n_matches"] == 1
