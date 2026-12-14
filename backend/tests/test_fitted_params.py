"""The committed fit validates into `FittedParams` and round-trips; a removed, unknown or renamed key, or a missing
file, fails loudly instead of falling back to stale numbers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.engine import fitted_params
from app.engine.fitted_params import FITTED_PARAMS_PATH, FittedParams, get_fitted_params, reload_fitted_params
from app.main import app


def _committed() -> dict[str, Any]:
    return json.loads(FITTED_PARAMS_PATH.read_text(encoding="utf-8"))


def test_committed_fit_validates_and_round_trips() -> None:
    raw = _committed()
    fp = FittedParams.model_validate(raw)
    dumped = fp.model_dump(mode="json", exclude_unset=True)
    assert dumped == raw
    assert FittedParams.model_validate(dumped) == fp
    assert get_fitted_params() == fp
    assert get_fitted_params() is get_fitted_params()


def test_removed_required_key_fails() -> None:
    raw = _committed()
    del raw["dixon_coles_rho"]
    with pytest.raises(ValidationError):
        FittedParams.model_validate(raw)
    raw = _committed()
    del raw["club_prior"]["season_fallback"]["k_team"]
    with pytest.raises(ValidationError):
        FittedParams.model_validate(raw)


def test_unknown_or_renamed_top_level_key_fails() -> None:
    raw = _committed()
    raw["dixon_coles_rho_v2"] = raw["dixon_coles_rho"]
    with pytest.raises(ValidationError):
        FittedParams.model_validate(raw)
    raw = _committed()
    raw["dc_rho"] = raw.pop("dixon_coles_rho")
    with pytest.raises(ValidationError):
        FittedParams.model_validate(raw)


def test_missing_or_invalid_file_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bad = tmp_path / "calibrated_params.json"
    bad.write_text(json.dumps({**_committed(), "unknown_key": 1}), encoding="utf-8")
    try:
        with monkeypatch.context() as m:
            m.setattr(fitted_params, "FITTED_PARAMS_PATH", tmp_path / "missing.json")
            with pytest.raises(FileNotFoundError):
                reload_fitted_params()
            m.setattr(fitted_params, "FITTED_PARAMS_PATH", bad)
            with pytest.raises(ValidationError):
                reload_fitted_params()
    finally:
        reload_fitted_params()
    assert get_fitted_params().dixon_coles_rho == _committed()["dixon_coles_rho"]


def test_calibration_report_serves_the_fitted_values() -> None:
    raw = _committed()
    with TestClient(app) as client:
        resp = client.get("/api/v1/model/calibration")
    assert resp.status_code == 200
    body = resp.json()
    assert body["dixon_coles_rho"] == raw["dixon_coles_rho"]
    assert body["bayesian_prior_kappa"] == raw["bayesian_prior_kappa"]
    assert body["shot_xg_brier"] == raw["shot_xg_logistic"]["out_of_sample_brier"]
    assert body["formation_postures"] == raw["formation_postures"]
