"""Keeps a Render Free instance awake. Render stops one after 15 minutes without a request, and the live poller and the
prospective ledger stop with it (and miss every match until someone opens the app). With KEEP_AWAKE=true the app
requests its own health check through its public URL every `keep_awake_interval_seconds`, so the request reaches
Render's front door the way a visitor's does. The URL is KEEP_AWAKE_URL, else the RENDER_EXTERNAL_URL that Render sets
for a web service. Off by default and anywhere without such a URL.

An always-awake service uses about 744 of the workspace's 750 free instance hours in a 31-day month."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

HEALTH_PATH = "/api/v1/health"


def keep_awake_target() -> str | None:
    """The URL the app requests to keep itself awake, or None when keeping awake is off or there is no public URL."""
    settings = get_settings()
    base = (settings.keep_awake_url or settings.render_external_url).strip().rstrip("/")
    if not settings.keep_awake or not base:
        return None
    return base + HEALTH_PATH


class KeepAwake:
    """Background pinger; safe to start anywhere (it does nothing when keeping awake is off)."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport  # tests answer the requests themselves
        self._task: asyncio.Task[None] | None = None
        self.last_ok_utc: datetime | None = None
        self.failures_in_a_row = 0

    async def ping_once(self, client: httpx.AsyncClient, url: str) -> bool:
        try:
            ok = (await client.get(url)).status_code == 200
        except httpx.HTTPError:
            ok = False
        if ok:
            if self.failures_in_a_row:
                logger.info("keep-awake: %s answers again", url)
            self.last_ok_utc = datetime.now(UTC)
            self.failures_in_a_row = 0
        else:
            self.failures_in_a_row += 1
            if self.failures_in_a_row == 1:  # once per outage, not every interval
                logger.warning("keep-awake: %s did not answer; Render may stop the instance", url)
        return ok

    async def _loop(self, url: str) -> None:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True, transport=self._transport) as client:
            while True:
                await asyncio.sleep(get_settings().keep_awake_interval_seconds)
                await self.ping_once(client, url)

    def start(self) -> None:
        url = keep_awake_target()
        if url is None:
            if get_settings().keep_awake:
                logger.warning("keep-awake: KEEP_AWAKE is set but there is no public URL (KEEP_AWAKE_URL)")
            return
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop(url))

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def status(self) -> dict[str, Any]:
        return {
            "target": keep_awake_target(),
            "running": self._task is not None and not self._task.done(),
            "last_ok_utc": self.last_ok_utc.isoformat() if self.last_ok_utc else None,
            "failures_in_a_row": self.failures_in_a_row,
        }


keep_awake = KeepAwake()
