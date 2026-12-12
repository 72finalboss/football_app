"""StatsBomb-calibrated Geometric Logistic Shot xG Model for live Tap-on-Pitch shot logging."""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.engine.calibration_loader import get_calibrated_params
from app.schemas.match_schema import TeamSide

PITCH_LENGTH_M: float = 105.0
PITCH_WIDTH_M: float = 68.0
GOAL_WIDTH_M: float = 7.32


def shot_distance_angle(dx_m: float, dy_m: float) -> tuple[float, float]:
    """(distance to the goal centre, visible angle between the posts) for a shot dx_m metres out from the goal line and
    dy_m metres off the centre line; used by the fit (`scripts/fit_and_backtest.py`) and the app alike."""
    half_goal = GOAL_WIDTH_M / 2.0
    denom = dx_m * dx_m + dy_m * dy_m - half_goal * half_goal
    # atan2 keeps the right quadrant (angle > 90 degrees) for shots very close to the goal mouth
    return math.hypot(dx_m, dy_m), math.atan2(GOAL_WIDTH_M * dx_m, denom)


@dataclass(frozen=True)
class ShotGeometryResult:
    """Computed FIFA 105m x 68m shot geometry and calibrated expected-goal probability."""

    xg: float
    distance_m: float
    goal_angle_rad: float
    goal_angle_deg: float


def compute_shot_geometry_and_xg(
    x_norm: float,
    y_norm: float,
    team: TeamSide,
    is_header: bool = False,
    is_set_piece: bool = False,
    is_penalty: bool = False,
    under_pressure: bool = False,
) -> ShotGeometryResult:
    """
    Compute exact distance (meters), visible goal angle (radians/degrees), and logistic xG
    from normalized [0..100] x [0..100] pitch coordinates (Home attacks x -> 100, Away -> 0).

    Uses weights fitted via regularized MLE on 1,527 StatsBomb Open Data shots
    (out-of-sample Euro 2024 Brier = 0.0660, ROC-AUC = 0.7415).
    """
    cal = get_calibrated_params()
    xg_cfg = cal.get("shot_xg_logistic", {})

    if is_penalty:
        pen_xg = float(xg_cfg["penalty_conversion_rate"])
        # Penalty spot is 11.0m from goal center -> angle = 2 * atan(3.66 / 11.0)
        pen_angle = 2.0 * math.atan((GOAL_WIDTH_M / 2.0) / 11.0)
        return ShotGeometryResult(
            xg=round(pen_xg, 4),
            distance_m=11.0,
            goal_angle_rad=round(pen_angle, 4),
            goal_angle_deg=round(math.degrees(pen_angle), 1),
        )

    x_clamped = max(0.0, min(100.0, float(x_norm)))
    y_clamped = max(0.0, min(100.0, float(y_norm)))

    # Distance along length toward attacking goal line
    dist_pct_x = (100.0 - x_clamped) if team == "home" else x_clamped
    dx_m = (dist_pct_x / 100.0) * PITCH_LENGTH_M
    dy_m = (abs(y_clamped - 50.0) / 100.0) * PITCH_WIDTH_M
    distance_m, angle_rad = shot_distance_angle(dx_m, dy_m)

    weights = xg_cfg["weights"]
    feats = [
        1.0,
        distance_m,
        angle_rad,
        distance_m * angle_rad,
        1.0 if is_header else 0.0,
        1.0 if is_set_piece else 0.0,
        1.0 if under_pressure else 0.0,
    ]
    z = sum(float(w) * float(f) for w, f in zip(weights, feats, strict=False))
    prob = 1.0 / (1.0 + math.exp(-z)) if z >= 0 else math.exp(z) / (1.0 + math.exp(z))

    return ShotGeometryResult(
        xg=round(prob, 4),
        distance_m=round(distance_m, 2),
        goal_angle_rad=round(angle_rad, 4),
        goal_angle_deg=round(math.degrees(angle_rad), 1),
    )
