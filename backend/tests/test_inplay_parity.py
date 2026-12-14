"""Parity: the in-play model's vectorised `batch` (the fit's path, many rows at once) equals `TrajectoryEngine` (the
app's path, one state at a time) on checkpoints sampled from the bundled StatsBomb matches."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from app.engine import inplay_model
from app.engine.bayesian_live_stats import live_evidence
from app.services.live_feed_ingestor import _managed_from_statsbomb_bundle
from app.services.statsbomb_ingestor import load_bundled_statsbomb_dicts

BUNDLES = load_bundled_statsbomb_dicts()


def _checkpoints(total_minutes: int, added_time: int) -> list[float]:
    regulation = [0.0, 1.0, 15.0, 30.0, 44.5, 45.0, 52.3, 60.0, 75.0, 85.0, 89.9]
    if total_minutes > 90:
        regulation += [90.0, 95.0, 105.0, 118.0]
    full_end = float(total_minutes + added_time)
    return [*regulation, total_minutes + 0.5 * added_time, full_end - 0.1, full_end]


@pytest.mark.parametrize("bundle", BUNDLES, ids=[b["match_id"] for b in BUNDLES])
def test_batch_equals_trajectory_engine_on_bundled_matches(bundle: dict[str, Any]) -> None:
    mm = _managed_from_statsbomb_bundle(bundle)
    rows: list[dict[str, Any]] = []
    for minute in _checkpoints(mm.total_minutes, mm.added_time):
        mm.current_minute = minute
        eng = mm.build_engine()
        st = eng.infer_state_at_minute(minute, inclusive=True)
        # the observed state, plus red-card variants so the red-card factor is exercised on every match
        for reds in ((st.home_reds, st.away_reds), (st.home_reds + 1, st.away_reds), (st.home_reds, st.away_reds + 2)):
            rows.append({"engine": eng, "minute": minute, "g": (st.home_goals, st.away_goals), "r": reds})

    all_evidence = [live_evidence(r["engine"].live_stats) for r in rows]
    assert any(e is not None for e in all_evidence) and not all(e is not None for e in all_evidence)  # kick-off: none
    # one batch per match length the engines use (a 120-minute match is modelled as 90 minutes until 90')
    for total in sorted({r["engine"].total_minutes for r in rows}):
        _assert_batch_equals_engine([r for r in rows if r["engine"].total_minutes == total], total, mm.added_time)


def _assert_batch_equals_engine(rows: list[dict[str, Any]], total_minutes: int, added_time: int) -> None:
    def col(fn: Any, dtype: Any = np.float64) -> np.ndarray:
        return np.array([fn(r) for r in rows], dtype=dtype)

    evidence = [live_evidence(r["engine"].live_stats) for r in rows]
    present = np.array([e is not None for e in evidence])

    def ev(attr: str, empty: Any) -> np.ndarray:
        return np.array([getattr(e, attr) if e is not None else empty for e in evidence], dtype=np.float64)

    rates, mats = inplay_model.batch(
        inplay_model.fitted(),
        col(lambda r: r["engine"].lambda_home_pre),
        col(lambda r: r["engine"].lambda_away_pre),
        col(lambda r: r["minute"]),
        col(lambda r: r["g"][0], np.int64),
        col(lambda r: r["g"][1], np.int64),
        col(lambda r: r["r"][0], np.int64),
        col(lambda r: r["r"][1], np.int64),
        total_minutes=total_minutes,
        added_time=added_time,
        live=inplay_model.LiveEvidence(
            ev("xg_home", 0.0), ev("xg_away", 0.0), ev("possession_home", 50.0), ev("momentum_diffs", [0.0] * 5), present
        ),
    )

    for i, r in enumerate(rows):
        eng = r["engine"]
        one, mat = eng.evaluate(r["minute"], *r["g"], *r["r"], added_time=added_time)
        got = (rates.phi[i], rates.home[i], rates.away[i], rates.live_home[i], rates.live_away[i])
        assert got == pytest.approx((one.phi, one.home, one.away, one.live_home, one.live_away), abs=1e-9, rel=0)
        np.testing.assert_allclose(mats[i], mat, rtol=0, atol=1e-9)

        q = eng.query(r["minute"], *r["g"], *r["r"], added_time=added_time)
        h, d, a = inplay_model.outcome_probs(mats[i])
        assert (q.probabilities.home_win, q.probabilities.draw, q.probabilities.away_win) == pytest.approx(
            (h, d, a), abs=2e-6
        )
        np.testing.assert_allclose(np.array(q.score_matrix_11x11), mats[i], rtol=0, atol=6e-7)


def test_kickoff_outcome_probs_is_the_folded_grid_in_closed_form() -> None:
    rng = np.random.default_rng(7)
    lh, la = rng.uniform(0.05, 4.5, 400), rng.uniform(0.05, 4.0, 400)
    lh[:2], la[:2] = (1e-9, 30.0), (2.0, 25.0)  # a (near) zero rate and rates whose mass runs past the 10+ fold
    for rho in (-0.3, -0.0759, 0.0, 0.12):
        grids = inplay_model._remaining_goal_grids(np.maximum(1e-6, lh), np.maximum(1e-6, la), np.full(400, rho))
        fold = inplay_model._fold(np.zeros(400, dtype=np.int64))
        ref = inplay_model.outcome_probs(np.einsum("nik,nkl,njl->nij", fold, grids, fold))
        np.testing.assert_allclose(inplay_model.kickoff_outcome_probs(lh, la, rho), ref, atol=1e-12, rtol=0)
