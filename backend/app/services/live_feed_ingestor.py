"""In-memory match manager: StatsBomb replays and external live fixtures (20 s poller), read-only to every client.

The shared list (`GET /matches`) holds the bundled replays and the feed matches the shared sync finds. A feed match a
device imports, or finds with its own sync filter, is kept off that list for the devices that follow it (`listed`
False, until `private_until`; at most `PRIVATE_FOLLOWS_KEPT`). A StatsBomb match a device imports is built for it
(`statsbomb_seed`) and never added here."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterable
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
from app.services.live_feed import ExternalFixtureData, LiveFeed
from app.services.live_feed.feed import same_match_keys
from app.services.live_feed_status import live_feed_status
from app.services.managed_match import (
    ESPN_LIVE_POLL_INTERVAL_SECONDS,
    FEED_STALE_AFTER_SECONDS,
    ManagedMatch,
    bundled_replays,
    managed_from_statsbomb_bundle,
)
from app.services.match_list import managed_from_external
from app.services.statsbomb_ingestor import fetch_or_build_statsbomb_bundle

logger = logging.getLogger(__name__)
# per-process part of the full-state cache key: match versions restart at 0 with the process
_BOOT_ID = uuid.uuid4().hex[:8]

SubscriberCallback = Callable[[MatchFullStateResponse], Awaitable[None]]
POLLER_OWNS_LIVE_MATCH_SECONDS: float = FEED_STALE_AFTER_SECONDS
# the poller also refreshes a fixture still listed as not started this long after its kick-off time (so it goes live
# at the next poll, not the next sync; a postponed match stops being asked after that)
KICKOFF_PICKUP_WINDOW = timedelta(hours=3)
_STATUS_ORDER: dict[str, int] = {"pre_match": 0, "paused": 1, "live": 1, "ft": 2}
# a feed match a device follows privately is kept until 4 h after its kick-off or 6 h after a device last asked for
# it, whichever is later (a match someone is watching is never dropped); at most this many are kept, the least
# recently asked for dropped first
PRIVATE_FOLLOW_AFTER_KICKOFF = timedelta(hours=4)
PRIVATE_FOLLOW_AFTER_REQUEST = timedelta(hours=6)
PRIVATE_FOLLOWS_KEPT = 40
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
        self._matches: dict[str, ManagedMatch] = {m.match_id: m for m in bundled_replays()}
        self._subscribers: dict[str, set[SubscriberCallback]] = {}
        # (provider, provider match id) -> the match id it updates: a match that switched feeds keeps its id
        self._feed_aliases: dict[tuple[str, str], str] = {}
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

    def list_summaries(self, follow: Iterable[str] = ()) -> list[MatchSummary]:
        """The shared list, plus the private matches in `follow` still kept (each kept longer: a device asked)."""
        wanted = set(follow)
        now = datetime.now(UTC)
        out: list[MatchSummary] = []
        for m in list(self._matches.values()):
            if not m.listed:
                if m.match_id not in wanted:
                    continue
                self._keep_private(m, now)
            out.append(m.to_summary())
        return out

    def _keep_private(self, m: ManagedMatch, now: datetime) -> None:
        until = now + PRIVATE_FOLLOW_AFTER_REQUEST
        if m.kickoff is not None:
            until = max(until, m.kickoff + PRIVATE_FOLLOW_AFTER_KICKOFF)
        m.set_listing(False, until)

    def drop_private_follows(self, now: datetime | None = None) -> list[str]:
        """Forget the private matches past their time, then the least recently asked for beyond
        `PRIVATE_FOLLOWS_KEPT`; a match someone is watching stays. Returns the ids dropped."""
        now = now or datetime.now(UTC)
        private = sorted(
            (m for m in self._matches.values() if not m.listed),
            key=lambda m: m.private_until or now,
        )
        excess = len(private) - PRIVATE_FOLLOWS_KEPT
        dropped: list[str] = []
        for m in private:
            if self._subscribers.get(m.match_id):
                continue
            if (m.private_until is not None and m.private_until < now) or len(dropped) < excess:
                dropped.append(m.match_id)
        for match_id in dropped:
            self._matches.pop(match_id, None)
            for alias in [k for k, v in self._feed_aliases.items() if v == match_id]:
                del self._feed_aliases[alias]
        return dropped

    def get_match(self, match_id: str) -> ManagedMatch | None:
        return self._matches.get(match_id)

    async def get_full_state_cached(self, match_id: str) -> MatchFullStateResponse | None:
        match = self._matches.get(match_id)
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
        match = self._matches.get(match_id)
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
        match = self._matches.get(match_id)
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

    def _tracked_match(self, ext: ExternalFixtureData) -> tuple[ManagedMatch | None, bool]:
        """(the tracked match `ext` is a version of, whether `ext` may update it), pointing `ext.match_id` at it.
        A fixture of a match already followed from another feed (`same_match_keys`) updates it only when its feed is
        more detailed (ESPN coming back for a match followed from a score-only feed): the match then switches feed
        and keeps its id, so subscribers and its ribbon carry over. A less detailed feed takes a match over only
        while it is live and its own feed has stopped updating it."""
        alias = self._feed_aliases.get((ext.provider, ext.provider_match_id))
        if alias is not None and alias in self._matches:
            ext.match_id = alias
        existing = self._matches.get(ext.match_id)
        if existing is not None and existing.mode == "external" and existing.provider != ext.provider:
            richer = self.feed.capabilities(ext.provider).full_detail >= self.feed.capabilities(existing.provider).full_detail
            stale = existing.status == "live" and time.monotonic() - existing.fed_at >= POLLER_OWNS_LIVE_MATCH_SECONDS
            return existing, richer or stale
        if existing is not None or not ext.identity:
            return existing, True
        twin = next(
            (
                m
                for m in self._matches.values()
                if m.mode == "external" and same_match_keys(m.identity, m.kickoff, ext.identity, ext.kickoff)
            ),
            None,
        )
        if twin is None:
            return None, True
        if self.feed.capabilities(ext.provider).full_detail and not self.feed.capabilities(twin.provider).full_detail:
            self._feed_aliases[(ext.provider, ext.provider_match_id)] = twin.match_id
            ext.match_id = twin.match_id
            return twin, True
        return twin, False

    def _upsert_external_fixture(
        self, ext: ExternalFixtureData, from_sync: bool = False, new_listed: bool = True
    ) -> ManagedMatch:
        """Track `ext`'s match, or update it from `ext`; returns the match (unchanged when `ext` is ignored).
        From one feed, a match never goes back: an earlier status, or an earlier minute of the same status and
        length, is an older answer and is ignored (it only moves back when extra time starts, as the clock is
        re-read for 120 minutes). A sync leaves a live match its feed's poller has just updated alone. A fixture
        from another feed is decided by `_tracked_match`. A match keeps its listing; a new one is listed when
        `new_listed`, else followed privately."""
        existing, may_update = self._tracked_match(ext)
        if existing is not None and not may_update:
            return existing
        if existing is not None and existing.mode == "external" and existing.provider == ext.provider:
            if (
                from_sync
                and existing.status == "live"
                and ext.status == "live"
                and time.monotonic() - existing.fed_at < POLLER_OWNS_LIVE_MATCH_SECONDS
            ):
                return existing
            before, after = _STATUS_ORDER.get(existing.status, 0), _STATUS_ORDER.get(ext.status, 0)
            if after < before or (
                after == before
                and ext.total_minutes == existing.total_minutes
                and ext.current_minute < existing.current_minute - 1e-9
            ):
                existing.mark_fed()  # its feed answers (halftime "HT" reads as 0'): not stale
                return existing
        managed = managed_from_external(ext, self.feed.capabilities(ext.provider), existing)
        if existing is not None:
            managed.set_listing(existing.listed, existing.private_until)
        elif not new_listed:
            self._keep_private(managed, datetime.now(UTC))
        self._matches[ext.match_id] = managed
        return managed

    async def sync_external_matches(self, req: ExternalSyncRequest | None = None) -> list[MatchSummary]:
        """Sync fixtures. With no filter this is the shared sync (the auto-sync's): every match it finds is listed,
        and the answer is the shared list. With competitions or a date it is one device's: the matches it finds that
        are not listed already are followed privately, and the answer is the matches it found."""
        shared = req is None or (not req.leagues and not req.date)
        ext_list = await self.feed.sync(req.leagues if req else None, req.date if req else None)
        now = datetime.now(UTC)
        found: dict[str, ManagedMatch] = {}
        for ext in ext_list:
            m = self._upsert_external_fixture(ext, from_sync=True, new_listed=shared)
            if shared:
                m.set_listing(True, None)
            elif not m.listed:
                self._keep_private(m, now)
            found[m.match_id] = m
        self.drop_private_follows(now)
        if shared:
            return self.list_summaries()
        return [m.to_summary() for m in found.values() if m.match_id in self._matches]

    async def import_espn_match(self, event_id_or_url: str) -> MatchFullStateResponse | None:
        """Follow any ESPN match by its event id or URL: privately for the device that asked, unless the shared
        list has it already."""
        ext = await self.feed.import_espn(event_id_or_url)
        if ext is None:
            return None
        managed = self._upsert_external_fixture(ext, new_listed=False)
        if not managed.listed:
            self._keep_private(managed, datetime.now(UTC))
        self.drop_private_follows()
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
            for m in list(self._matches.values())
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
            refreshed = self._upsert_external_fixture(fresh)
            answered.add(refreshed.match_id)
            await cache_service.delete_prefix(f"match_state_v3:{refreshed.match_id}")
            if self._subscribers.get(refreshed.match_id):
                await self._broadcast(refreshed.match_id, refreshed.to_full_state())
        for m in live:
            current = self._matches.get(m.match_id)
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
                self._matches[i] for i in answered if i in self._matches and self._matches[i].listed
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
                self.drop_private_follows()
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
        return sum(1 for m in self._matches.values() if m.mode == "external" and m.status == "live")

live_match_manager = LiveMatchManager()
