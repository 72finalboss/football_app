"""StatsBomb-calibrated Geometric Logistic Shot xG Model for live Tap-on-Pitch shot logging."""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.engine.calibration_loader import get_calibrated_params
from app.schemas.match_schema import TeamSide

PITCH_LENGTH_M: float = 105.0
PITCH_WIDTH_M: float = 68.0
GOAL_WIDTH_M: float = 7.32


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
        pen_xg = float(xg_cfg.get("penalty_conversion_rate", 0.76))
        # Penalty spot is 11.0m from goal center -> angle = 2 * atan(3.66 / 11.0)
        pen_angle = 2.0 * math.atan((GOAL_WIDTH_M / 2.0) / 11.0)
        return ShotGeometryResult(
            xg=round(max(0.65, min(0.85, pen_xg)), 4),
            distance_m=11.0,
            goal_angle_rad=round(pen_angle, 4),
            goal_angle_deg=round(math.degrees(pen_angle), 1),
        )

    x_clamped = max(0.0, min(100.0, float(x_norm)))
    y_clamped = max(0.0, min(100.0, float(y_norm)))

    # Distance along length toward attacking goal line
    dist_pct_x = (100.0 - x_clamped) if team == "home" else x_clamped
    dx_m = max(0.6, (dist_pct_x / 100.0) * PITCH_LENGTH_M)
    dy_m = (abs(y_clamped - 50.0) / 100.0) * PITCH_WIDTH_M
    distance_m = math.hypot(dx_m, dy_m)

    half_goal = GOAL_WIDTH_M / 2.0
    denom = dx_m * dx_m + dy_m * dy_m - half_goal * half_goal
    angle_rad = math.atan2(GOAL_WIDTH_M * dx_m, max(0.25, denom))
    angle_rad = max(0.01, min(math.pi, angle_rad))

    weights = xg_cfg.get(
        "weights",
        [-1.68193, -0.15159, 0.99429, 0.22047, -1.23896, 0.41138, -0.30226],
    )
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
    z_clamped = max(-20.0, min(20.0, z))
    prob = 1.0 / (1.0 + math.exp(-z_clamped))

    return ShotGeometryResult(
        xg=round(max(0.01, min(0.96, prob)), 4),
        distance_m=round(distance_m, 2),
        goal_angle_rad=round(angle_rad, 4),
        goal_angle_deg=round(math.degrees(angle_rad), 1),
    )
