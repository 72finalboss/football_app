"""The live manager: keeps the match list fed (20 s poller, shared sync) and its viewers told; read-only to every client.

Which matches there are, who sees them and how a feed updates them is `match_list.MatchList`. A StatsBomb match a device
imports is built for it (`statsbomb_seed`) and never added there."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from app.config import get_settings
from app.engine.competitions import DEFAULT_SYNC_SLUGS
from app.engine.tactical_coach import (
    simulate_single_player_swap,
)
from app.schemas.analytics_schema import (
    PlayerSwapRecommendation,
    SwapSimulateRequest,
)
from app.schemas.match_schema import (
    ExternalSyncRequest,
    MatchFullStateResponse,
    MatchSummary,
    TrajectoryQueryResult,
)
from app.services.cache_service import cache_service
from app.services.live_feed import LiveFeed
from app.services.live_feed_status import live_feed_status
from app.services.managed_match import (
    ESPN_LIVE_POLL_INTERVAL_SECONDS,
    ManagedMatch,
    bundled_replays,
    managed_from_statsbomb_bundle,
)
from app.services.match_list import MatchList
from app.services.statsbomb_ingestor import fetch_or_build_statsbomb_bundle

logger = logging.getLogger(__name__)
# per-process part of the full-state cache key: match versions restart at 0 with the process
_BOOT_ID = uuid.uuid4().hex[:8]

SubscriberCallback = Callable[[MatchFullStateResponse], Awaitable[None]]
# the poller also refreshes a fixture still listed as not started this long after its kick-off time (so it goes live
# at the next poll, not the next sync; a postponed match stops being asked after that)
KICKOFF_PICKUP_WINDOW = timedelta(hours=3)
# StatsBomb matches built for devices: one at a time (a request waits this long for its turn, then is told to come
# back), and the last few kept as JSON (~40 KB each)
STATSBOMB_BUILD_WAIT_SECONDS = 30.0
STATSBOMB_SEEDS_KEPT = 16


class StatsBombBusyError(Exception):
    """Another StatsBomb match was being built for longer than `STATSBOMB_BUILD_WAIT_SECONDS`."""


class LiveMatchManager:
    """Central orchestrator for real StatsBomb telemetry, the 20 s live-feed poller, Roster Swaps & Alerts."""

    def __init__(self, feed: LiveFeed | None = None) -> None:
        self.feed = feed or LiveFeed()
        self._subscribers: dict[str, set[SubscriberCallback]] = {}
        self.matches = MatchList(
            capabilities=lambda provider: self.feed.capabilities(provider),
            is_watched=lambda match_id: bool(self._subscribers.get(match_id)),
        )
        for replay in bundled_replays():
            self.matches.add(replay)
        self.poll_interval: float = ESPN_LIVE_POLL_INTERVAL_SECONDS
        self._espn_poll_task: asyncio.Task[None] | None = None
        self._auto_sync_task: asyncio.Task[None] | None = None
        self._running: bool = False
        self._sb_build = asyncio.Semaphore(1)
        self._sb_seeds: OrderedDict[int, bytes] = OrderedDict()

    async def start(self) -> None:
        # Nothing here changes a match on anyone's behalf: replays, custom matches and sandboxes play on each device
        self._running = True
        self._sb_build = asyncio.Semaphore(1)  # this event loop's
        if self._espn_poll_task is None or self._espn_poll_task.done():
            self._espn_poll_task = asyncio.create_task(self._espn_live_poll_loop())
        if get_settings().enable_live_auto_sync and (self._auto_sync_task is None or self._auto_sync_task.done()):
            self._auto_sync_task = asyncio.create_task(self._auto_sync_loop())

    async def stop(self) -> None:
        self._running = False
        for task_attr in ("_espn_poll_task", "_auto_sync_task"):
            t_obj: asyncio.Task[None] | None = getattr(self, task_attr)
            if t_obj is not None:
                t_obj.cancel()
                try:
                    await t_obj
                except asyncio.CancelledError:
                    pass
                setattr(self, task_attr, None)

    async def get_full_state_cached(self, match_id: str) -> MatchFullStateResponse | None:
        match = self.matches.get(match_id)
        if match is None:
            return None
        # Do not cache live external matches so 20s polling updates reflect immediately
        if match.mode == "external" and match.status == "live":
            return match.to_full_state()

        cache_key = f"match_state_v3:{match_id}:{_BOOT_ID}:{match.version}"
        cached = await cache_service.get(cache_key)
        if cached:
            try:
                return MatchFullStateResponse.model_validate_json(cached)
            except Exception:
                pass
        full = match.to_full_state()
        await cache_service.set(cache_key, full.model_dump_json(), ttl_seconds=60)
        return full

    async def query_match_minute(
        self,
        match_id: str,
        minute: float,
        home_goals: int | None = None,
        away_goals: int | None = None,
        home_reds: int | None = None,
        away_reds: int | None = None,
        added_time: int | None = None,
    ) -> TrajectoryQueryResult | None:
        match = self.matches.get(match_id)
        if match is None:
            return None
        # the match length and stoppage known at `minute`, not the replay's real ones
        eff_added = added_time if added_time is not None else match.clock_at(float(minute))[1]
        eng = match.build_engine(stats_minute=min(float(minute), match.current_minute), clock_minute=float(minute))
        st = match.state_at(float(minute), eng)
        return eng.query(
            minute=minute,
            home_goals=st.home_goals if home_goals is None else home_goals,
            away_goals=st.away_goals if away_goals is None else away_goals,
            home_reds=st.home_reds if home_reds is None else home_reds,
            away_reds=st.away_reds if away_reds is None else away_reds,
            added_time=eff_added,
        )

    async def simulate_swap(
        self,
        match_id: str,
        req: SwapSimulateRequest,
    ) -> PlayerSwapRecommendation | None:
        """Preview a Starter Out -> Bench Sub In swap; applying one is done on the device, in a copy of the match."""
        match = self.matches.get(match_id)
        if match is None:
            return None
        snap = match.snapshot()
        roster_now = snap.roster
        st_out = next((p for p in roster_now if p.player_id == req.player_out_id), None)
        sb_in = next((p for p in roster_now if p.player_id == req.player_in_id), None)
        if st_out is None or sb_in is None:
            return None

        rec = simulate_single_player_swap(
            engine=snap.engine,
            base_q=snap.query,
            focus_side=req.side,
            starter_out=st_out,
            sub_in=sb_in,
            knockout_config=match.knockout_config,
            full_roster=roster_now,
        )
        return rec

    async def sync_external_matches(self, req: ExternalSyncRequest | None = None) -> list[MatchSummary]:
        """Sync fixtures. With no filter this is the shared sync (the auto-sync's): every match it finds is listed,
        and the answer is the shared list. With competitions or a date it is one device's: the matches it finds that
        are not listed already are followed privately, and the answer is the matches it found."""
        shared = req is None or (not req.leagues and not req.date)
        ext_list = await self.feed.sync(req.leagues if req else None, req.date if req else None)
        found = {m.match_id: m for m in [self.matches.found(ext, shared=shared) for ext in ext_list]}
        self.matches.drop_follows()
        if shared:
            return [m.to_summary() for m in self.matches.shown()]
        kept = {m.match_id for m in self.matches}
        return [m.to_summary() for m in found.values() if m.match_id in kept]

    async def import_espn_match(self, event_id_or_url: str) -> MatchFullStateResponse | None:
        """Follow any ESPN match by its event id or URL: privately for the device that asked, unless the shared
        list has it already."""
        ext = await self.feed.import_espn(event_id_or_url)
        if ext is None:
            return None
        managed = self.matches.imported(ext)
        self.matches.drop_follows()
        await cache_service.delete_prefix(f"match_state_v3:{managed.match_id}")
        full = managed.to_full_state()
        await self._broadcast(managed.match_id, full)
        return full

    async def statsbomb_seed(self, statsbomb_match_id: int, competition_id: int, season_id: int) -> bytes:
        """The JSON `MatchSeed` of any StatsBomb Open Data match, for a device to play: never added to the server's
        matches. One match is built at a time, its files parsed in a worker thread (`fetch_or_build_statsbomb_bundle`);
        a request that waited `STATSBOMB_BUILD_WAIT_SECONDS` for its turn gets `StatsBombBusyError`. The last
        `STATSBOMB_SEEDS_KEPT` built are kept."""
        key = int(statsbomb_match_id)
        hit = self._sb_seeds.get(key)
        if hit is not None:
            self._sb_seeds.move_to_end(key)
            return hit
        try:
            async with asyncio.timeout(STATSBOMB_BUILD_WAIT_SECONDS):
                await self._sb_build.acquire()
        except TimeoutError:
            raise StatsBombBusyError from None
        try:
            hit = self._sb_seeds.get(key)  # built while this request waited
            if hit is not None:
                return hit
            bundle = await fetch_or_build_statsbomb_bundle(key, competition_id, season_id)
            body = await asyncio.to_thread(
                lambda: managed_from_statsbomb_bundle(bundle).to_seed().model_dump_json().encode("utf-8")
            )
            self._sb_seeds[key] = body
            while len(self._sb_seeds) > STATSBOMB_SEEDS_KEPT:
                self._sb_seeds.popitem(last=False)
            return body
        finally:
            self._sb_build.release()

    def _due_for_poll(self, now: datetime) -> list[ManagedMatch]:
        """The feed matches a poll refreshes: the live ones, and those still listed as not started whose kick-off
        time has passed (within `KICKOFF_PICKUP_WINDOW`)."""
        return [
            m
            for m in self.matches
            if m.mode == "external"
            and (
                m.status == "live"
                or (m.status == "pre_match" and m.kickoff is not None and m.kickoff <= now <= m.kickoff + KICKOFF_PICKUP_WINDOW)
            )
        ]

    async def poll_live_external_matches_once(self) -> int:
        """One refresh pass over every live feed match and every kick-off due (one batch per provider, the
        providers at the same time), recalculating the predictions and broadcasting the updates over WebSocket. A
        match its feed has not answered for is broadcast too while it is stale (unchanged, but its page shows how
        long it has not been updated)."""
        live = self._due_for_poll(datetime.now(UTC))
        updated = await self.feed.refresh(
            (m.provider, m.provider_match_id or (m.espn_event_id if m.provider == "espn" else "") or "") for m in live
        )
        answered: set[str] = set()
        for fresh in updated:
            refreshed = self.matches.polled(fresh)
            answered.add(refreshed.match_id)
            await cache_service.delete_prefix(f"match_state_v3:{refreshed.match_id}")
            if self._subscribers.get(refreshed.match_id):
                await self._broadcast(refreshed.match_id, refreshed.to_full_state())
        for m in live:
            current = self.matches.get(m.match_id)
            if (
                current is not None
                and current.match_id not in answered
                and self._subscribers.get(current.match_id)
                and current.feed_stale_seconds() is not None
            ):
                await self._broadcast(current.match_id, current.to_full_state())
        from app.services.prospective_ledger import prospective_ledger  # import cycle

        try:
            # the scorecard's matches are the shared list's: a device's private follows never join it
            await prospective_ledger.log_polled(
                m for m in self.matches if m.match_id in answered and self.matches.is_shared(m.match_id)
            )
        except Exception:
            logger.exception("prospective ledger: logging the polled matches failed")
        return len(updated)

    def subscribe(self, match_id: str, callback: SubscriberCallback) -> None:
        self._subscribers.setdefault(match_id, set()).add(callback)

    def unsubscribe(self, match_id: str, callback: SubscriberCallback) -> None:
        subs = self._subscribers.get(match_id)
        if subs:
            subs.discard(callback)

    async def _broadcast(self, match_id: str, payload: MatchFullStateResponse) -> None:
        subs = list(self._subscribers.get(match_id, set()))
        for cb in subs:
            try:
                await cb(payload)
            except Exception:
                self.unsubscribe(match_id, cb)

    async def _espn_live_poll_loop(self) -> None:
        """Refresh live feed matches every `poll_interval` seconds, counted from the start of each poll: a poll that
        overruns is followed at once, not after another full interval. Each poll's duration is recorded."""
        next_at = time.monotonic() + self.poll_interval
        while self._running:
            await asyncio.sleep(max(0.0, next_at - time.monotonic()))
            started = time.monotonic()
            try:
                self.matches.drop_follows()
                await self.poll_live_external_matches_once()
            except Exception:
                logger.exception("live poll failed")
            live_feed_status.record_poll(time.monotonic() - started, self.poll_interval)
            next_at = started + self.poll_interval

    async def _auto_sync_loop(self) -> None:
        """Load the rating indexes once (so the first sync is not slow), then pull today's fixtures periodically so
        live matches appear without a manual sync."""
        settings = get_settings()
        try:
            await self.feed.prior.warm(DEFAULT_SYNC_SLUGS)
        except Exception:
            logger.exception("prior index warm-up failed")
        while self._running:
            try:
                await self.sync_external_matches(None)
            except Exception:
                logger.exception("live auto-sync failed")
            await asyncio.sleep(settings.live_auto_sync_interval_seconds)

    def live_match_count(self) -> int:
        return sum(1 for m in self.matches if m.mode == "external" and m.status == "live")


live_match_manager = LiveMatchManager()
