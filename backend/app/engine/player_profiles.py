"""Default player numbers when a feed gives a name and a position but no history: every value is a calibrated
StatsBomb training statistic (see `scripts/fit_and_backtest.py`), never a hand-picked rating."""

from __future__ import annotations

from app.engine.fitted_params import get_fitted_params


def position_xg_xa_per90(position: str | None) -> tuple[float, float]:
    """Mean xG / xA per 90 of players at this position in the training matches."""
    baselines = get_fitted_params().player_position_baselines
    blk = baselines.get(position) if position else None
    if blk is not None:
        return round(blk.xg_per90, 4), round(blk.xa_per90, 4)
    # Unknown position: minutes-weighted mean over all positions
    mins = sum(b.player_minutes for b in baselines.values())
    xg90 = sum(b.xg_per90 * b.player_minutes for b in baselines.values()) / mins
    xa90 = sum(b.xa_per90 * b.player_minutes for b in baselines.values()) / mins
    return round(xg90, 4), round(xa90, 4)


def default_penalty_conversion() -> float:
    """Penalty conversion rate in the training matches (in-game penalties)."""
    return get_fitted_params().shot_xg_logistic.penalty_conversion_rate


def default_keeper_save_share() -> float:
    """Share of shoot-out kicks saved by the keeper in the training matches."""
    return get_fitted_params().shootout.keeper_save_share


def default_profile_fields(position: str | None) -> dict[str, float]:
    xg90, xa90 = position_xg_xa_per90(position)
    return {
        "xg_per90": xg90,
        "xa_per90": xa90,
        "penalty_conversion": round(default_penalty_conversion(), 4),
        "gk_penalty_save_pct": round(default_keeper_save_share(), 4),
    }
