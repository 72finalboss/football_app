"""Prospective ledger: predictions only before kick-off, append-only storage, 90' results, forward-in-time scoring."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.analytics_schema import ProspectiveScorecardResponse
from app.services import prospective_ledger as pl
from app.services.db_service import DatabaseService, ProspectiveInplayRecord, ProspectivePredictionRecord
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


def _db(url: str) -> DatabaseService:
    """The ledger on an empty database (`empty_db_url`: SQLite, or Postgres when TEST_POSTGRES_URL is set)."""
    db = DatabaseService()
    asyncio.run(db.init(url))
    assert db.health_status()["connected"]
    assert db.health_status()["dialect"] == ("postgresql" if os.environ.get("TEST_POSTGRES_URL") else "sqlite")
    return db


def test_ledger_storage_is_append_only_and_rejects_late_predictions(empty_db_url: str) -> None:
    db = _db(empty_db_url)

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


def test_sweep_logs_upcoming_fixtures_then_their_results(empty_db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    db = _db(empty_db_url)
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
    assert first == {"fixtures": 2, "predictions_added": 1, "inplay_added": 0, "results_added": 0}
    assert second["results_added"] == 1
    assert [p["event_id"] for p in pairs] == ["701"] and pairs[0]["outcome"] == 1
    assert pl.score_prospective_pairs(pairs)["n_matches"] == 1


# ------------------------------------------------------------------ in-play predictions of live fixtures


def _view(minute: float = 47.3, total: int = 90, goals: tuple[int, int] = (1, 0), p: tuple[float, float, float] = (0.6, 0.25, 0.15)) -> pl.InplayView:
    return pl.InplayView(
        minute=minute, total_minutes=total, added_time=0, home_goals=goals[0], away_goals=goals[1], home_reds=0,
        away_reds=0, p_home=p[0], p_draw=p[1], p_away=p[2], lambda_home=1.6, lambda_away=1.1,
        prior_source="club_elo_glm", live_stats_used=True,
    )


def test_inplay_rows_in_regulation_time_and_its_stoppage_of_a_live_fixture() -> None:
    now = KICKOFF + timedelta(minutes=50)
    live = _fx(state="in", name="STATUS_SECOND_HALF", score=("1", "0"))
    row = pl.build_inplay_row(live, now, _view())
    assert row is not None and row["minute_bucket"] == 9 and (row["home_goals"], row["away_goals"]) == (1, 0)
    assert (row["p_home"], row["p_draw"], row["p_away"]) == (0.6, 0.25, 0.15)
    # the baseline: the same state and clock with league-average rates (leading 1-0 after 47' is a home favourite)
    assert row["base_p_home"] > row["base_p_away"] and sum((row["base_p_home"], row["base_p_draw"], row["base_p_away"])) == pytest.approx(1.0, abs=1e-4)
    assert pl.build_inplay_row(_fx(), now, _view()) is None  # not in play
    assert pl.build_inplay_row(_fx(state="post", name="STATUS_FULL_TIME"), now, _view()) is None
    assert pl.build_inplay_row(live, now, _view(minute=95.0, total=120)) is None  # extra time: a different target
    assert pl.build_inplay_row(live, now, _view(minute=0.0))["minute_bucket"] == 0  # type: ignore[index]
    assert pl.build_inplay_row(live, now, _view(minute=89.9))["minute_bucket"] == 17  # type: ignore[index]
    # the second half's stoppage is one "90+" bucket: the minutes where a result could be shown as settled too early
    for minute in (90.0, 94.0, 104.5):
        assert pl.build_inplay_row(live, now, _view(minute=minute))["minute_bucket"] == pl.STOPPAGE_BUCKET  # type: ignore[index]
    assert pl.inplay_bucket_label(pl.STOPPAGE_BUCKET) == "90+" and pl.inplay_bucket_label(17) == "85-90"
    assert [pl.report_group_label(m) for m in (0.0, 14.9, 47.3, 89.99, 90.0, 104.5)] == [
        "0-15", "0-15", "45-60", "75-90", "90+", "90+"
    ]


def test_inplay_storage_one_row_per_bucket_and_none_after_the_result(empty_db_url: str) -> None:
    db = _db(empty_db_url)
    live = _fx(state="in", name="STATUS_SECOND_HALF", score=("1", "0"))

    async def scenario() -> tuple[list[dict[str, Any]], int]:
        r1 = pl.build_inplay_row(live, KICKOFF + timedelta(minutes=50), _view(minute=47.3))
        assert r1 is not None and await db.add_prospective_inplay(r1)
        assert not await db.add_prospective_inplay({**r1, "minute": 49.0, "p_home": 0.9})  # same bucket: first kept
        r2 = pl.build_inplay_row(live, KICKOFF + timedelta(minutes=80), _view(minute=77.0, p=(0.8, 0.15, 0.05)))
        assert r2 is not None and await db.add_prospective_inplay(r2)
        res = pl.build_result_row(_fx(state="post", name="STATUS_FULL_TIME", score=("1", "1")), KICKOFF + timedelta(hours=2))
        assert res is not None and await db.record_prospective_result(res)
        r3 = pl.build_inplay_row(live, KICKOFF + timedelta(hours=3), _view(minute=85.0))
        assert r3 is not None and not await db.add_prospective_inplay(r3)  # the result exists: refused
        # a row that somehow got stored after the result (clock bug / manual insert) is ignored when pairing
        assert db._session_factory is not None
        async with db._session_factory() as session:
            session.add(ProspectiveInplayRecord(**{**r3, "minute_bucket": 12, "predicted_at": KICKOFF + timedelta(hours=3)}))
            await session.commit()
        return await db.load_prospective_inplay_pairs(), await db.count_prospective_inplay_rows()

    pairs, n_rows = asyncio.run(scenario())
    asyncio.run(db.close())
    assert n_rows == 3 and sorted(p["minute_bucket"] for p in pairs) == [9, 15]
    assert all(p["outcome"] == 1 for p in pairs)


def test_inplay_scorecard_clusters_the_standard_error_by_match() -> None:
    t0 = KICKOFF + timedelta(minutes=30)
    t_res = KICKOFF + timedelta(hours=2)

    def pair(eid: str, bucket: int, probs: tuple[float, float, float], outcome: int) -> dict[str, Any]:
        return {"event_id": eid, "minute": bucket * 15 + 5.0, "minute_bucket": bucket, "predicted_at": t0,
                "result_recorded_at": t_res, "probs": probs, "base_probs": (0.4, 0.3, 0.3), "outcome": outcome,
                "model_version": "3.4.0"}

    # rows of the old 15-minute buckets: the scorecard groups by the stored minute, so they read the same
    pairs = [pair("a", 1, (0.7, 0.2, 0.1), 0), pair("a", 4, (0.9, 0.08, 0.02), 0), pair("b", 1, (0.3, 0.4, 0.3), 2)]
    card = pl.score_inplay_pairs(pairs)
    assert card is not None and card["n_predictions"] == 3 and card["n_matches"] == 2
    assert set(card["by_minute"]) == {"15-30", "60-75"} and card["by_minute"]["15-30"]["n_matches"] == 2
    with_stoppage = pl.score_inplay_pairs([*pairs, {**pair("a", 6, (0.97, 0.03, 0.0), 0), "minute": 93.0}])
    assert with_stoppage is not None and list(with_stoppage["by_minute"])[-1] == "90+"
    gains = {"a": [], "b": []}  # type: dict[str, list[float]]
    for p in pairs:
        gains[p["event_id"]].append(pl._brier(p["base_probs"], p["outcome"]) - pl._brier(p["probs"], p["outcome"]))
    per_match = [sum(g) / len(g) for g in gains.values()]
    m = sum(per_match) / 2
    se = (sum((x - m) ** 2 for x in per_match) / 1 / 2) ** 0.5
    assert card["brier_gain_se"] == pytest.approx(round(se, 4))
    assert pl.score_inplay_pairs([{**pairs[0], "predicted_at": t_res}]) is None
    ledger = {"database_connected": True, "prediction_rows": 0, "inplay_rows": 3, "result_rows": 2}
    typed = ProspectiveScorecardResponse.model_validate({"n_matches": 0, "inplay": card, "ledger": ledger})
    assert typed.inplay is not None and typed.inplay.by_minute["60-75"].n_predictions == 1


def test_sweep_logs_the_apps_inplay_prediction_of_live_fixtures(empty_db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    db = _db(empty_db_url)
    monkeypatch.setattr(pl, "db_service", db)
    phase = {"events": [_event(state="in", name="STATUS_FIRST_HALF", score=("0", "0"))]}
    views = {"minute": 20.0}
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/scoreboard"):
            return httpx.Response(200, text=json.dumps(phase))
        return httpx.Response(404)

    async def evaluate(event_id: str) -> pl.InplayView | None:
        asked.append(event_id)
        return _view(minute=views["minute"], goals=(0, 0), p=(0.45, 0.3, 0.25))

    async def scenario() -> tuple[list[dict[str, int]], dict[str, Any] | None]:
        out = []
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            ledger = pl.ProspectiveLedger(prior=PreMatchPrior.offline(), evaluate_live=evaluate)
            out.append(await ledger.sweep_once(client=client, now=KICKOFF + timedelta(minutes=21), slugs=["ksa.1"]))
            views["minute"] = 24.0  # same 20-25 bucket: not logged again
            out.append(await ledger.sweep_once(client=client, now=KICKOFF + timedelta(minutes=27), slugs=["ksa.1"]))
            views["minute"] = 64.0
            out.append(await ledger.sweep_once(client=client, now=KICKOFF + timedelta(minutes=80), slugs=["ksa.1"]))
            phase["events"] = [_event(state="post", name="STATUS_FULL_TIME", score=("2", "0"))]
            out.append(await ledger.sweep_once(client=client, now=KICKOFF + timedelta(hours=3), slugs=["ksa.1"]))
        return out, pl.score_inplay_pairs(await db.load_prospective_inplay_pairs())

    counts, card = asyncio.run(scenario())
    asyncio.run(db.close())
    assert [c["inplay_added"] for c in counts] == [1, 0, 1, 0] and counts[-1]["results_added"] == 1
    assert asked == ["701", "701", "701"]  # only fixtures in play are evaluated
    assert card is not None and card["n_matches"] == 1 and set(card["by_minute"]) == {"15-30", "60-75"}


def test_live_evaluation_is_the_lobbys_own_and_registers_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.schemas.match_schema import LiveTacticalStats, MatchEvent, MatchStateSnapshot, PreMatchPriorInfo
    from app.services.live_feed import ExternalFixtureData
    from app.services.live_feed_ingestor import LiveMatchManager, live_match_manager

    def ext(status: str = "live") -> ExternalFixtureData:
        return ExternalFixtureData(
            match_id="espn-701", league_vi="Saudi Pro League · ESPN", league_en="Saudi Pro League · ESPN",
            home_team="Hilal", away_team="Nassr", home_short="HIL", away_short="NAS", current_minute=63.0,
            added_time=0, status=status,  # type: ignore[arg-type]
            state=MatchStateSnapshot(home_goals=1, away_goals=0, home_reds=0, away_reds=1),
            espn_event_id="701", league_slug="ksa.1", lambda_home_pre=1.7, lambda_away_pre=1.2,
            prior=PreMatchPriorInfo(source="club_elo_glm"),
            events=[MatchEvent(id="g1", minute=20, type="goal", team="home"), MatchEvent(id="r1", minute=40, type="red_card", team="away")],
            live_stats=LiveTacticalStats(home_xg=1.4, away_xg=0.5, home_shots=11, away_shots=4),
        )

    async def fake_import(event_id: str) -> ExternalFixtureData:
        assert event_id == "701"
        return ext(status_now["s"])

    status_now = {"s": "live"}
    monkeypatch.setattr(live_match_manager.feed, "import_espn", fake_import)
    before = {s.match_id for s in live_match_manager.list_summaries()}
    view = asyncio.run(pl.evaluate_live_espn_event("701"))
    assert {s.match_id for s in live_match_manager.list_summaries()} == before  # nothing registered in the lobby

    lobby = LiveMatchManager()._upsert_external_fixture(ext())  # what the app shows for the same fixture
    q = lobby.snapshot().query
    assert view is not None and view.minute == 63.0 and view.total_minutes == 90
    assert (view.home_goals, view.away_goals, view.home_reds, view.away_reds) == (1, 0, 0, 1)
    assert (view.p_home, view.p_draw, view.p_away) == (q.probabilities.home_win, q.probabilities.draw, q.probabilities.away_win)
    assert view.prior_source == "club_elo_glm" and view.live_stats_used and view.lambda_home == 1.7
    status_now["s"] = "ft"
    assert asyncio.run(pl.evaluate_live_espn_event("701")) is None  # finished: nothing to log in play


def test_the_poller_logs_every_followed_match_once_per_5_minute_bucket(
    empty_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.config import get_settings
    from app.services.live_feed import ExternalFixtureData, LiveFeed, ProviderCapabilities
    from app.services.live_feed.provider import FixtureListing
    from app.services.live_feed_ingestor import LiveMatchManager

    db = _db(empty_db_url)
    monkeypatch.setattr(pl, "db_service", db)
    monkeypatch.setattr(get_settings(), "enable_prospective_ledger", True)
    ledger = pl.ProspectiveLedger(prior=PreMatchPrior.offline())
    monkeypatch.setattr(pl, "prospective_ledger", ledger)

    def fixture(provider: str, mid: str, minute: float, score: tuple[int, int], slug: str = "ksa.1") -> ExternalFixtureData:
        from app.schemas.match_schema import MatchStateSnapshot

        return ExternalFixtureData(
            match_id=f"{provider}-{mid}", league_vi="L", league_en="L", home_team="Hilal", away_team="Nassr",
            home_short="HIL", away_short="NAS", current_minute=minute, added_time=4, status="live",
            state=MatchStateSnapshot(home_goals=score[0], away_goals=score[1]), lambda_home_pre=1.4,
            lambda_away_pre=1.1, provider=provider, provider_match_id=mid, league_slug=slug, kickoff=KICKOFF,
            espn_event_id=mid if provider == "espn" else None, events_known=provider == "espn",
        )

    class Feed:
        def __init__(self, name: str, full: bool) -> None:
            self.name, self.capabilities = name, ProviderCapabilities(name, full, frozenset({"ksa.1"}))
            self.now: list[ExternalFixtureData] = []

        def configured(self) -> bool:
            return True

        async def list_fixtures(self, competitions: Any, on: Any) -> FixtureListing:
            return FixtureListing([])

        async def refresh(self, ids: Any) -> list[ExternalFixtureData]:
            return [f for f in self.now if f.provider_match_id in ids]

    espn, fd = Feed("espn", True), Feed("football-data.org", False)
    mgr = LiveMatchManager()
    mgr.feed = LiveFeed([espn, fd])
    mgr._upsert_external_fixture(fixture("espn", "701", 0.5, (0, 0)))
    mgr._upsert_external_fixture(fixture("football-data.org", "9", 0.5, (0, 0)))  # no ESPN id: no result to score it
    mgr._upsert_external_fixture(fixture("espn", "702", 0.5, (0, 0), "nor.1"))  # imported: the sweep never reads nor.1

    async def polls() -> list[int]:
        added = []
        for minute, score in ((1.0, (0, 0)), (3.5, (0, 0)), (6.0, (1, 0)), (9.9, (1, 0)), (47.0, (1, 0)),
                              (91.0, (1, 0)), (95.5, (1, 1))):
            espn.now = [fixture("espn", "701", minute, score), fixture("espn", "702", minute, score, "nor.1")]
            fd.now = [fixture("football-data.org", "9", minute, score)]
            before = ledger.poller_rows_added
            await mgr.poll_live_external_matches_once()
            added.append(ledger.poller_rows_added - before)
        return added

    added = asyncio.run(polls())
    minutes = asyncio.run(db.prospective_inplay_minutes())
    asyncio.run(db.close())
    assert added == [1, 0, 1, 0, 1, 1, 0]
    assert sorted(m for _, m in minutes) == [1.0, 6.0, 47.0, 91.0] and {e for e, _ in minutes} == {"701"}
    coverage = pl.inplay_coverage(m for _, m in minutes)
    assert len(coverage) == 19 and (coverage["0-5"], coverage["5-10"], coverage["45-50"], coverage["90+"]) == (1, 1, 1, 1)
    assert coverage["10-15"] == 0  # a gap shows
