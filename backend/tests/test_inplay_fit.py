"""The in-play fit (`scripts/fit_and_backtest.py`, plan 07 item 3): its likelihood is the served score matrix's, its
temperature scaling is the served one, its checkpoints use only what was known then, and the stoppage it serves comes
from ESPN's final clocks."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import espn_scoreboards as es  # noqa: E402
import fit_and_backtest as fb  # noqa: E402

from app.engine import inplay_model as im  # noqa: E402
from app.engine.fitted_params import StoppageRemaining, default_added_time  # noqa: E402
from app.engine.match_timeline import MatchTimeline, expected_stoppage  # noqa: E402
from app.schemas.match_schema import MatchEvent  # noqa: E402

UNSCALED = im.InPlayParams(**{**im.fitted().__dict__, "temperatures": (1.0, 1.0, 1.0)})
ERA = (4.01, StoppageRemaining(
    played_min=(0, 1, 2, 3), expected_remaining_min=(4.0, 3.0, 2.2, 1.4), matches_still_playing=(10, 9, 8, 5), p99_min=9.0
))


def test_the_fit_likelihood_is_the_served_score_matrix() -> None:
    """The fit can't drift from the app: its closed-form log P(final score) is the served matrix's cell, for any
    state (including the four Dixon-Coles cells and a rate of about 0)."""
    rng = np.random.default_rng(7)
    n = 2000
    lh, la = rng.uniform(0.0, 3.0, n), rng.uniform(0.0, 3.0, n)
    lh[:20] = 1e-10
    phi = rng.uniform(0.0, 1.0, n)
    gh, ga = rng.integers(0, 4, n), rng.integers(0, 4, n)
    fh, fa = gh + rng.integers(0, 3, n), ga + rng.integers(0, 3, n)
    fh[:20] = gh[:20]
    minute = rng.uniform(0.0, 95.0, n)
    mats = im.score_matrices(UNSCALED, lh, la, gh, ga, phi, minute)
    want = np.log(mats[np.arange(n), fh, fa])
    got = fb.final_score_log_lik(UNSCALED, lh, la, phi, gh, ga, fh, fa)
    np.testing.assert_allclose(got, want, rtol=0.0, atol=1e-12)


def test_the_fit_temperature_scaling_is_the_served_one() -> None:
    rng = np.random.default_rng(3)
    n = 300
    mats = im.score_matrices(
        UNSCALED, rng.uniform(0, 3, n), rng.uniform(0, 3, n), rng.integers(0, 3, n), rng.integers(0, 3, n),
        rng.uniform(0, 1, n), rng.uniform(0, 90, n),
    )
    temps = rng.uniform(0.7, 1.3, n)
    log_mats = np.where(mats > 0, np.log(np.where(mats > 0, mats, 1.0)), -np.inf).reshape(n, -1)
    got = np.exp(fb.log_scaled(log_mats, temps)).reshape(n, 11, 11)
    np.testing.assert_allclose(got, im._scaled(mats, temps), rtol=0.0, atol=1e-12)


def _snap(mid: int, p2_extra: float, events: list[MatchEvent], ft: tuple[int, int]) -> dict[str, Any]:
    return {
        "mid": mid, "ft_h": ft[0], "ft_a": ft[1], "p2_extra": p2_extra,
        "timeline": MatchTimeline.from_feed(events, regulation_minutes=90),
    }


def test_training_checkpoints_use_only_what_was_known_then() -> None:
    """90' + k exists only for a match still being played then; each checkpoint carries its era's expected stoppage
    (the mean before 90', the table after), never the stoppage played; the state is the timeline's at that minute."""
    late = MatchEvent(id="g", minute=90.0, added_minute=3, type="goal", team="away")
    snaps = [_snap(1, 3.6, [late], (0, 1)), _snap(2, 0.8, [], (0, 0))]
    rows = fb.inplay_rows(snaps, lambda sn: (1.4, 1.1), ERA)
    first = rows["mid"] == 1
    assert rows["minute"][first].tolist() == [*fb.INPLAY_CHECKPOINTS, 91.0, 92.0, 93.0]
    assert rows["minute"][~first].tolist() == list(fb.INPLAY_CHECKPOINTS)  # under a minute of stoppage: none
    by_minute = dict(zip(rows["minute"][first].tolist(), rows["added"][first].tolist(), strict=True))
    assert by_minute[45.0] == 4.0  # round(4.01)
    assert by_minute[92.0] == expected_stoppage(92.0, 90, era=ERA) == 4  # 2 played + 2.2 to come
    assert by_minute[93.0] == expected_stoppage(93.0, 90, era=ERA) == 4  # never ends before the minute
    assert rows["ga"][first].tolist()[-2:] == [0, 1]  # the 90'+3' goal is in from 93'
    assert (rows["fa"][first] == 1).all() and (rows["tc"][first] == 2).all()


def test_an_input_that_never_varies_gets_scale_one() -> None:
    rows = {
        "minute": np.array([10.0, 20.0, 30.0]),
        "live": np.array([True, True, True]),
        "mom_d": np.array([[1.0, 0.0], [3.0, 0.0], [2.0, 0.0]]),
    }
    assert fb.momentum_scales_of(rows) == (round(float(np.std([1.0, 3.0, 2.0])), 4), 1.0)


def test_the_fit_moves_the_temperatures_off_one() -> None:
    """The optimiser starts at T = 1, where the served scaling is flat (left as it is within 1e-4): the fit must
    still move. Data drawn from much less spread than the model claims want T < 1."""
    rng = np.random.default_rng(11)
    n = 600
    rows: dict[str, np.ndarray] = {
        "mid": np.arange(n), "minute": np.full(n, 30.0), "lh0": np.full(n, 1.4), "la0": np.full(n, 1.1),
        "gh": np.zeros(n, dtype=np.int64), "ga": np.zeros(n, dtype=np.int64), "rh": np.zeros(n, dtype=np.int64),
        "ra": np.zeros(n, dtype=np.int64), "added": np.full(n, 4.0), "live": np.zeros(n, dtype=bool),
        "h_xg": np.zeros(n), "a_xg": np.zeros(n), "poss_h": np.full(n, 50.0), "mom_d": np.zeros((n, 5)),
        "fh": np.where(rng.uniform(size=n) < 0.8, 1, 0), "fa": np.where(rng.uniform(size=n) < 0.8, 1, 0),
    }
    temps = fb._fit_temperatures(UNSCALED, rows, np.arange(n))
    assert temps[0] < 0.9 and temps[1] == pytest.approx(temps[0])  # 30' sits half-way between their knots
    assert temps[2] == 1.0  # no row after 45': left alone


@pytest.mark.parametrize(
    ("clock", "completed", "want"),
    [("90'+6'", True, 5.5), ("90'+1'", True, 0.5), ("90'", True, None), ("120'+2'", True, None), ("90'+6'", False, None)],
)
def test_the_stoppage_played_comes_from_espns_final_clock(clock: str, completed: bool, want: float | None) -> None:
    event = {"id": "1", "status": {"displayClock": clock, "type": {"completed": completed}}}
    assert es.final_stoppage(event) == want


def test_another_eras_stoppage_follows_the_served_rule() -> None:
    assert expected_stoppage(60.0, 90) == default_added_time()  # served: the recent matches' mean
    assert expected_stoppage(60.0, 90, era=ERA) == 4
    assert expected_stoppage(60.0, 90, era=ERA, at_least=7) == 7  # a feed's own figure still wins
    assert expected_stoppage(90.0, 90, era=ERA) == 4  # 0 played + 4.0 to come
    assert expected_stoppage(97.5, 90, era=ERA) == 9  # past the table: the last value carries on, 7.5 + 1.4
