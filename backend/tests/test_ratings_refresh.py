"""When the pre-match ratings are downloaded again: once at a time, never on every request, and never lost because the
request that asked for them gave up."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import pytest

from app.services import prematch_prior
from app.services.prematch_prior import RefreshingIndex

HOUR = 3600.0


class _Clock:
    """Stands in for the module's `time`: moves only when told to."""

    def __init__(self) -> None:
        self.now = 1_000_000.0

    def monotonic(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    fake = _Clock()
    monkeypatch.setattr(prematch_prior, "time", fake)
    return fake


def _loader(answers: list[str | Exception], calls: list[int], seconds: float = 0.0) -> Callable[[], Awaitable[str]]:
    """A download that gives `answers` in turn (the last one again and again), counting its calls."""

    async def load() -> str:
        calls.append(1)
        answer = answers[min(len(calls), len(answers)) - 1]
        await asyncio.sleep(seconds)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return load


async def _settled() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


async def test_old_ratings_whose_refresh_fails_are_not_asked_for_on_every_request(clock: _Clock) -> None:
    calls: list[int] = []
    index = RefreshingIndex(_loader(["old", RuntimeError("down")], calls))
    assert await index.get() == "old"
    clock.now += 13 * HOUR
    for _ in range(20):  # the lobby and the poller keep asking
        assert await index.get() == "old"
        await _settled()
    assert len(calls) == 2  # the first load, and one failed refresh
    clock.now += 601.0
    assert await index.get() == "old"
    await _settled()
    assert len(calls) == 3


async def test_old_ratings_are_used_while_the_new_ones_load(clock: _Clock) -> None:
    calls: list[int] = []
    index = RefreshingIndex(_loader(["old", "new"], calls, seconds=0.05))
    await index.get()
    clock.now += 13 * HOUR
    assert await asyncio.wait_for(index.get(), 0.02) == "old"  # answered before the download is done
    await asyncio.sleep(0.1)
    assert await index.get() == "new"
    assert len(calls) == 2


async def test_a_request_that_gives_up_does_not_lose_the_download(clock: _Clock) -> None:
    calls: list[int] = []
    index = RefreshingIndex(_loader(["ratings"], calls, seconds=0.05))
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(index.get(), 0.01)  # the poller's deadline
    assert await index.get() == "ratings"
    assert len(calls) == 1


async def test_requests_at_the_same_time_share_one_download(clock: _Clock) -> None:
    calls: list[int] = []
    index = RefreshingIndex(_loader(["ratings"], calls, seconds=0.01))
    assert await asyncio.gather(*(index.get() for _ in range(10))) == ["ratings"] * 10
    assert len(calls) == 1


async def test_without_ratings_a_failed_download_is_tried_again_after_ten_minutes(
    clock: _Clock, caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[int] = []
    index = RefreshingIndex(_loader([RuntimeError("no club results downloaded"), "ratings"], calls))
    assert await index.get() is None
    assert await index.get() is None
    assert len(calls) == 1
    assert "no club results downloaded" in caplog.text
    clock.now += 601.0
    assert await index.get() == "ratings"


def test_an_index_used_from_a_second_event_loop_still_loads(clock: _Clock) -> None:
    """A loop that closed in the middle of a download (a script's `asyncio.run`) leaves nothing to wait for."""
    calls: list[int] = []
    index = RefreshingIndex(_loader(["ratings"], calls, seconds=0.02))

    async def give_up() -> None:
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(index.get(), 0.001)

    asyncio.run(give_up())
    assert asyncio.run(index.get()) == "ratings"
