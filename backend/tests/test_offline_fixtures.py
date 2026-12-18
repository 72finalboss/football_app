"""The offline TypeScript engine's inputs are generated from this backend: its copy of calibrated_params.json and the
golden fixtures its parity test replays must match what `scripts/sync_offline_engine.py` writes today. If this
fails, run `python scripts/sync_offline_engine.py` and commit the result."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sync_offline_engine as soe  # noqa: E402


def _mismatches(actual: Any, expected: Any, path: str = "$") -> list[str]:
    # libm differences between platforms may move the last bits of unrounded floats; stale fixtures move far more
    if isinstance(expected, float) or isinstance(actual, float):
        ok = isinstance(actual, (int, float)) and isinstance(expected, (int, float))
        return [] if ok and math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-12) else [f"{path}: {actual!r} != {expected!r}"]
    if isinstance(expected, dict):
        if not isinstance(actual, dict) or actual.keys() != expected.keys():
            return [f"{path}: keys differ"]
        return [m for k in expected for m in _mismatches(actual[k], expected[k], f"{path}.{k}")]
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return [f"{path}: length differs"]
        return [m for i, (a, e) in enumerate(zip(actual, expected, strict=True)) for m in _mismatches(a, e, f"{path}[{i}]")]
    return [] if actual == expected else [f"{path}: {actual!r} != {expected!r}"]


def test_frontend_calibrated_params_match_backend() -> None:
    backend = json.loads(soe.CAL_PATH.read_text(encoding="utf-8"))
    frontend = json.loads(soe.FRONTEND_PARAMS_PATH.read_text(encoding="utf-8"))
    assert frontend == backend


def test_committed_engine_fixtures_are_current() -> None:
    committed = json.loads(soe.FIXTURES_PATH.read_text(encoding="utf-8"))
    fresh = json.loads(soe.render_fixtures(soe.build_fixtures()))
    assert _mismatches(committed, fresh)[:20] == []


def test_committed_replay_fixtures_are_current() -> None:
    committed = json.loads(soe.REPLAY_FIXTURES_PATH.read_text(encoding="utf-8"))
    fresh = json.loads(soe.render_fixtures(soe.build_replay_fixtures()))
    assert _mismatches(committed, fresh)[:20] == []
