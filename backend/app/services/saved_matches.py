"""Keeps the finished matches of the shared list in the database, and puts them back after a restart: the match list is
in memory, a hosted server restarts at every deploy, and ESPN lists a finished match for only some days."""

from __future__ import annotations

import asyncio
import logging
from itertools import batched

from app.config import get_settings
from app.services.db_service import DatabaseService, db_service
from app.services.live_feed_ingestor import live_match_manager
from app.services.managed_match import ManagedMatch
from app.services.match_list import MatchList
from app.services.packed_match import PackedMatch, match_to_json

logger = logging.getLogger(__name__)

SAVE_EVERY_SECONDS = 60.0
RESTORED_AT_ONCE = 50  # matches read from the database in one query
SAVED_AT_ONCE = 20  # matches written in one transaction


class SavedMatches:
    """`restore` first, then `save` again and again: a match written before the saved ones are back could replace a
    fuller version of itself. Another server may be writing too (a host keeps the old one running for a while after a
    deploy), so `save` reads each match's row before it writes it. A match still to play or in play is not saved: the
    feeds list it."""

    def __init__(self, matches: MatchList, db: DatabaseService) -> None:
        self._matches = matches
        self._db = db
        self._left: list[str] | None = None  # the ids still to restore, newest first; None: not asked yet
        self._saved: dict[str, tuple[ManagedMatch, int]] = {}  # id -> the match and its version when last written
        self._rows: dict[str, int] = {}  # id -> the hash of its row as this server last read or wrote it
        self._task: asyncio.Task[None] | None = None

    async def restore(self) -> bool:
        """Put every saved match back on the shared list, the newest first, other work running in between. True once
        done; False without a database. After an error, the next call goes on where this one stopped."""
        if not self._db.health_status()["connected"]:
            return False
        if self._left is None:
            self._left = await self._db.saved_match_ids()
            logger.info("restoring %d saved matches", len(self._left))
        while self._left:
            batch = self._left[:RESTORED_AT_ONCE]
            bodies = await self._db.load_saved_matches(batch)
            for match_id in batch:
                if match_id in bodies:
                    self._put_back(match_id, bodies[match_id])
                await asyncio.sleep(0)
            del self._left[:RESTORED_AT_ONCE]
        return True

    def _put_back(self, match_id: str, body: str) -> None:
        self._rows[match_id] = hash(body)
        try:
            self._matches.restored(PackedMatch.of(body))
        except Exception:  # one that cannot be read must not keep the others out
            logger.exception("saved match %s could not be restored", match_id)

    async def save(self) -> int:
        """Write the finished matches of the shared list that are new or have changed since they were last written;
        returns how many. A row another server wrote meanwhile is put back first, so the fuller version is kept."""
        written = 0
        for ids in batched([m.match_id for m in self._due()], SAVED_AT_ONCE):
            for match_id, body in (await self._db.load_saved_matches(list(ids))).items():
                if self._rows.get(match_id) != hash(body):
                    self._put_back(match_id, body)
            batch = [(m, m.version, match_to_json(m)) for m in self._due() if m.match_id in ids]
            await self._db.save_matches([(m.match_id, m.kickoff, body) for m, _, body in batch])
            self._saved.update((m.match_id, (m, version)) for m, version, _ in batch)
            self._rows.update((m.match_id, hash(body)) for m, _, body in batch)
            written += len(batch)
        return written

    def _due(self) -> list[ManagedMatch]:
        finished = (m for m in self._matches if m.status == "ft" and m.mode == "external")
        return [m for m in finished if self._matches.is_shared(m.match_id) and not self._is_saved(m)]

    def _is_saved(self, match: ManagedMatch) -> bool:
        last = self._saved.get(match.match_id)
        return last is not None and last[0] is match and last[1] == match.version

    async def _loop(self) -> None:
        while True:
            try:
                if await self.restore():
                    await self.save()
            except Exception:
                logger.exception("saving the match list failed; trying again in %.0f s", SAVE_EVERY_SECONDS)
            await asyncio.sleep(SAVE_EVERY_SECONDS)

    def start(self) -> None:
        # without the auto-sync nothing joins the shared list by itself (tests, a server with no feeds)
        if get_settings().enable_live_auto_sync and (self._task is None or self._task.done()):
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None


saved_matches = SavedMatches(live_match_manager.matches, db_service)
