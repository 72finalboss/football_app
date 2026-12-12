"""Default player numbers when a feed gives a name and a position but no history: every value is a calibrated
StatsBomb training statistic (see `scripts/fit_and_backtest.py`), never a hand-picked rating."""

from __future__ import annotations

from typing import Any

from app.engine.calibration_loader import get_calibrated_params


def _position_block(position: str) -> dict[str, Any]:
    baselines: dict[str, dict[str, Any]] = get_calibrated_params()["player_position_baselines"]
    if position in baselines:
        return baselines[position]
    # Unknown position: minutes-weighted mean over all positions
    mins = sum(float(b["player_minutes"]) for b in baselines.values())
    return {
        key: sum(float(b[key]) * float(b["player_minutes"]) for b in baselines.values()) / mins
        for key in ("xg_per90", "xa_per90")
    }


def position_xg_xa_per90(position: str) -> tuple[float, float]:
    """Mean xG / xA per 90 of players at this position in the training matches."""
    blk = _position_block(position)
    return round(float(blk["xg_per90"]), 4), round(float(blk["xa_per90"]), 4)


def default_penalty_conversion() -> float:
    """Penalty conversion rate in the training matches (in-game penalties)."""
    return float(get_calibrated_params()["shot_xg_logistic"]["penalty_conversion_rate"])


def default_keeper_save_share() -> float:
    """Share of shoot-out kicks saved by the keeper in the training matches."""
    return float(get_calibrated_params()["shootout"]["keeper_save_share"])


def default_profile_fields(position: str) -> dict[str, float]:
    xg90, xa90 = position_xg_xa_per90(position)
    return {
        "xg_per90": xg90,
        "xa_per90": xa90,
        "penalty_conversion": round(default_penalty_conversion(), 4),
        "gk_penalty_save_pct": round(default_keeper_save_share(), 4),
    }
