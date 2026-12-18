"""ESPN's monthly scoreboards of the competitions the app follows, cached in `backend/.espn_replay_cache/` (one request
per competition and month returns all of its matches; files already there are kept).

Two readers:
- the fit (`fit_and_backtest.py`): the second-half stoppage of recent matches, from each finished match's final clock,
  for the served stoppage table (`STOPPAGE_FIT_MONTHS`, season 2024/25);
- the holdout report (`holdout_report.py`): the feed replay (`REPLAY_FIRST_MONTH` .. `REPLAY_LAST_MONTH`), which
  checks that table on the later months only.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

import httpx

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.engine.competitions import ESPN_SYNC_COMPETITIONS  # noqa: E402
from app.services.live_feed.espn import ESPN_SITE_PATH, espn_get  # noqa: E402

CACHE = BACKEND / ".espn_replay_cache"
REPLAY_FIRST_MONTH = (2024, 8)
REPLAY_LAST_MONTH = (2026, 6)
# the served second-half stoppage table is fitted on season 2024/25; the feed replay's stoppage checkpoints use only
# the matches after it
STOPPAGE_FIT_FIRST_MONTH = (2024, 8)
STOPPAGE_FIT_LAST_MONTH = (2025, 7)

_FINAL_CLOCK = re.compile(r"90'\+(\d+)'")


def months(first: tuple[int, int], last: tuple[int, int]) -> list[str]:
    """`YYYYMM` of every month from `first` to `last`, both included."""
    out, (y, m) = [], first
    while (y, m) <= last:
        out.append(f"{y}{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


STOPPAGE_FIT_MONTHS: tuple[str, ...] = tuple(months(STOPPAGE_FIT_FIRST_MONTH, STOPPAGE_FIT_LAST_MONTH))


async def collect(slugs: Sequence[str], months_: Sequence[str], cache: Path = CACHE) -> Counter[str]:
    """Download each competition's ESPN scoreboard of each month into `cache`; files already there are kept."""
    sem = asyncio.Semaphore(4)

    async def one(client: httpx.AsyncClient, slug: str, ym: str) -> str:
        path = cache / slug / f"{ym}.json"
        if path.exists():
            return "cached"
        async with sem:
            try:
                resp = await espn_get(client, f"{ESPN_SITE_PATH}/{slug}/scoreboard", params={"dates": ym, "limit": 500})
            except httpx.HTTPError:
                return "unreachable"
        if resp.status_code != 200:
            return f"http_{resp.status_code}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(resp.text, encoding="utf-8")
        return "downloaded"

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        return Counter(await asyncio.gather(*(one(client, s, ym) for s in slugs for ym in months_)))


def ensure_cached(months_: Sequence[str], cache: Path = CACHE) -> Counter[str]:
    """`collect` for every followed competition (only missing files are downloaded)."""
    return asyncio.run(collect([c.slug for c in ESPN_SYNC_COMPETITIONS], months_, cache))


def scoreboard_files(months_: Iterable[str], cache: Path = CACHE) -> list[Path]:
    """The cached scoreboards of these months, every competition."""
    wanted = set(months_)
    return [p for p in sorted(cache.glob("*/*.json")) if p.stem in wanted]


def final_stoppage(event: dict[str, Any]) -> float | None:
    """Second-half stoppage played in a finished ESPN match, from its final clock "90'+k'". The clock shows the
    minute under way, so k - 1 < stoppage <= k: the midpoint, k - 0.5. (Checked on Euro 2024 and Copa America 2024:
    of 73 matches with a final clock past 90', StatsBomb's stoppage was within k - 1 .. k, to a few seconds, in 72;
    the midpoint is 0.1 minute above it on average.)
    None when the match is not finished, went to extra time, or shows "90'" (no stoppage recorded)."""
    status = event.get("status") or {}
    if not (status.get("type") or {}).get("completed"):
        return None
    m = _FINAL_CLOCK.fullmatch(str(status.get("displayClock") or ""))
    if m is None or int(m.group(1)) < 1:
        return None
    return int(m.group(1)) - 0.5


def final_stoppages(months_: Iterable[str], cache: Path = CACHE) -> dict[str, float]:
    """`final_stoppage` of every finished match of these months, by ESPN event id (a match listed by two
    competitions or months counts once)."""
    out: dict[str, float] = {}
    for path in scoreboard_files(months_, cache):
        for event in json.loads(path.read_text(encoding="utf-8")).get("events") or []:
            s = final_stoppage(event)
            if s is not None:
                out.setdefault(str(event.get("id")), s)
    return out
