"""Test-wide isolation: never write to the developer's real database or hit live-score providers. Also builds
variants of the committed fit (`fitted_block`)."""

from __future__ import annotations

import asyncio
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

# Must run before `app` is imported (settings are cached on first use)
_TEST_DB_DIR = Path(tempfile.mkdtemp(prefix="football_prob_tests_"))
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{(_TEST_DB_DIR / 'test.db').as_posix()}"
os.environ.setdefault("ENABLE_PROSPECTIVE_LEDGER", "false")
os.environ.setdefault("ENABLE_LIVE_AUTO_SYNC", "false")
os.environ.pop("FOOTBALL_DATA_API_TOKEN", None)
os.environ.pop("FOOTBALL_API_KEY", None)




@pytest.fixture(autouse=True, scope="session")
def _no_rating_downloads() -> Any:
    """Code that falls back on the process-wide pre-match prior gets one without ratings instead of downloading."""
    from app.services.prematch_prior import PreMatchPrior, set_prematch_prior

    set_prematch_prior(PreMatchPrior.offline())
    yield
    set_prematch_prior(None)


@pytest.fixture(autouse=True)
def _no_remembered_live_summaries() -> Any:
    """Each test starts with no remembered ESPN live summary, so no refresh asks a real scoreboard."""
    from app.services.live_feed import espn

    espn.forget_live_summaries()
    yield
    espn.forget_live_summaries()


@pytest.fixture
def empty_db_url(tmp_path: Path) -> str:
    """A database with no tables yet: SQLite in the test's folder, or the Postgres at TEST_POSTGRES_URL with every
    table of the app dropped (CI runs the database tests on both)."""
    postgres = os.environ.get("TEST_POSTGRES_URL")
    if not postgres:
        return f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}"
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from app.services.db_service import Base, _normalize_async_db_url

    async def drop_tables() -> None:
        engine = create_async_engine(_normalize_async_db_url(postgres), poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()

    asyncio.run(drop_tables())
    return postgres


@pytest.fixture
def fitted_block() -> Callable[[str, dict[str, Any]], Any]:
    """`fitted_block("club_prior", {"elo": {"cup_k": 40.0}})`: that block of the committed fit with the given fields
    replaced (changes to a nested block apply field by field), validated like the file."""
    from pydantic import BaseModel

    from app.engine.fitted_params import get_fitted_params

    def changed(block: BaseModel, changes: dict[str, Any]) -> dict[str, Any]:
        data = block.model_dump(exclude_unset=True)
        for key, value in changes.items():
            sub = getattr(block, key)
            data[key] = changed(sub, value) if isinstance(sub, BaseModel) else value
        return data

    def build(name: str, changes: dict[str, Any]) -> Any:
        block = getattr(get_fitted_params(), name)
        return type(block).model_validate(changed(block, changes))

    return build
