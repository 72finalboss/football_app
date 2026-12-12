"""Test-wide isolation: never write to the developer's real database or hit live-score providers."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

# Must run before `app` is imported (settings are cached on first use)
_TEST_DB_DIR = Path(tempfile.mkdtemp(prefix="football_prob_tests_"))
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{(_TEST_DB_DIR / 'test.db').as_posix()}"
os.environ.setdefault("ENABLE_PROSPECTIVE_LEDGER", "false")
os.environ.setdefault("ENABLE_LIVE_AUTO_SYNC", "false")
os.environ.pop("FOOTBALL_DATA_API_TOKEN", None)
os.environ.pop("FOOTBALL_API_KEY", None)
