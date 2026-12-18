"""The pinger that keeps a Render Free instance awake (app/services/keep_awake.py)."""

from __future__ import annotations

import asyncio
import logging

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.services.keep_awake import KeepAwake, keep_awake_target


@pytest.fixture
def keep_awake_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    settings = get_settings()
    monkeypatch.setattr(settings, "keep_awake", False)
    monkeypatch.setattr(settings, "keep_awake_url", "")
    monkeypatch.setattr(settings, "render_external_url", "")
    monkeypatch.setattr(settings, "keep_awake_interval_seconds", 0.01)
    return settings


def test_keeping_awake_is_off_unless_asked_and_given_a_public_url(keep_awake_settings: Settings) -> None:
    keep_awake_settings.render_external_url = "https://liveprob-api.onrender.com/"
    assert keep_awake_target() is None  # not asked
    keep_awake_settings.keep_awake = True
    assert keep_awake_target() == "https://liveprob-api.onrender.com/api/v1/health"
    keep_awake_settings.keep_awake_url = "https://example.org"  # set by hand: wins over Render's
    assert keep_awake_target() == "https://example.org/api/v1/health"
    keep_awake_settings.keep_awake_url = keep_awake_settings.render_external_url = ""
    assert keep_awake_target() is None  # asked, but no URL


def test_render_sets_the_url_the_pinger_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KEEP_AWAKE", "true")
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://liveprob-api.onrender.com")
    settings = Settings(_env_file=None)
    assert settings.keep_awake and settings.render_external_url == "https://liveprob-api.onrender.com"


def test_the_pinger_requests_the_health_check_until_stopped(keep_awake_settings: Settings) -> None:
    keep_awake_settings.keep_awake = True
    keep_awake_settings.render_external_url = "https://liveprob-api.onrender.com"
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"status": "ok"})

    pinger = KeepAwake(transport=httpx.MockTransport(answer))

    async def scenario() -> int:
        pinger.start()
        assert pinger.status()["running"]
        await asyncio.sleep(0.2)
        await pinger.stop()
        after_stop = len(seen)
        await asyncio.sleep(0.05)
        return after_stop

    after_stop = asyncio.run(scenario())
    assert after_stop >= 3 and len(seen) == after_stop  # it pinged repeatedly, and not after stop()
    assert set(seen) == {"https://liveprob-api.onrender.com/api/v1/health"}
    status = pinger.status()
    assert not status["running"] and status["last_ok_utc"] is not None and status["failures_in_a_row"] == 0


def test_the_pinger_does_nothing_when_off(keep_awake_settings: Settings) -> None:
    pinger = KeepAwake(transport=httpx.MockTransport(lambda r: httpx.Response(200)))

    async def scenario() -> bool:
        pinger.start()
        return pinger.status()["running"]

    assert asyncio.run(scenario()) is False


def test_a_failed_ping_is_logged_once_per_outage(caplog: pytest.LogCaptureFixture) -> None:
    answers = iter([503, 503, "down", 200, 503])
    url = "https://liveprob-api.onrender.com/api/v1/health"

    def answer(request: httpx.Request) -> httpx.Response:
        a = next(answers)
        if a == "down":
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(int(a))

    pinger = KeepAwake()

    async def scenario() -> list[bool]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            return [await pinger.ping_once(client, url) for _ in range(5)]

    with caplog.at_level(logging.INFO, logger="app.services.keep_awake"):
        results = asyncio.run(scenario())
    assert results == [False, False, False, True, False]
    assert pinger.failures_in_a_row == 1
    assert caplog.text.count("did not answer") == 2  # the first outage (3 failures) and the second
    assert caplog.text.count("answers again") == 1


def test_the_health_check_reports_the_pinger(keep_awake_settings: Settings) -> None:
    from app.main import app

    with TestClient(app) as client:
        body = client.get("/api/v1/health").json()
    assert body["keep_awake"] == {"target": None, "running": False, "last_ok_utc": None, "failures_in_a_row": 0}
