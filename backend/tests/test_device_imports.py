"""What a device imports stays with that device: a StatsBomb match is built for it (bounded, parsed off the event loop)
and never joins the server's matches; an ESPN match it imports or finds with its own sync filter is followed privately
(off the shared list, at most `FOLLOWS_KEPT`), and never joins the prospective ledger.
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
from app.services.live_feed_ingestor import LiveMatchManager, live_match_manager
from app.services.match_list import FOLLOWS_KEPT, MatchList

RAW = json.loads(gzip.decompress((Path(__file__).parent / "fixtures" / "statsbomb_events_3942226.json.gz").read_bytes()))
SB_ID, COMP, SEASON = 900_000_001, 9999, 1  # not bundled, no known competition: every file comes from the stubs below
KICKOFF = datetime.now(UTC) - timedelta(minutes=30)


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


def test_an_import_tells_teams_apart_by_id_when_the_event_file_spells_one_differently() -> None:
    home, away = RAW["home_team"], RAW["away_team"]
    ids = {home: 1, away: 2}

    def parse(names: dict[str, str]) -> Any:
        events = [{**e, "team": {"id": ids[e["team"]["name"]], "name": names[e["team"]["name"]]}} for e in RAW["events"]]
        lineups = [{**lu, "team_id": ids[lu["team_name"]], "team_name": names[lu["team_name"]]} for lu in _lineups()]
        return sb._parse_match_files(json.dumps(events).encode(), lineups, home, away, SB_ID, {1: home, 2: away})

    assert parse({home: "Another Spelling", away: away}) == parse({home: home, away: away})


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


def _ids(matches: list[Any]) -> set[str]:
    return {m.match_id for m in matches}


async def test_an_espn_import_is_followed_privately() -> None:
    mgr = _manager(_fx("101"))
    full = await mgr.import_espn_match("101")
    assert full is not None and full.match.match_id == "espn-101"
    assert mgr.matches.get("espn-101") is not None and not mgr.matches.is_shared("espn-101")
    assert "espn-101" not in _ids(mgr.matches.shown())
    assert "espn-101" in _ids(mgr.matches.shown(follow=["espn-101"]))


async def test_a_devices_sync_is_private_and_the_shared_sync_lists() -> None:
    a, b = _fx("1"), _fx("2")
    mgr = _manager(a)
    await mgr.sync_external_matches(None)  # the shared sync lists A
    mgr.feed.listing = [a, b]  # type: ignore[attr-defined]
    found = await mgr.sync_external_matches(ExternalSyncRequest(leagues=["eng.1"], date="20261219"))
    assert _ids(found) == {"espn-1", "espn-2"}  # the device sees what its sync found
    assert _ids(mgr.matches.shown()) >= {"espn-1"} and "espn-2" not in _ids(mgr.matches.shown())
    # a follow stays one through every poll update
    mgr.feed.known["2"] = _fx("2", minute=40.0, score=(2, 0))  # type: ignore[attr-defined]
    await mgr.poll_live_external_matches_once()
    m2 = mgr.matches.get("espn-2")
    assert m2 is not None and m2.state_at(m2.current_minute).home_goals == 2
    assert not mgr.matches.is_shared("espn-2")
    # once the shared sync finds it, it is listed for everyone
    await mgr.sync_external_matches(ExternalSyncRequest())
    assert mgr.matches.is_shared("espn-2") and "espn-2" in _ids(mgr.matches.shown())


def _followed(matches: MatchList) -> list[str]:
    return [m.match_id for m in matches if not matches.is_shared(m.match_id)]


def test_past_the_limit_the_follow_asked_for_longest_ago_goes_first() -> None:
    matches = LiveMatchManager().matches
    for i in range(FOLLOWS_KEPT):  # the first ones kick off soonest: that no longer decides who goes
        matches.imported(replace(_fx(str(i), minute=0.0, status="pre_match"), kickoff=KICKOFF + timedelta(days=i)))
    matches.shown(follow=["espn-0"])  # a lobby asks for it
    matches.get("espn-1")  # its page is opened or refreshed
    matches.imported(_fx("2"))  # imported again
    matches.imported(_fx("new"))
    matches.found(_fx("new2"), shared=False)
    followed = _followed(matches)
    assert len(followed) == FOLLOWS_KEPT and {"espn-0", "espn-1", "espn-2", "espn-new", "espn-new2"} <= set(followed)
    assert "espn-3" not in followed and "espn-4" not in followed
    assert matches.get("espn-3") is None


def test_a_watched_follow_never_goes() -> None:
    watched = {f"espn-{i}" for i in range(FOLLOWS_KEPT)}
    matches = MatchList(lambda _provider: EspnProvider.capabilities, is_watched=watched.__contains__)
    for i in range(FOLLOWS_KEPT + 2):
        matches.imported(_fx(str(i)))
    # every older follow is being watched: the newest import is kept too, the unwatched one before it goes
    assert set(_followed(matches)) == watched | {f"espn-{FOLLOWS_KEPT + 1}"}


def test_no_match_leaves_because_it_is_old() -> None:
    matches = LiveMatchManager().matches
    old = datetime.now(UTC) - timedelta(days=400)
    matches.found(replace(_fx("1", minute=94.0, status="ft"), kickoff=old), shared=True)
    matches.imported(replace(_fx("2", minute=94.0, status="ft"), kickoff=old))
    for i in range(3 * FOLLOWS_KEPT):
        matches.found(_fx(f"s{i}"), shared=True)
    assert {"espn-1", "espn-2"} <= _ids(matches.shown(follow=["espn-2"]))


async def test_a_follow_dropped_during_a_poll_stays_gone() -> None:
    mgr = _manager(*(_fx(str(i)) for i in range(FOLLOWS_KEPT + 1)))
    await mgr.import_espn_match("0")
    refresh = mgr.feed.refresh

    async def slow_refresh(pairs: Any) -> list[ExternalFixtureData]:
        for i in range(1, FOLLOWS_KEPT + 1):  # other devices import matches while the feed is being asked
            await mgr.import_espn_match(str(i))
        return await refresh(pairs)

    mgr.feed.refresh = slow_refresh  # type: ignore[method-assign]
    await mgr.poll_live_external_matches_once()
    assert mgr.matches.get("espn-0") is None and "espn-0" not in _ids(mgr.matches.shown())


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


def test_the_list_takes_this_devices_follows(monkeypatch: pytest.MonkeyPatch) -> None:
    mgr = _manager()
    mgr.matches.imported(_fx("555"))
    monkeypatch.setattr(live_match_manager, "matches", mgr.matches)
    with TestClient(app) as client:
        assert "espn-555" not in {s["match_id"] for s in client.get("/api/v1/matches").json()}
        got = {s["match_id"] for s in client.get("/api/v1/matches?follow=espn-555,nope").json()}
        assert "espn-555" in got and "nope" not in got
        assert client.get("/api/v1/matches/espn-555/state").status_code == 200


def test_the_list_goes_back_only_as_far_as_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(UTC)
    mgr = _manager()

    def kicked_off(mid: str, days_ago: float, status: str = "ft") -> ExternalFixtureData:
        return replace(_fx(mid, minute=0.0 if status == "pre_match" else 94.0, status=status), kickoff=now - timedelta(days=days_ago))

    for fx in (kicked_off("old", 20), kicked_off("recent", 2), kicked_off("next", -3, "pre_match"), kicked_off("playing", 20, "live")):
        mgr.matches.found(fx, shared=True)
    mgr.matches.imported(kicked_off("followed", 400))
    monkeypatch.setattr(live_match_manager, "matches", mgr.matches)
    with TestClient(app) as client:

        def listed(**params: str) -> tuple[set[str], int]:
            got = client.get("/api/v1/matches", params=params).json()
            return {m["match_id"] for m in got if m["mode"] == "external"}, sum(m["mode"] == "replay" for m in got)

        everything, replays = listed()
        assert everything == {"espn-old", "espn-recent", "espn-next", "espn-playing"} and replays == 5
        since = (now - timedelta(days=7)).isoformat()
        assert listed(since=since) == ({"espn-recent", "espn-next", "espn-playing"}, 5)
        assert listed(since=since, follow="espn-followed")[0] == {"espn-recent", "espn-next", "espn-playing", "espn-followed"}
        assert client.get("/api/v1/matches?since=2026-12-01").status_code == 422  # whose midnight?
        shown = {m["match_id"]: m["kickoff"] for m in client.get("/api/v1/matches").json()}
        assert datetime.fromisoformat(shown["espn-recent"]) == now - timedelta(days=2) and shown["sb-3943043"] is None


def test_alert_rules_are_kept_on_the_device() -> None:
    with TestClient(app) as client:
        rule = {"match_id": "sb-3943043", "metric": "goal_next_10m", "operator": "gt", "threshold": 0.1}
        for res in (client.get("/api/v1/alerts"), client.post("/api/v1/alerts", json=rule), client.delete("/api/v1/alerts/1")):
            assert res.status_code == 410
            assert res.json()["detail"].startswith("alerts_on_device")
