"""How good predicted probabilities are beyond one score: calibration, its share of the Brier score, and hard metrics."""

from __future__ import annotations

import math
from typing import Any

import compare_ml_algorithms as cm
import numpy as np
from scipy.special import expit

Z95 = 1.959963984540054
RESULTS = ("home", "draw", "away")


def wilson(hits: float, n: int) -> tuple[float, float]:
    """95% Wilson interval of a share."""
    share, d = hits / n, 1 + Z95**2 / n
    centre = (share + Z95**2 / (2 * n)) / d
    half = Z95 * math.sqrt(share * (1 - share) / n + Z95**2 / (4 * n * n)) / d
    return centre - half, centre + half


def recalibration(p: np.ndarray, hit: np.ndarray) -> dict[str, float] | None:
    """Logistic regression of the outcome on logit(p), by Newton's method. Slope 1 and intercept 0 are perfect; a slope
    below 1 means the forecasts are too bold, above 1 too timid. None when every forecast is the same."""
    p = np.clip(p, 1e-6, 1 - 1e-6)
    A = np.column_stack([np.ones_like(p), np.log(p / (1 - p))])
    if A[:, 1].std() < 1e-9:
        return None

    def loss(b: np.ndarray) -> float:
        z = A @ b
        return float(np.sum(np.logaddexp(0.0, z) - hit * z))

    b = np.array([0.0, 1.0])
    for _ in range(100):
        mu = expit(A @ b)
        H = (A * (mu * (1 - mu))[:, None]).T @ A
        step = np.linalg.solve(H, A.T @ (hit - mu))
        while loss(b + step) > loss(b) + 1e-9 and np.abs(step).max() > 1e-12:
            step /= 2  # a full step overshoots when forecasts are extreme (naive Bayes)
        b = b + step
        if np.abs(step).max() < 1e-12:
            break
    se = np.sqrt(np.diag(np.linalg.inv(H)))
    return {"slope": round(float(b[1]), 4), "slope_se": round(float(se[1]), 4), "intercept": round(float(b[0]), 4), "intercept_se": round(float(se[0]), 4)}


def bins(p: np.ndarray, hit: np.ndarray, n_bins: int = 10) -> list[dict[str, Any]]:
    """Matches sorted by predicted probability and cut into groups of equal size: predicted against observed."""
    out = []
    for idx in np.array_split(np.argsort(p, kind="stable"), n_bins):
        low, high = wilson(float(hit[idx].sum()), len(idx))
        out.append({"n": len(idx), "predicted": float(p[idx].mean()), "observed": float(hit[idx].mean()), "low": low, "high": high})
    return out


def hard_metrics(y: np.ndarray, p: np.ndarray, beta: float = 2.0) -> dict[str, Any]:
    """Accuracy, the confusion matrix (rows: actual), and precision, recall, false-positive rate, F1 and F2 when the
    likeliest result is taken as the prediction."""
    m = np.zeros((3, 3), dtype=int)
    np.add.at(m, (y, p.argmax(1)), 1)
    tp, actual, called = np.diag(m).astype(float), m.sum(1).astype(float), m.sum(0).astype(float)

    def ratio(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        return np.divide(a, b, out=np.zeros(3), where=b > 0)

    precision, recall = ratio(tp, called), ratio(tp, actual)
    metrics = {
        "precision": precision, "recall": recall, "false_positive_rate": ratio(called - tp, m.sum() - actual),
        "f1": ratio(2 * precision * recall, precision + recall),
        "f2": ratio((1 + beta**2) * precision * recall, beta**2 * precision + recall),
    }  # fmt: skip
    return {
        "accuracy": round(float(tp.sum() / m.sum()), 4),
        "confusion": m.tolist(),
        "by_result": {r: {k: round(float(v[i]), 4) for k, v in metrics.items()} for i, r in enumerate(RESULTS)},
        "macro": {k: round(float(v.mean()), 4) for k, v in metrics.items()},
        "weighted": {k: round(float((v * actual).sum() / actual.sum()), 4) for k, v in metrics.items()},
    }


def profile(p: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    """Scores, hard metrics, and per result: slope, average gap between predicted and observed (ECE) and the 10 groups.

    Murphy's decomposition: Brier = uncertainty - resolution + reliability (approximately, within groups). Reliability is
    the part lost to miscalibration; resolution is what telling matches apart gains."""
    p = np.clip(p, 1e-12, 1.0)
    p = p / p.sum(1, keepdims=True)
    by_result: dict[str, Any] = {}
    reliability = resolution = uncertainty = 0.0
    for c, name in enumerate(RESULTS):
        hit = (y == c).astype(float)
        rate = float(hit.mean())
        groups = bins(p[:, c], hit)
        w = np.array([g["n"] for g in groups]) / len(y)
        gap = np.array([g["predicted"] - g["observed"] for g in groups])
        spread = np.array([g["observed"] - rate for g in groups])
        reliability += float((w * gap**2).sum())
        resolution += float((w * spread**2).sum())
        uncertainty += rate * (1 - rate)
        by_result[name] = {
            "mean_predicted": round(float(p[:, c].mean()), 5), "observed_rate": round(rate, 5), "ece": round(float((w * abs(gap)).sum()), 5),
            "recalibration": recalibration(p[:, c], hit), "groups": [{k: v if k == "n" else round(v, 5) for k, v in g.items()} for g in groups],
        }  # fmt: skip
    return {
        "n": len(y), "scores": cm.score(p, y), "hard": hard_metrics(y, p),
        "average_ece": round(float(np.mean([v["ece"] for v in by_result.values()])), 5),
        "brier_parts": {"uncertainty": round(uncertainty, 5), "resolution": round(resolution, 5), "reliability": round(reliability, 5)},
        "by_result": by_result,
    }  # fmt: skip


def alerts(p: np.ndarray, hit: np.ndarray, alert: np.ndarray, beta: float = 2.0) -> dict[str, float]:
    """How good a yes/no alert is: lift is its precision over the overall rate."""
    tp, n, positives = float((alert & hit).sum()), float(alert.sum()), float(hit.sum())
    precision, recall = tp / n if n else 0.0, tp / positives
    f = (1 + beta**2) * precision * recall / (beta**2 * precision + recall) if tp else 0.0
    return {"alerts": int(n), "rate": round(n / len(p), 4), "precision": round(precision, 4), "lift": round(precision / (positives / len(p)), 2),
            "recall": round(recall, 4), "f2": round(f, 4)}  # fmt: skip
