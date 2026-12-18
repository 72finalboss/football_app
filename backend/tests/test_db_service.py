"""The database layer on a hosted Postgres: connection strings as hosts hand them out, a failed connection that says
why, and ledgers too long for an IN list. With TEST_POSTGRES_URL set, the ledger tests also run on that Postgres."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert

from app.services.db_service import (
    DatabaseService,
    ProspectivePredictionRecord,
    ProspectiveResultRecord,
    _normalize_async_db_url,
)


@pytest.mark.parametrize(
    ("configured", "used"),
    [
        # Neon's connection string: libpq's sslmode becomes asyncpg's ssl, channel_binding is dropped
        (
            "postgresql://app:p%40ss@ep-x.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require",
            "postgresql+asyncpg://app:p%40ss@ep-x.ap-southeast-1.aws.neon.tech/neondb?ssl=require",
        ),
        ("postgres://app:pw@db.example.com:5432/ledger", "postgresql+asyncpg://app:pw@db.example.com:5432/ledger"),
        ("postgresql+asyncpg://app:pw@h/db?sslmode=verify-full", "postgresql+asyncpg://app:pw@h/db?ssl=verify-full"),
        # an explicit asyncpg option wins over the libpq one
        ("postgresql://app:pw@h/db?ssl=disable&sslmode=require", "postgresql+asyncpg://app:pw@h/db?ssl=disable"),
        ("postgresql://app:pw@h/db?application_name=liveprob", "postgresql+asyncpg://app:pw@h/db?application_name=liveprob"),
        ("sqlite:///./football_prob.db", "sqlite+aiosqlite:///./football_prob.db"),
        ("sqlite+aiosqlite:///./football_prob.db", "sqlite+aiosqlite:///./football_prob.db"),
    ],
)
def test_database_urls_as_hosts_hand_them_out_reach_the_async_drivers(configured: str, used: str) -> None:
    assert _normalize_async_db_url(configured) == used


def test_a_database_that_cannot_be_reached_is_logged_without_its_password(caplog: pytest.LogCaptureFixture) -> None:
    db = DatabaseService()
    with caplog.at_level(logging.ERROR, logger="app.services.db_service"):
        asyncio.run(db.init("postgresql://app:hunter2secret@127.0.0.1:1/ledger?sslmode=disable"))
    assert db.health_status() == {"connected": False, "dialect": "postgresql"}
    assert "Database unavailable at postgresql+asyncpg://app:***@127.0.0.1:1/ledger" in caplog.text
    assert "hunter2secret" not in caplog.text


def test_scoring_a_ledger_longer_than_an_in_list_allows(empty_db_url: str) -> None:
    """33,000 finished fixtures, more bind parameters than SQLite (32,766) or asyncpg (32,767) take in one query."""
    n = 33_000
    kickoff = datetime(2026, 1, 1, 15, 0, tzinfo=UTC)
    db = DatabaseService()

    async def scenario() -> tuple[int, int, int]:
        await db.init(empty_db_url)
        assert db._session_factory is not None
        probs = {"p_home": 0.5, "p_draw": 0.3, "p_away": 0.2, "base_p_home": 0.45, "base_p_draw": 0.3, "base_p_away": 0.25}
        async with db._session_factory() as session:
            await session.execute(
                insert(ProspectivePredictionRecord),
                [
                    {
                        "event_id": str(700_000 + i), "league_slug": "eng.1", "home_team": "H", "away_team": "A",
                        "kickoff_utc": kickoff, "predicted_at": kickoff - timedelta(hours=2), "lambda_home": 1.4,
                        "lambda_away": 1.1, "prior_source": "fallback", "model_version": "test", **probs,
                    }
                    for i in range(n)
                ],
            )
            await session.execute(
                insert(ProspectiveResultRecord),
                [
                    {
                        "event_id": str(700_000 + i), "kickoff_utc": kickoff, "recorded_at": kickoff + timedelta(hours=2),
                        "status_name": "STATUS_FULL_TIME", "home_goals_90": 1, "away_goals_90": 0, "outcome": 0,
                    }
                    for i in range(n)
                ],
            )
            await session.commit()
        pairs = await db.load_prospective_pairs()
        inplay = await db.load_prospective_inplay_pairs()
        counts = await db.count_prospective_rows()
        await db.close()
        return len(pairs), len(inplay), counts[0] + counts[1]

    assert asyncio.run(scenario()) == (n, 0, 2 * n)
