"""What a device imports stays with that device: a StatsBomb match is built for it (bounded, parsed off the event loop)
and never joins the server's matches; an ESPN match it imports or finds with its own sync filter is followed privately
(off the shared list, kept for a while, at most `PRIVATE_FOLLOWS_KEPT`), and never joins the prospective ledger.
Alert rules are kept on the device (410 here)."""

from __future__ import annotations

import asyncio
import gzip
import json
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

import app.services.live_feed_ingestor as ingestor
import app.services.statsbomb_ingestor as sb
from app.main import app
from app.schemas.analytics_schema import MatchSeed
from app.schemas.match_schema import ExternalSyncRequest, MatchStateSnapshot
from app.services.live_feed.espn import EspnProvider
from app.services.live_feed.fixture import ExternalFixtureData
from app.services.live_feed_ingestor import PRIVATE_FOLLOWS_KEPT, LiveMatchManager, live_match_manager
from app.services.match_list import managed_from_external

RAW = json.loads(gzip.decompress((Path(__file__).parent / "fixtures" / "statsbomb_events_3942226.json.gz").read_bytes()))
SB_ID, COMP, SEASON = 900_000_001, 9999, 1  # not bundled, no known competition: every file comes from the stubs below
KICKOFF = datetime(2026, 12, 19, 15, 0, tzinfo=UTC)


def _lineups() -> list[dict[str, Any]]:
    teams: dict[str, dict[str, Any]] = {}
    for e in RAW["events"]:
        if "player" in e:
            teams.setdefault(e["team"]["name"], {})[e["player"]["name"]] = None
    return [
        {
            "team_name": team,
            "lineup": [
                {"player_id": i, "player_name": name, "jersey_number": i % 99, "positions": [{"position": "Center Forward"}]}
                for i, name in enumerate(players, start=1)
            ],
        }
        for team, players in teams.items()
    ]


