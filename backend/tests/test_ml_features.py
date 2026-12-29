"""The 39 pre-match features and the training loop never see a later result. Made-up matches; no raw data is needed."""

from __future__ import annotations

import json
import math
import sys
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import compare_ml_algorithms as cm  # noqa: E402
from process import features, summary, train  # noqa: E402
from process.common import StepFailed  # noqa: E402

from app.engine.club_ratings import ClubResult, team_id  # noqa: E402

CLUBS = {"Alpha": 0.5, "Beta": 0.2, "Gamma": 0.0, "Delta": -0.2, "Epsilon": -0.3, "Zeta": -0.45}


def _league(seasons: int = 3) -> list[ClubResult]:
    """Every club plays every other home and away each season, one match a week from August."""
    rng = np.random.default_rng(3)
    first, *rest = CLUBS
    weeks = []
    for w in range(5):
        ring = rest[w:] + rest[:w]
        weeks.append([(first, ring[0]), (ring[1], ring[4]), (ring[2], ring[3])])
    weeks += [[(a, h) for h, a in week] for week in weeks]
    out = []
    for s in range(seasons):
        for i, (h, a) in enumerate(f for week in weeks for f in week):
            goals = rng.poisson([math.exp(0.3 + CLUBS[h] - CLUBS[a]), math.exp(0.05 + CLUBS[a] - CLUBS[h])])
            sot = goals + rng.poisson(3, 2)
            shots = sot + rng.poisson(6, 2)
            out.append(ClubResult(date(2016 + s, 8, 6) + timedelta(days=7 * (i // 3)), team_id("E0", h), team_id("E0", a), int(goals[0]), int(goals[1]), "E0",
                                  home_shots=int(shots[0]), away_shots=int(shots[1]), home_sot=int(sot[0]), away_sot=int(sot[1])))  # fmt: skip
    return out


def _extra(results: list[ClubResult]) -> dict[Any, Any]:
    return {(r.match_date.toordinal(), r.home, r.away): (float(r.home_shots or 0), float(r.away_shots or 0), float(r.home_sot or 0), float(r.away_sot or 0), None) for r in results}


@pytest.fixture(scope="module")
def league() -> tuple[list[ClubResult], dict[str, np.ndarray]]:
    results = _league()
    return results, cm.build_features(cm.index_of(results, {}), _extra(results))


def _rebuilt(results: list[ClubResult], day: int) -> dict[str, np.ndarray]:
    known, extra = features.as_known_on(day, results, _extra(results))
    return cm.build_features(cm.index_of(known, {}), extra, date.fromordinal(day), date.fromordinal(day + 1))


def test_a_row_is_the_same_without_any_later_result(league: tuple[list[ClubResult], dict[str, np.ndarray]]) -> None:
    results, full = league
    days = np.unique(full["day"]).tolist()
    assert len(full["y"]) > 60 and len(days) > 20
    for day in days[::3]:
        d = features.compare_day(day, _rebuilt(results, day), full)
        assert d["matches"] == int((full["day"] == day).sum()) and d["features"] == 0 and d["app_lambda"] < features.SOLVER


def test_the_leak_check_does_find_a_leak(league: tuple[list[ClubResult], dict[str, np.ndarray]]) -> None:
    """The same comparison against a matrix that was built with one result of the past few days changed."""
    results, _ = league
    changed = list(results)
    last_season = [i for i, r in enumerate(results) if r.match_date.year == 2018]
    k = last_season[len(last_season) // 2]
    changed[k] = replace(results[k], home_score=results[k].home_score + 4)
    leaky = cm.build_features(cm.index_of(changed, {}), _extra(changed))
    after = [d for d in np.unique(leaky["day"]).tolist() if d > results[k].match_date.toordinal()]
    found = [features.compare_day(d, _rebuilt(results, d), leaky) for d in after]
    assert any(d["features"] > 0.1 for d in found) and any(d["app_lambda"] > features.SOLVER for d in found)


def test_a_days_own_results_are_replaced_and_later_ones_removed() -> None:
    results = _league(1)
    day = results[10].match_date.toordinal()
    known, extra = features.as_known_on(day, results, _extra(results))
    assert max(r.match_date.toordinal() for r in known) == day == max(k[0] for k in extra)
    assert all((r.home_score, r.away_score) == (9, 0) for r in known if r.match_date.toordinal() == day)
    assert [r for r in known if r.match_date.toordinal() < day] == [r for r in results if r.match_date.toordinal() < day]


def test_form_features_by_hand(league: tuple[list[ClubResult], dict[str, np.ndarray]]) -> None:
    results, full = league
    r = max(results, key=lambda r: (r.match_date, r.home))  # rows are in this order
    earlier = [q for q in results if q.match_date < r.match_date and r.home in (q.home, q.away)][-5:]
    scored = [q.home_score if q.home == r.home else q.away_score for q in earlier]
    row = dict(zip(cm.FEATURE_NAMES, full["X"][-1], strict=True))
    assert row["home_gf5"] == pytest.approx(np.mean(scored))
    assert row["home_log_rest_days"] == pytest.approx(math.log1p((r.match_date - earlier[-1].match_date).days))
    assert row["home_tier_change"] == 0


# -------------------------------------------------------------------------------- filling, scaling and refitting


def _made_up_data(seed: int = 0) -> cm.Data:
    rng = np.random.default_rng(seed)
    seasons = np.repeat(np.arange(2011, 2020), 120)
    X = rng.normal(size=(len(seasons), 4))
    X[rng.random(X.shape) < 0.1] = np.nan
    yh, ya = rng.poisson(1.5, len(seasons)).astype(float), rng.poisson(1.1, len(seasons)).astype(float)
    return cm.Data({"form_elo": X}, np.where(yh > ya, 0, np.where(yh == ya, 1, 2)), yh, ya, seasons)


def test_filling_and_scaling_learn_from_the_training_rows_only() -> None:
    pytest.importorskip("sklearn")
    X = _made_up_data().X["form_elo"]
    prep = cm._prep().fit(X[:200])
    assert prep[0].statistics_ == pytest.approx(np.nanmedian(X[:200], axis=0))
    filled = np.where(np.isnan(X[:200]), np.nanmedian(X[:200], axis=0), X[:200])
    assert prep[1].mean_[:4] == pytest.approx(filled.mean(0)) and prep[1].scale_[:4] == pytest.approx(filled.std(0))


@pytest.mark.parametrize("name", ["multinomial_logistic", "ordered_logit", "poisson_regression_dc", "k_nearest_neighbours"])
def test_a_forecast_does_not_change_when_its_own_season_or_later_ones_do(name: str) -> None:
    pytest.importorskip("sklearn")
    d = _made_up_data()
    make = cm.model_grid(-0.05)[name][1][0][1]
    before, _ = cm.forecast_test_seasons(d, d.X["form_elo"], make)
    late = d.seasons >= 2018
    changed = d._replace(y=np.where(late, 1, d.y), yh=np.where(late, 9.0, d.yh), ya=np.where(late, 9.0, d.ya))
    F = d.X["form_elo"].copy()
    F[d.seasons == 2019] *= 50  # rows of the last season must not reach any scaler used before it
    after, _ = cm.forecast_test_seasons(changed, F, make)
    season = d.seasons[d.test]
    assert np.array_equal(before[season <= 2018], after[season <= 2018])
    assert not np.array_equal(before[season == 2019], after[season == 2019])


def test_settings_are_chosen_without_the_test_seasons() -> None:
    pytest.importorskip("sklearn")
    d = _made_up_data()
    options = cm.model_grid(-0.05)["multinomial_logistic"][1]
    changed = d._replace(y=np.where(d.test, 1, d.y))
    assert cm.choose_setting(d, d.X["form_elo"], options)[3] == cm.choose_setting(changed, d.X["form_elo"], options)[3]


# --------------------------------------------------------------------------------------- versions and the record


def test_only_real_code_changes_change_the_code_version(tmp_path: Path) -> None:
    def version(text: str) -> str:
        path = tmp_path / "m.py"
        path.write_text(text, encoding="utf-8")
        return cm.code_version(path)

    base = version("def f(x):\n    \"\"\"Old.\"\"\"\n    return x + 1\n")
    assert version("def f(x):  # comment\n    \"\"\"New words.\"\"\"\n\n    return x + 1\n") == base
    assert version("def f(x):\n    return x + 2\n") != base


def test_any_changed_input_makes_a_new_version() -> None:
    inputs = {"results": "a", "aliases": "b", "code": "c"}
    assert len({cm.version_of(inputs), *(cm.version_of(inputs | {k: "changed"}) for k in inputs)}) == 4


def test_a_run_with_nothing_left_to_train_still_reports_the_best_models(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rng, seasons = np.random.default_rng(1), np.repeat(np.arange(2012, 2018), 20)
    n, test = len(seasons), seasons >= 2016
    data = {"X": np.zeros((n, 39)), "stack": np.zeros((n, 2)), "y": rng.integers(0, 3, n), "yh": np.zeros(n), "ya": np.zeros(n),
            "day": np.array([date(s, 9, 1).toordinal() for s in seasons]), "odds": np.full((n, 3), 1 / 3)}  # fmt: skip
    forecasts = {name: rng.dirichlet([5, 5, 5], test.sum()) for name in ("a", "b", "c", "d")}
    monkeypatch.setattr(cm, "FEATURE_CACHE", tmp_path / "features.npz")
    monkeypatch.setattr(cm, "CHECKPOINT", tmp_path / "forecasts.npz")
    monkeypatch.setattr(cm, "REPORT_OUT", tmp_path / "report.json")
    monkeypatch.setattr(cm, "load_or_build_features", lambda: (data, cm.get_fitted_params(), "key"))
    monkeypatch.setattr(cm, "feature_inputs", dict)
    monkeypatch.setattr(cm, "model_inputs", lambda _key: {"code": "same"})
    monkeypatch.setattr(cm, "run_record", lambda _started: {})  # asks for the version of xgboost, which the tests do not install
    monkeypatch.setattr(cm, "model_runs", lambda _rho: dict.fromkeys(forecasts))
    version = cm.version_of({"code": "same"})
    np.savez(cm.FEATURE_CACHE, seconds=1)
    np.savez(cm.CHECKPOINT, model_key=version, **forecasts)
    models = {name: {"test": cm.score(p, data["y"][test])} for name, p in forecasts.items()}
    cm.REPORT_OUT.write_text(json.dumps({"model_key": version, "run": {}, "models": models}), encoding="utf-8")
    cm.main()
    report = json.loads(cm.REPORT_OUT.read_text(encoding="utf-8"))
    ranked = sorted(models, key=lambda name: models[name]["test"]["log_loss"])
    assert list(report["per_season_log_loss"]) == ["app_prior", *ranked[:2]]
    assert list(report["bookmaker_reference"]) == ["n_matches", "closing_odds", "app_prior", *ranked[:3]]


def test_every_column_has_an_entry_and_a_wrong_value_is_found() -> None:
    good = np.array([[(features.column(n).low + features.column(n).high) / 2 for n in features.ALL]])
    assert features.out_of_range(good) == []
    points, gap = good.copy(), good.copy()
    points[0, features.ALL.index("home_pts5")] = 3.5
    gap[0, features.ALL.index("elo_diff")] = np.nan
    assert "home_pts5" in features.out_of_range(points)[0] and "elo_diff" in features.out_of_range(np.vstack([good, gap]))[0]


def test_the_protocol_in_the_code_is_the_recorded_one() -> None:
    pytest.importorskip("sklearn")
    recorded = json.loads(train.PROTOCOL.read_text(encoding="utf-8"))
    train.check_protocol(train.current_protocol(), recorded)
    with pytest.raises(StepFailed, match="seed"):
        train.check_protocol(train.current_protocol() | {"seed": 1}, recorded)


def test_features_from_other_files_than_the_recorded_ones_stop_the_training() -> None:
    manifest = {"sources": {"football_data": {"sha256": "abcdef"}, "openfootball_cups": {"sha256": "123456"}}}
    train.check_data({"results": "abc", "cups": "123"}, manifest)
    with pytest.raises(StepFailed, match="football_data"):
        train.check_data({"results": "abd", "cups": "123"}, manifest)


def test_reports_that_disagree_are_found() -> None:
    files = {"results": "abc", "cups": "123"}
    r: dict[str, dict[str, Any]] = {
        "sources": {"sources": {"football_data": {"sha256": "abcdef"}, "openfootball_cups": {"sha256": "123456"}}},
        "checks": {"funnel": [{"matches": 12}, {"matches": 10}], "espn": {"used": 5}},
        "eda": {"matches": 10, "train_matches": 6, "live": {"espn": {"matches": 5}}},
        "features": {"matches": {"train": 6, "validation": 1, "test": 3}, "feature_key": "k", "feature_inputs": files},
        "train": {"matches": {"train": 6, "validation": 1, "test": 3}, "feature_key": "k", "feature_inputs": files},
        "evaluate": {"n_test": 3, "feature_key": "k"},
    }
    assert summary.disagreements(r) == []
    assert "feature version" in summary.disagreements(r | {"evaluate": {"n_test": 3, "feature_key": "old"}})[0]
    assert "matches used" in summary.disagreements(r | {"checks": {"funnel": [{"matches": 11}], "espn": {"used": 5}}})[0]