@pytest.fixture()
def statsbomb_files(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """StatsBomb Open Data served from the test fixture; counts the event files read."""
    reads = {"events": 0}
    meta = {
        "match_id": SB_ID, "match_date": "2024-07-05", "competition_stage": {"name": "Quarter-finals"},
        "home_team": {"home_team_name": RAW["home_team"]}, "away_team": {"away_team_name": RAW["away_team"]},
        "home_score": 2, "away_score": 1,
    }

    async def fake_json(rel_path: str, ttl_seconds: int = 3600) -> Any:
        return [] if rel_path == "competitions.json" else [meta]

    async def fake_bytes(rel_path: str) -> bytes:
        if rel_path.startswith("events/"):
            reads["events"] += 1
            return json.dumps(RAW["events"]).encode()
        return json.dumps(_lineups()).encode()

    monkeypatch.setattr(sb, "_fetch_sb_json_async", fake_json)
    monkeypatch.setattr(sb, "_fetch_sb_bytes", fake_bytes)
    live_match_manager._sb_seeds.clear()
    return reads


def test_a_statsbomb_match_is_built_for_the_device_and_never_listed(statsbomb_files: dict[str, int]) -> None:
    with TestClient(app) as client:
        before = {m["match_id"] for m in client.get("/api/v1/matches").json()}
        url = f"/api/v1/statsbomb/seed?statsbomb_match_id={SB_ID}&competition_id={COMP}&season_id={SEASON}"
        res = client.get(url)
        assert res.status_code == 200, res.text
        assert res.headers["cache-control"] == "public, max-age=86400"
        seed = MatchSeed.model_validate(res.json())
        assert seed.summary.match_id == f"sb-{SB_ID}"
        assert (seed.summary.home_team, seed.summary.away_team) == (RAW["home_team"], RAW["away_team"])
        assert seed.summary.mode == "replay" and seed.current_minute == 65.0
        assert seed.all_events and seed.shots and seed.roster and seed.minute_telemetry
        # never on the server: not listed, no state, no seed by match id
        assert {m["match_id"] for m in client.get("/api/v1/matches").json()} == before
        assert client.get(f"/api/v1/matches/sb-{SB_ID}/state").status_code == 404
        # built once: the next device gets the kept copy
        assert client.get(url).content == res.content
        assert statsbomb_files["events"] == 1
        # the old import route is gone
        old = client.post("/api/v1/statsbomb/import", json={"statsbomb_match_id": SB_ID})
        assert old.status_code == 410
        assert old.json()["detail"].startswith("statsbomb_import_on_device")


def test_a_missing_statsbomb_match_is_404_and_a_huge_file_413(monkeypatch: pytest.MonkeyPatch) -> None:
    async def missing(rel_path: str, ttl_seconds: int = 3600) -> Any:
        req = httpx.Request("GET", f"{sb.SB_RAW_BASE}/{rel_path}")
        raise httpx.HTTPStatusError("404", request=req, response=httpx.Response(404, request=req))

    async def huge(rel_path: str) -> bytes:
        raise sb.StatsBombFileTooLargeError(rel_path)

    live_match_manager._sb_seeds.clear()
    with TestClient(app) as client:
        monkeypatch.setattr(sb, "_fetch_sb_json_async", missing)
        assert client.get(f"/api/v1/statsbomb/seed?statsbomb_match_id={SB_ID}").status_code == 404

        async def listing(rel_path: str, ttl_seconds: int = 3600) -> Any:
            return []

        monkeypatch.setattr(sb, "_fetch_sb_json_async", listing)
        monkeypatch.setattr(sb, "_fetch_sb_bytes", huge)
        assert client.get(f"/api/v1/statsbomb/seed?statsbomb_match_id={SB_ID}").status_code == 413


def test_an_oversized_download_is_cut_off(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sb, "LOCAL_SB_CACHE", tmp_path)
    monkeypatch.setattr(sb, "MAX_SB_FILE_BYTES", 1000)
    (tmp_path / "events").mkdir()
    (tmp_path / "events" / "1.json").write_bytes(b"[" + b"0," * 600 + b"0]")
    with pytest.raises(sb.StatsBombFileTooLargeError):
        asyncio.run(sb._fetch_sb_bytes("events/1.json"))
    (tmp_path / "events" / "2.json").write_bytes(b"[1]")
    assert asyncio.run(sb._fetch_sb_bytes("events/2.json")) == b"[1]"


async def test_one_build_at_a_time_and_the_server_keeps_answering(
    statsbomb_files: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """While a slow parse runs in its worker thread, the event loop never stalls and answers at once; a second import
    waits its turn and is told to come back (503, Retry-After) once it has waited too long."""
    parse = sb._parse_match_files

    def slow_parse(*args: Any) -> Any:
        end = time.perf_counter() + 1.5  # CPU-bound, holding the GIL between switches like a real parse
        while time.perf_counter() < end:
            sum(i * i for i in range(2000))
        return parse(*args)

    monkeypatch.setattr(sb, "_parse_match_files", slow_parse)
    monkeypatch.setattr(ingestor, "STATSBOMB_BUILD_WAIT_SECONDS", 0.5)
    live_match_manager._sb_build = asyncio.Semaphore(1)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        first = asyncio.create_task(client.get(f"/api/v1/statsbomb/seed?statsbomb_match_id={SB_ID}&competition_id={COMP}"))
        stalls: list[float] = []

        async def ticker() -> None:  # the longest the loop went without running anything else
            last = time.perf_counter()
            while not first.done():
                await asyncio.sleep(0.05)
                now = time.perf_counter()
                stalls.append(now - last - 0.05)
                last = now

        ticking = asyncio.create_task(ticker())
        await asyncio.sleep(0.3)
        t0 = time.perf_counter()
        health = await client.get("/api/v1/health")
        assert health.status_code == 200
        assert time.perf_counter() - t0 < 1.0
        busy = await client.get(f"/api/v1/statsbomb/seed?statsbomb_match_id={SB_ID + 1}&competition_id={COMP}")
        assert busy.status_code == 503
        assert busy.headers["retry-after"] == "30"
        assert (await first).status_code == 200
        await ticking
        assert len(stalls) > 10 and max(stalls) < 0.5


async def test_only_the_last_built_matches_are_kept(statsbomb_files: dict[str, int]) -> None:
    mgr = LiveMatchManager()
    for k in range(ingestor.STATSBOMB_SEEDS_KEPT + 2):
        await mgr.statsbomb_seed(SB_ID + k, COMP, SEASON)
    assert len(mgr._sb_seeds) == ingestor.STATSBOMB_SEEDS_KEPT
    assert SB_ID not in mgr._sb_seeds and SB_ID + 1 not in mgr._sb_seeds


# --- private ESPN follows ----------------------------------------------------------------------------------------


def _fx(mid: str, *, minute: float = 30.0, score: tuple[int, int] = (1, 0), status: str = "live") -> ExternalFixtureData:
    return ExternalFixtureData(
        match_id=f"espn-{mid}", league_vi="L", league_en="L", home_team=f"Home {mid}", away_team=f"Away {mid}",
        home_short="HOM", away_short="AWA", current_minute=minute, added_time=4, status=status,  # type: ignore[arg-type]
        state=MatchStateSnapshot(home_goals=score[0], away_goals=score[1]), league_slug="eng.1", provider="espn",
        provider_match_id=mid, espn_event_id=mid, kickoff=KICKOFF,
    )


class _Feed:
    """A feed whose sync answers `listing` and whose refresh / import answer from `known`."""

    def __init__(self, *fixtures: ExternalFixtureData) -> None:
        self.listing = list(fixtures)
        self.known = {f.provider_match_id: f for f in fixtures}

    def capabilities(self, provider: str) -> Any:
        return EspnProvider.capabilities

    async def sync(self, leagues: Any, date: Any) -> list[ExternalFixtureData]:
        return [replace(f) for f in self.listing]

    async def import_espn(self, ref: str) -> ExternalFixtureData | None:
        f = self.known.get(ref)
        return replace(f) if f else None

    async def refresh(self, pairs: Any) -> list[ExternalFixtureData]:
        ids = {pid for _, pid in pairs}
        return [replace(f) for pid, f in self.known.items() if pid in ids]


def _manager(*fixtures: ExternalFixtureData) -> LiveMatchManager:
    mgr = LiveMatchManager()
    mgr.feed = _Feed(*fixtures)  # type: ignore[assignment]
    return mgr


def _ids(summaries: list[Any]) -> set[str]:
    return {s.match_id for s in summaries}


async def test_an_espn_import_is_followed_privately() -> None:
    mgr = _manager(_fx("101"))
    before = datetime.now(UTC)
    full = await mgr.import_espn_match("101")
    assert full is not None and full.match.match_id == "espn-101"
    m = mgr.get_match("espn-101")
    assert m is not None and not m.listed
    assert m.private_until is not None and m.private_until >= before + timedelta(hours=6)
    assert "espn-101" not in _ids(mgr.list_summaries())
    assert "espn-101" in _ids(mgr.list_summaries(follow=["espn-101"]))


async def test_a_devices_sync_is_private_and_the_shared_sync_lists() -> None:
    a, b = _fx("1"), _fx("2")
    mgr = _manager(a)
    await mgr.sync_external_matches(None)  # the shared sync lists A
    mgr.feed.listing = [a, b]  # type: ignore[attr-defined]
    found = await mgr.sync_external_matches(ExternalSyncRequest(leagues=["eng.1"], date="20261219"))
    assert _ids(found) == {"espn-1", "espn-2"}  # the device sees what its sync found
    assert _ids(mgr.list_summaries()) >= {"espn-1"} and "espn-2" not in _ids(mgr.list_summaries())
    # a feed match keeps its listing through every poll update
    m2 = mgr.get_match("espn-2")
    assert m2 is not None
    until = m2.private_until
    mgr.feed.known["2"] = _fx("2", minute=40.0, score=(2, 0))  # type: ignore[attr-defined]
    await mgr.poll_live_external_matches_once()
    m2 = mgr.get_match("espn-2")
    assert m2 is not None and m2.state_at(m2.current_minute).home_goals == 2
    assert not m2.listed and m2.private_until == until
    # once the shared sync finds it, it is listed for everyone
    await mgr.sync_external_matches(ExternalSyncRequest())
    assert "espn-2" in _ids(mgr.list_summaries())
    assert mgr.get_match("espn-2").private_until is None  # type: ignore[union-attr]


async def test_asking_for_a_follow_keeps_it_longer_without_changing_it() -> None:
    mgr = _manager(_fx("7"))
    await mgr.import_espn_match("7")
    m = mgr.get_match("espn-7")
    assert m is not None
    m.set_listing(False, datetime.now(UTC) + timedelta(minutes=1))
    version = m.version
    mgr.list_summaries(follow=["espn-7"])
    assert m.private_until is not None and m.private_until > datetime.now(UTC) + timedelta(hours=5)
    assert m.version == version


async def test_follows_expire_unless_someone_is_watching() -> None:
    mgr = _manager(_fx("1"), _fx("2"))
    await mgr.import_espn_match("1")
    await mgr.import_espn_match("2")
    past = datetime.now(UTC) - timedelta(minutes=1)
    for mid in ("espn-1", "espn-2"):
        mgr.get_match(mid).set_listing(False, past)  # type: ignore[union-attr]

    async def watcher(_: Any) -> None:
        return None

    mgr.subscribe("espn-2", watcher)
    assert mgr.drop_private_follows() == ["espn-1"]
    assert mgr.get_match("espn-1") is None and mgr.get_match("espn-2") is not None


async def test_follows_are_capped_least_recently_asked_first() -> None:
    n = PRIVATE_FOLLOWS_KEPT + 2
    mgr = _manager(*(_fx(str(i)) for i in range(n)))
    for i in range(n):
        await mgr.import_espn_match(str(i))
        # asked for in order: the first ones the longest ago
        mgr.get_match(f"espn-{i}").set_listing(False, datetime.now(UTC) + timedelta(hours=6, minutes=i))  # type: ignore[union-attr]
    mgr.drop_private_follows()
    kept = [m for m in mgr._matches.values() if not m.listed]
    assert len(kept) == PRIVATE_FOLLOWS_KEPT
    assert mgr.get_match("espn-0") is None and mgr.get_match("espn-1") is None
    assert mgr.get_match(f"espn-{n - 1}") is not None


async def test_the_ledger_never_logs_a_private_follow(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services.prospective_ledger import prospective_ledger

    logged: list[str] = []

    async def capture(matches: Any, now: Any = None) -> int:
        logged.extend(m.match_id for m in matches)
        return 0

    monkeypatch.setattr(prospective_ledger, "log_polled", capture)
    mgr = _manager(_fx("1"), _fx("2"))
    mgr.feed.listing = [mgr.feed.known["1"]]  # type: ignore[attr-defined]
    await mgr.sync_external_matches(None)
    await mgr.import_espn_match("2")
    await mgr.poll_live_external_matches_once()
    assert logged == ["espn-1"]


def test_the_list_takes_this_devices_follows() -> None:
    with TestClient(app) as client:
        m = managed_from_external(_fx("555"), EspnProvider.capabilities)
        m.set_listing(False, datetime.now(UTC) + timedelta(hours=1))
        live_match_manager._matches[m.match_id] = m
        try:
            assert "espn-555" not in {s["match_id"] for s in client.get("/api/v1/matches").json()}
            got = {s["match_id"] for s in client.get("/api/v1/matches?follow=espn-555,nope").json()}
            assert "espn-555" in got and "nope" not in got
            assert client.get("/api/v1/matches/espn-555/state").status_code == 200
        finally:
            live_match_manager._matches.pop(m.match_id, None)


def test_alert_rules_are_kept_on_the_device() -> None:
    with TestClient(app) as client:
        rule = {"match_id": "sb-3943043", "metric": "goal_next_10m", "operator": "gt", "threshold": 0.1}
        for res in (client.get("/api/v1/alerts"), client.post("/api/v1/alerts", json=rule), client.delete("/api/v1/alerts/1")):
            assert res.status_code == 410
            assert res.json()["detail"].startswith("alerts_on_device")
