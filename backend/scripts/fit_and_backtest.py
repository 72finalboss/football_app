"""StatsBomb / Hudl Open Data calibration, backtest and bundler.

Downloads event and lineup streams from Hudl/StatsBomb Open Data (Big-5 domestic leagues and major international
tournaments), streams each match to keep memory low, fits all quantitative sub-models via SciPy MLE / regularized
logistic regression, evaluates strictly out-of-sample (Euro 2024 + Copa America 2024 + AFCON 2023 + UCL Finals)
and logs:
  - Exact Score Accuracy (Top-1 / Top-3 Pre-match & In-Play + Minute Checkpoints)
  - Goal MAE, 1X2 Multiclass Brier, Log-Loss, RPS (Ranked Probability Score), ECE
  - Macro F1, Weighted F1 & Macro OvR ROC-AUC (Overall & In-Play)
  - Geometric Shot xG ROC-AUC, PR-AUC, F1-Max & Brier
National-team matches (World Cup, Euro, Copa América, AFCON) use leak-free pre-match priors from an
Elo x time-decayed Poisson GLM blend over full-international results strictly before kickoff
(`app/engine/international_ratings.py`); club matches keep the leave-one-out competition-season xG prior.

Exports:
  1. `backend/app/engine/calibrated_params.json` (validated against `FittedParams` in `app/engine/fitted_params.py` first)
  2. Flagship bundles under `backend/app/data/statsbomb_bundled/*.json`
"""

from __future__ import annotations

import csv
import gc
import io
import itertools
import json
import math
import subprocess
import sys
from collections import defaultdict
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any, NamedTuple

import httpx
import numpy as np
from scipy.optimize import minimize, minimize_scalar
from scipy.special import logsumexp

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.engine import inplay_model  # noqa: E402
from app.engine.bayesian_live_stats import live_evidence, momentum_diffs  # noqa: E402
from app.engine.club_ratings import (  # noqa: E402
    ADJUST_GROUPS,
    ALL_DIVISIONS,
    CUP_FIRST_SEASON,
    CUP_HOST_LEAGUE,
    EXTRA_LEAGUES,
    MAIN_DIVISIONS,
    OPENFOOTBALL_CUP_FILES,
    OPENFOOTBALL_TO_DIVISION,
    ClubInputs,
    ClubPriorConfig,
    ClubRatingsIndex,
    ClubResult,
    CupFixture,
    SeasonFallbackConfig,
    adjustment_terms,
    football_data_url,
    is_cup_only_team,
    learn_aliases_from_fixtures,
    openfootball_cup_url,
    parse_football_data_csv,
    parse_openfootball_cup_txt,
    resolve_cup_fixtures,
    season_code,
    season_walkforward_lambdas,
    season_walkforward_lambdas_series,
    shot_threshold,
)
from app.engine.club_ratings import fit_elo_link as fit_club_elo_link  # noqa: E402
from app.engine.competitions import (  # noqa: E402
    COMPETITIONS,
    ESPN_SYNC_COMPETITIONS,
    by_statsbomb,
    is_national_team_competition,
)
from app.engine.fitted_params import FittedParams, StoppageRemaining  # noqa: E402
from app.engine.international_ratings import (  # noqa: E402
    InternationalPriorConfig,
    InternationalRatingsIndex,
    elo_lambdas,
    fit_elo_lambda_coefs,
    parse_international_results_csv,
)
from app.engine.match_timeline import MatchTimeline, expected_stoppage, parse_statsbomb_events  # noqa: E402
from app.engine.shot_xg_model import PITCH_LENGTH_M, PITCH_WIDTH_M, shot_distance_angle  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import espn_scoreboards  # noqa: E402

CACHE_DIR = ROOT_DIR / ".statsbomb_cache"
BUNDLED_DIR = ROOT_DIR / "app" / "data" / "statsbomb_bundled"
CALIBRATED_OUT = ROOT_DIR / "app" / "engine" / "calibrated_params.json"

SB_BASE = "https://raw.githubusercontent.com/hudl/open-data/master/data"

# Full-international results (martj42/international_results, CC0) for leak-free national-team pre-match priors.
# Pinned to a commit so every backtest re-run sees byte-identical history.
INTL_RESULTS_SHA = "ca84241bb3eed854a1956a2fab442fe4daad40dd"
INTL_RESULTS_URL = f"https://raw.githubusercontent.com/martj42/international_results/{INTL_RESULTS_SHA}/results.csv"
# the same repository's shoot-outs (winner and, for some, the team that kicked first), for the first-kicker rate
INTL_SHOOTOUTS_URL = f"https://raw.githubusercontent.com/martj42/international_results/{INTL_RESULTS_SHA}/shootouts.csv"

# football-data.co.uk domestic league results for leak-free club priors (scores & dates only; odds columns unused)
FD_CACHE_DIR = CACHE_DIR / "football_data"
CLUB_ALIASES_OUT = ROOT_DIR / "app" / "data" / "club_name_aliases.json"
SB_CLUB_PRIORS_OUT = ROOT_DIR / "app" / "data" / "statsbomb_club_priors.json"
# Fatigue telemetry grid: 5-minute bins of elapsed match time x minutes on the pitch (0-100')
FAT_BINS = 20
# A posture needs at least 20 full matches of data before its multipliers are shipped
POSTURE_MIN_MINUTES = 1800.0
FD_FIRST_SEASON = 1997  # 1997/98
FD_LAST_SEASON = 2025  # 2025/26 (last completed season)
FD_HISTORY_END = date(2026, 7, 1)
# Club-prior hyper-parameters are chosen on seasons ending BEFORE the 2015/16 training leagues; 2016/17+ is untouched
CLUB_VALIDATION_START = date(2010, 7, 1)
CLUB_VALIDATION_END = date(2015, 7, 1)
CLUB_FRESH_TEST_START = date(2016, 7, 1)
CLUB_FRESH_TEST_END = date(2026, 7, 1)
# Cup linking (league-strength offsets) is chosen on UCL seasons 2013/14-2015/16 (two burn-in seasons after the first
# cup data in 2011/12), guarded by one domestic validation season; cup matches from 2016/17 on are untouched.
CUP_VALIDATION_START = date(2013, 7, 1)
CUP_VALIDATION_END = date(2016, 7, 1)
CUP_DOMESTIC_GUARD = (date(2014, 7, 1), date(2015, 7, 1))
CUP_LINK_GRID_K = (0.0, 20.0, 40.0, 60.0)
CUP_LINK_GRID_TAU = (math.inf, 8.0, 2.0, 0.5)
DOMESTIC_GUARD_TOL = 0.0005
# Cup-only clubs (countries without league data): L2 on their attack / defence and on their country's offset from
# the mean of such countries, chosen on the cup validation seasons
CUP_ONLY_GRID_TAU = (1.0, 4.0, 16.0, 64.0)
CUP_ONLY_GRID_COUNTRY_TAU = (0.5, 2.0, 8.0, 32.0)
# Shot-based form: candidate statistics, half-lives (days) and L2 strengths for the shot-count GLM (validation only)
SHOT_GRID_STATS = ("sot", "shots")
SHOT_GRID_HALF_LIFE = (60.0, 90.0, 180.0, 365.0)
SHOT_GRID_TAU = (8.0, 32.0, 128.0)
# Short-term adjustments: the date splitting the club validation window into two cross-validation folds
ADJUST_CV_SPLIT = date(2013, 1, 1)
ADJUST_FORM_MATCHES = (3, 5, 8, 10)  # form window lengths tried (league matches)
# Club prior grids (the validation picks one value of each; the old hand-set value is always one of the candidates)
CLUB_GLM_GRID_HALF_LIFE = (270.0, 365.0, 540.0)
CLUB_GLM_GRID_TAU = (2.0, 4.0, 8.0)
CLUB_GLM_GRID_WINDOW = (1095, 1460, 2190, 2920)  # look-back days, tried with the chosen half-life and L2
CLUB_ELO_GRID_K = (10.0, 15.0, 20.0, 25.0, 30.0)
CLUB_ELO_GRID_HFA = (30.0, 50.0, 70.0, 90.0)
ELO_GRID_MARGIN_POWER = (0.0, 0.5, 1.0, 1.5, 2.0, 2.5)  # 0: goal margin ignored, 1: eloratings.net multiplier
MIN_MATCHES_GRID = (0, 1, 2, 3, 5, 8, 12, 20)  # matches in the window needed before a team is rated (else: app fallback)
# National-team prior grids
INTL_GLM_GRID_HALF_LIFE = (730.0, 1095.0, 1825.0)
INTL_GLM_GRID_TAU = (0.3, 0.6, 1.2)
INTL_GLM_GRID_FRIENDLY = (0.5, 1.0)
INTL_GLM_GRID_WINDOW = (2190, 3650, 5475, 7300, 9125)
INTL_ELO_GRID_K_BASE = (20.0, 30.0, 40.0)
INTL_ELO_GRID_K_POWER = (0.0, 0.5, 1.0, 1.5)  # 0: every match type the same K, 1: eloratings.net K ratios
INTL_ELO_GRID_HFA = (0.0, 20.0, 40.0, 60.0, 80.0, 100.0)
BIG5_COUNTRIES = frozenset({"ENG", "ESP", "GER", "ITA", "FRA"})
# Optimiser box for the in-play fit [6 game-state log-effects, kappa, 5 momentum weights, possession coef]: wide
# enough not to bind on this data (the run reports any parameter that ends up on a bound)
INPLAY_BOUNDS: list[tuple[float, float]] = [(-1.5, 1.5)] * 6 + [(1e-3, 20.0)] + [(-1.5, 1.5)] * 5 + [(-3.0, 3.0)]
INTL_RESULTS_CACHE = CACHE_DIR / "international_results" / f"results-{INTL_RESULTS_SHA[:12]}.csv"
INTL_SHOOTOUTS_CACHE = CACHE_DIR / "international_results" / f"shootouts-{INTL_RESULTS_SHA[:12]}.csv"
# StatsBomb competitions contested by national teams (World Cup, Euro, Copa América, AFCON)
NATIONAL_TEAM_CIDS = frozenset(
    c.statsbomb for c in COMPETITIONS if c.statsbomb is not None and is_national_team_competition(c.slug)
)
# StatsBomb competition id -> football-data.co.uk division of its domestic league
SB_LEAGUE_DIVISION = {c.statsbomb: c.league_division for c in COMPETITIONS if c.statsbomb is not None and c.league_division}
# Walk-forward validation window for the Elo->goals link & GLM/Elo blend weight: strictly before every holdout
# national-team tournament (AFCON 2023 kicked off 2024-01-13).
INTL_VALIDATION_START = "2016-07-01"
INTL_VALIDATION_END = "2023-01-01"
INTL_FRESH_TEST_END = "2026-12-01"

# (competition_id, season_id, label, split: "train_full" | "train_shots" | "test_full")
CORPUS_SEASONS: list[tuple[int, int, str, str]] = [
    # training
    (2, 27, "Premier League 2015/2016", "train_full"),
    (11, 27, "La Liga 2015/2016", "train_full"),
    (12, 27, "Serie A 2015/2016", "train_full"),
    (9, 27, "1. Bundesliga 2015/2016", "train_full"),
    (7, 27, "Ligue 1 2015/2016", "train_full"),
    (43, 3, "FIFA World Cup 2018", "train_full"),
    (55, 43, "UEFA Euro 2020", "train_full"),
    (43, 106, "FIFA World Cup 2022", "train_full"),
    (9, 281, "1. Bundesliga 2023/2024 (Bayer Leverkusen)", "train_shots"),
    (2, 44, "Premier League 2003/2004 (Arsenal Invincibles)", "train_shots"),
    # holdout
    (55, 282, "UEFA Euro 2024", "test_full"),
    (223, 282, "CONMEBOL Copa America 2024", "test_full"),
    (1267, 107, "Africa Cup of Nations 2023", "test_full"),
    (16, 37, "UEFA Champions League 2004/05 Final", "test_full"),
    (16, 1, "UEFA Champions League 2017/18 Final", "test_full"),
    (16, 4, "UEFA Champions League 2018/19 Final", "test_full"),
]

FLAGSHIP_BUNDLES: list[dict[str, Any]] = [
    {
        "sb_id": 3943043,
        "comp_id": 55,
        "season_id": 282,
        "initial_minute": 70.0,
        "league_vi": "UEFA Euro 2024 · Chung Kết (StatsBomb)",
        "league_en": "UEFA Euro 2024 · Final (StatsBomb)",
        "headline_vi": "Tây Ban Nha 1–0 Anh phút 70' (tọa độ cú sút & đội hình thực tế từ StatsBomb)",
        "headline_en": "Spain 1–0 England at 70' (real StatsBomb shot coordinates & line-ups)",
        "knockout": {"enabled": True, "is_two_leg": False},
    },
    {
        "sb_id": 3942226,
        "comp_id": 55,
        "season_id": 282,
        "initial_minute": 82.0,
        "league_vi": "UEFA Euro 2024 · Tứ Kết (StatsBomb)",
        "league_en": "UEFA Euro 2024 · Quarter-Final (StatsBomb)",
        "headline_vi": "Tây Ban Nha 1–0 Đức phút 82' (tọa độ cú sút & đội hình thực tế từ StatsBomb)",
        "headline_en": "Spain 1–0 Germany at 82' (real StatsBomb shot coordinates & line-ups)",
        "knockout": {"enabled": True, "is_two_leg": False},
    },
    {
        "sb_id": 3869685,
        "comp_id": 43,
        "season_id": 106,
        "initial_minute": 78.0,
        "league_vi": "World Cup 2022 · Chung Kết (StatsBomb)",
        "league_en": "FIFA World Cup 2022 · Final (StatsBomb)",
        "headline_vi": "Argentina 2–0 Pháp phút 78' (tọa độ cú sút & đội hình thực tế từ StatsBomb)",
        "headline_en": "Argentina 2–0 France at 78' (real StatsBomb shot coordinates & line-ups)",
        "knockout": {"enabled": True, "is_two_leg": False},
    },
    {
        "sb_id": 2302764,
        "comp_id": 16,
        "season_id": 37,
        "initial_minute": 52.0,
        "league_vi": "Champions League 2005 · Chung Kết (StatsBomb)",
        "league_en": "Champions League 2005 · Final (StatsBomb)",
        "headline_vi": "AC Milan 3–0 Liverpool phút 52' (tọa độ cú sút & đội hình thực tế từ StatsBomb)",
        "headline_en": "AC Milan 3–0 Liverpool at 52' (real StatsBomb shot coordinates & line-ups)",
        "knockout": {"enabled": True, "is_two_leg": False},
    },
    {
        "sb_id": 18245,
        "comp_id": 16,
        "season_id": 1,
        "initial_minute": 60.0,
        "league_vi": "Champions League 2018 · Chung Kết (StatsBomb)",
        "league_en": "Champions League 2018 · Final (StatsBomb)",
        "headline_vi": "Real Madrid 1–1 Liverpool phút 60' (tọa độ cú sút & đội hình thực tế từ StatsBomb)",
        "headline_en": "Real Madrid 1–1 Liverpool at 60' (real StatsBomb shot coordinates & line-ups)",
        "knockout": {"enabled": True, "is_two_leg": False},
    },
]
FLAGSHIP_IDS = {int(s["sb_id"]) for s in FLAGSHIP_BUNDLES}


def ensure_cached_bytes(client: httpx.Client, rel_path: str) -> bytes:
    """Download from Hudl/StatsBomb Open Data if not yet cached under backend/.statsbomb_cache."""
    cache_file = CACHE_DIR / rel_path
    if cache_file.exists():
        return cache_file.read_bytes()
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    url = f"{SB_BASE}/{rel_path}"
    for attempt in range(3):
        try:
            resp = client.get(url)
            resp.raise_for_status()
            cache_file.write_bytes(resp.content)
            return resp.content
        except Exception:
            if attempt == 2:
                raise
    raise RuntimeError(f"Failed to download {rel_path}")


def read_cached_json(client: httpx.Client, rel_path: str) -> Any:
    return json.loads(ensure_cached_bytes(client, rel_path).decode("utf-8"))


def shot_geometry_from_sb(loc: list[float]) -> tuple[float, float]:
    """Compute (distance_m, goal_angle_rad) on standard 105m x 68m pitch from StatsBomb [0..120, 0..80]."""
    x_sb = float(loc[0])
    y_sb = float(loc[1])
    dx_m = (120.0 - x_sb) * (PITCH_LENGTH_M / 120.0)
    dy_m = abs(y_sb - 40.0) * (PITCH_WIDTH_M / 80.0)
    return shot_distance_angle(dx_m, dy_m)


def normalize_pos(sb_pos_name: str) -> str:
    p = sb_pos_name.lower()
    if "goalkeeper" in p:
        return "GK"
    if "back" in p or "defender" in p or "wing back" in p:
        return "DF"
    if "forward" in p or "striker" in p or "wing" in p:
        return "FW"
    return "MF"


def classify_formation_posture(formation_val: int | str | None) -> str:
    if not formation_val:
        return "balanced"
    s = "".join(ch for ch in str(formation_val) if ch.isdigit())
    if not s:
        return "balanced"
    defenders = int(s[0])
    forwards = int(s[-1])
    if defenders >= 5 or s in ("352", "3511", "3412", "451"):
        return "low_block"
    if s in ("424", "325", "334", "3142", "4132") or forwards >= 4:
        return "all_out_attack"
    if s.startswith("4231") or s.startswith("4222") or s in ("343", "3421"):
        return "high_press"
    return "balanced"


def roc_auc_binary(y_true: np.ndarray, y_prob: np.ndarray) -> float:
    pos = y_prob[y_true == 1]
    neg = y_prob[y_true == 0]
    if len(pos) == 0 or len(neg) == 0:
        return 0.5
    order = np.argsort(y_prob)
    ranks = np.empty_like(order, dtype=np.float64)
    ranks[order] = np.arange(1, len(y_prob) + 1, dtype=np.float64)
    pos_ranks = ranks[y_true == 1].sum()
    n_pos = float(len(pos))
    n_neg = float(len(neg))
    auc = (pos_ranks - n_pos * (n_pos + 1.0) / 2.0) / (n_pos * n_neg)
    return float(max(0.0, min(1.0, auc)))


def pr_auc_binary(y_true: np.ndarray, y_prob: np.ndarray) -> float:
    order = np.argsort(-y_prob)
    y_sorted = y_true[order].astype(np.float64)
    tp = np.cumsum(y_sorted)
    fp = np.cumsum(1.0 - y_sorted)
    tot_pos = float(y_sorted.sum())
    if tot_pos <= 0:
        return 0.0
    rec = tp / tot_pos
    prec = tp / np.maximum(1.0, tp + fp)
    rec_prev = np.concatenate(([0.0], rec[:-1]))
    return float(np.sum((rec - rec_prev) * prec))


def best_f1_binary(y_true: np.ndarray, y_prob: np.ndarray) -> float:
    best = 0.0
    for th in np.linspace(0.05, 0.85, 41):
        yp = y_prob >= th
        yt = y_true == 1
        tp = float(np.sum(yt & yp))
        fp = float(np.sum((~yt) & yp))
        fn = float(np.sum(yt & (~yp)))
        pr = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rc = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2.0 * pr * rc / (pr + rc)) if (pr + rc) > 0 else 0.0
        if f1 > best:
            best = f1
    return float(best)


def multiclass_f1_and_auc(y_true: list[int], probs: np.ndarray) -> tuple[float, float, float]:
    """Compute (macro_f1, weighted_f1, macro_ovr_roc_auc) for 3-class 1X2 outcomes."""
    y_t = np.array(y_true, dtype=np.int64)
    y_p = np.argmax(probs, axis=1)
    f1s: list[float] = []
    aucs: list[float] = []
    supports: list[int] = []
    for c in range(3):
        tp = int(np.sum((y_t == c) & (y_p == c)))
        fp = int(np.sum((y_t != c) & (y_p == c)))
        fn = int(np.sum((y_t == c) & (y_p != c)))
        sup = int(np.sum(y_t == c))
        pr = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rc = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1s.append((2.0 * pr * rc / (pr + rc)) if (pr + rc) > 0 else 0.0)
        aucs.append(roc_auc_binary((y_t == c).astype(np.int64), probs[:, c]))
        supports.append(sup)
    macro_f1 = float(np.mean(f1s))
    tot_sup = max(1, sum(supports))
    weighted_f1 = float(sum(f1s[c] * supports[c] for c in range(3)) / tot_sup)
    macro_auc = float(np.mean(aucs))
    return macro_f1, weighted_f1, macro_auc


def _ensure_pinned_csv(client: httpx.Client, url: str, cache: Path) -> str:
    """Download a pinned CSV once into the local calibration cache."""
    if cache.exists():
        return cache.read_text(encoding="utf-8")
    cache.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(3):
        try:
            resp = client.get(url)
            resp.raise_for_status()
            cache.write_bytes(resp.content)
            return resp.content.decode("utf-8")
        except Exception:
            if attempt == 2:
                raise
    raise RuntimeError(f"Failed to download {url}")


def ensure_cached_intl_results(client: httpx.Client) -> str:
    """The pinned full-international results CSV."""
    return _ensure_pinned_csv(client, INTL_RESULTS_URL, INTL_RESULTS_CACHE)


def ensure_cached_intl_shootouts(client: httpx.Client) -> str:
    """The pinned full-international shoot-outs CSV."""
    return _ensure_pinned_csv(client, INTL_SHOOTOUTS_URL, INTL_SHOOTOUTS_CACHE)


def fit_first_kicker(shootouts_csv: str, before: str) -> dict[str, Any]:
    """Share of shoot-outs won by the team that kicked first, over the full-international shoot-outs that record it,
    played before `before` (the international data's validation end), with its standard error; the later ones are
    reported as a check. Plan 07, item 12: 13 StatsBomb shoot-outs were too few."""

    def rate(rows: list[dict[str, str]]) -> tuple[int, float | None, float | None]:
        n = len(rows)
        if n == 0:
            return 0, None, None
        p = sum(r["first_shooter"] == r["winner"] for r in rows) / n
        return n, round(p, 4), round(math.sqrt(p * (1.0 - p) / n), 4)

    rows = [
        r
        for r in csv.DictReader(io.StringIO(shootouts_csv))
        if (r.get("first_shooter") or "").strip()
        and r["first_shooter"] in (r["home_team"], r["away_team"])
        and r["winner"] in (r["home_team"], r["away_team"])
    ]
    n, p, se = rate([r for r in rows if r["date"] < before])
    n_after, p_after, se_after = rate([r for r in rows if r["date"] >= before])
    return {
        "source": f"martj42/international_results shootouts.csv @ {INTL_RESULTS_SHA[:12]}, shoot-outs before {before}",
        "n_shootouts": n,
        "win_rate": p,
        "se": se,
        "n_shootouts_after": n_after,
        "win_rate_after": p_after,
        "se_after": se_after,
    }


def _fd_cache_path(division: str, start_year: int | None) -> Path:
    name = f"{division}.csv" if start_year is None else f"{season_code(start_year)}-{division}.csv"
    return FD_CACHE_DIR / name


def ensure_cached_football_data(client: httpx.Client) -> list[ClubResult]:
    """Download (once) and parse football-data.co.uk league results used for leak-free club priors.

    Main divisions: one file per season FD_FIRST_SEASON..FD_LAST_SEASON. Single-file leagues are trimmed to matches
    before FD_HISTORY_END so a re-download later never changes the calibration inputs.
    """
    FD_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    jobs: list[tuple[str, int | None]] = [
        (div, y) for div in MAIN_DIVISIONS for y in range(FD_FIRST_SEASON, FD_LAST_SEASON + 1)
    ] + [(div, None) for div in EXTRA_LEAGUES]

    def _one(div: str, y: int | None) -> tuple[str, int | None, str | None]:
        path = _fd_cache_path(div, y)
        missing_marker = path.with_suffix(".missing")
        if path.exists():
            return div, y, path.read_bytes().decode("utf-8", errors="replace")
        if missing_marker.exists():
            return div, y, None
        for attempt in range(3):
            try:
                resp = client.get(football_data_url(div, y))
                if resp.status_code == 404:
                    missing_marker.write_text("404", encoding="utf-8")
                    return div, y, None
                resp.raise_for_status()
                path.write_bytes(resp.content)
                return div, y, resp.content.decode("utf-8", errors="replace")
            except Exception:
                if attempt == 2:
                    raise
        return div, y, None

    rows: list[ClubResult] = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for fut in as_completed([pool.submit(_one, d, y) for d, y in jobs]):
            div, _y, text = fut.result()
            if text:
                rows.extend(r for r in parse_football_data_csv(text, div) if r.match_date < FD_HISTORY_END)
    return rows


def _intl_rows(index: InternationalRatingsIndex, start: str, end: str) -> np.ndarray:
    s_ord, e_ord = date.fromisoformat(start).toordinal(), date.fromisoformat(end).toordinal()
    return np.where((index.d >= s_ord) & (index.d < e_ord) & (~index.friendly))[0]


def _intl_glm_walkforward(
    index: InternationalRatingsIndex, rows: np.ndarray, start: str, end: str, refit_every_days: int = 30
) -> tuple[np.ndarray, np.ndarray]:
    """GLM goal rates of `rows` from monthly walk-forward refits (only matches before each refit date), and the
    smaller of the two teams' match counts in the GLM window."""
    s_ord, e_ord = date.fromisoformat(start).toordinal(), date.fromisoformat(end).toordinal()
    hm = 1.0 - index.neutral[rows]
    lam_glm = np.zeros((len(rows), 2), dtype=np.float64)
    n_min = np.zeros(len(rows), dtype=np.int64)
    for lo in range(s_ord, e_ord, refit_every_days):
        sel = np.where((index.d[rows] >= lo) & (index.d[rows] < lo + refit_every_days))[0]
        if len(sel) == 0:
            continue
        glm = index.glm_before(date.fromordinal(lo))
        hi_i, ai_i = index.hi[rows[sel]], index.ai[rows[sel]]
        lam_glm[sel, 0] = np.exp(glm.intercept + glm.att[hi_i] + glm.dfn[ai_i] + glm.home_h * hm[sel])
        lam_glm[sel, 1] = np.exp(glm.intercept + glm.att[ai_i] + glm.dfn[hi_i] + glm.home_a * hm[sel])
        n_min[sel] = np.minimum(glm.n_in_window[hi_i], glm.n_in_window[ai_i])
    return lam_glm, n_min


def _intl_elo_lambdas(index: InternationalRatingsIndex, rows: np.ndarray) -> np.ndarray:
    hm = 1.0 - index.neutral[rows]
    pre = index.pre_match_elo()
    le_h, le_a = elo_lambdas(index.config.elo_lambda_coefs, (pre[rows, 0] - pre[rows, 1]) / 400.0, hm, index.major[rows])
    return np.stack([le_h, le_a], axis=1)


def _intl_pre_window_average(index: InternationalRatingsIndex, start: str) -> tuple[float, float]:
    """Mean home / away goals of competitive internationals in the GLM window before `start` (the app's fallback
    for an unrated national team is such an average)."""
    s_ord = date.fromisoformat(start).toordinal()
    before = (index.d < s_ord) & (index.d >= s_ord - int(index.config.glm_window_days)) & ~index.friendly
    return float(np.mean(index.yh[before])), float(np.mean(index.ya[before]))


def select_intl_prior_config(results: list[Any]) -> tuple[InternationalPriorConfig, dict[str, Any]]:
    """Walk-forward selection of every national-team prior setting on competitive internationals in
    [INTL_VALIDATION_START, INTL_VALIDATION_END):
      1. GLM half-life x L2 x friendly weight (window held at its default), then the window;
         each candidate scored with its own maximum-likelihood Dixon-Coles ρ; the chosen GLM's ρ scores the rest;
      2. Elo K base x K importance power x goal-margin power x home advantage, the Elo->goals link refitted for each;
      3. the GLM/Elo blend weight;
      4. the minimum matches in the window before a team is rated (unrated: the pre-window average goals)."""
    base = InternationalPriorConfig()
    probe = InternationalRatingsIndex(results, config=base)
    rows = _intl_rows(probe, INTL_VALIDATION_START, INTL_VALIDATION_END)
    yh, ya = probe.yh[rows], probe.ya[rows]

    def _glm_score(cfg: InternationalPriorConfig) -> tuple[float, float]:
        lam, _n = _intl_glm_walkforward(probe.with_config(cfg), rows, INTL_VALIDATION_START, INTL_VALIDATION_END)
        return _profile_logloss(yh, ya, lam[:, 0], lam[:, 1])

    glm_ll: dict[str, list[float]] = {}
    for hl in INTL_GLM_GRID_HALF_LIFE:
        for tau in INTL_GLM_GRID_TAU:
            for fw in INTL_GLM_GRID_FRIENDLY:
                glm_ll[f"hl={hl:g},tau={tau:g},fw={fw:g}"] = list(
                    _glm_score(replace(base, glm_half_life_days=hl, glm_l2_tau=tau, glm_friendly_weight=fw))
                )
    best = min(glm_ll, key=lambda k: glm_ll[k][0])
    hl_b, tau_b, fw_b = (float(p.split("=")[1]) for p in best.split(","))
    cfg = replace(base, glm_half_life_days=hl_b, glm_l2_tau=tau_b, glm_friendly_weight=fw_b)
    win_ll: dict[str, list[float]] = {}
    for win in INTL_GLM_GRID_WINDOW:
        win_ll[str(win)] = glm_ll[best] if win == base.glm_window_days else list(_glm_score(replace(cfg, glm_window_days=win)))
    win_b = int(min(win_ll, key=lambda k: win_ll[k][0]))
    cfg = replace(cfg, glm_window_days=win_b)
    rho = float(win_ll[str(win_b)][1])

    elo_ll: dict[str, float] = {}
    elo_fit: dict[tuple[float, float, float, float], tuple[float, ...]] = {}
    for k_base in INTL_ELO_GRID_K_BASE:
        for q in INTL_ELO_GRID_K_POWER:
            for p in ELO_GRID_MARGIN_POWER:
                for hfa in INTL_ELO_GRID_HFA:
                    e_cfg = replace(cfg, elo_k_base=k_base, elo_k_importance_power=q, elo_margin_power=p, elo_home_advantage=hfa)
                    e_idx = probe.with_config(e_cfg)
                    coefs = fit_elo_lambda_coefs(e_idx, INTL_VALIDATION_START, INTL_VALIDATION_END)
                    pre = e_idx.pre_match_elo()  # cached by the link fit
                    le_h, le_a = elo_lambdas(
                        coefs, (pre[rows, 0] - pre[rows, 1]) / 400.0, 1.0 - e_idx.neutral[rows], e_idx.major[rows]
                    )
                    lam = np.stack([le_h, le_a], axis=1)
                    elo_ll[f"k_base={k_base:g},q={q:g},p={p:g},hfa={hfa:g}"] = _ll_brier_1x2(yh, ya, lam[:, 0], lam[:, 1], rho=rho)[0]
                    elo_fit[(k_base, q, p, hfa)] = coefs
    k_base, q, p, hfa = min(elo_fit, key=lambda t: elo_ll[f"k_base={t[0]:g},q={t[1]:g},p={t[2]:g},hfa={t[3]:g}"])
    cfg = replace(
        cfg, elo_k_base=k_base, elo_k_importance_power=q, elo_margin_power=p, elo_home_advantage=hfa,
        elo_lambda_coefs=elo_fit[(k_base, q, p, hfa)],
    )
    idx = probe.with_config(cfg)
    blend_w, blend_ll, _n = select_intl_blend_weight(idx, INTL_VALIDATION_START, INTL_VALIDATION_END, rho=rho)
    cfg = replace(cfg, blend_w_glm=blend_w)
    idx = idx.with_config(cfg)

    lam_glm, n_min = _intl_glm_walkforward(idx, rows, INTL_VALIDATION_START, INTL_VALIDATION_END)
    lam_elo = _intl_elo_lambdas(idx, rows)
    lam = np.exp(blend_w * np.log(lam_glm) + (1.0 - blend_w) * np.log(lam_elo))
    flat = _intl_pre_window_average(idx, INTL_VALIDATION_START)
    min_ll: dict[str, float] = {}
    for t in MIN_MATCHES_GRID:
        use = n_min >= t
        min_ll[str(t)] = _ll_brier_1x2(
            yh, ya, np.where(use, lam[:, 0], flat[0]), np.where(use, lam[:, 1], flat[1]), rho=rho
        )[0]
    t_b = int(min(min_ll, key=lambda k: min_ll[k]))
    cfg = replace(cfg, min_matches=t_b)
    report = {
        "validation_window": [INTL_VALIDATION_START, INTL_VALIDATION_END],
        "validation_matches": int(len(rows)),
        "scoring_rho": rho,
        "glm_logloss_and_rho": glm_ll,
        "glm_window_logloss_and_rho": win_ll,
        "elo_logloss": elo_ll,
        "blend_logloss_by_w_glm": blend_ll,
        "min_matches_logloss": min_ll,
        "share_rated_by_min_matches": {str(t): round(float(np.mean(n_min >= t)), 4) for t in MIN_MATCHES_GRID},
    }
    return cfg, report


def select_intl_blend_weight(
    index: InternationalRatingsIndex,
    start: str,
    end: str,
    *,
    rho: float,
    refit_every_days: int = 30,
) -> tuple[float, dict[str, float], int]:
    """Walk-forward (monthly GLM refits, day-frozen Elo) choice of the GLM/Elo log-blend weight by 1X2 log-loss
    on competitive internationals in [start, end). Returns (w_glm, {w: logloss}, n_matches)."""
    rows = _intl_rows(index, start, end)
    lam_glm, _n = _intl_glm_walkforward(index, rows, start, end, refit_every_days)
    lam_elo = _intl_elo_lambdas(index, rows)
    y = np.where(index.yh[rows] > index.ya[rows], 0, np.where(index.yh[rows] == index.ya[rows], 1, 2))
    ll_by_w: dict[str, float] = {}
    for w in np.linspace(0.0, 1.0, 11):
        lam = np.exp(w * np.log(lam_glm) + (1.0 - w) * np.log(lam_elo))
        probs = inplay_model.kickoff_outcome_probs(lam[:, 0], lam[:, 1], rho)
        ll_by_w[f"{w:.1f}"] = round(float(-np.mean(np.log(np.maximum(1e-9, probs[np.arange(len(y)), y])))), 5)
    best_w = float(min(ll_by_w, key=lambda k: ll_by_w[k]))
    return best_w, ll_by_w, len(rows)


def fit_dc_rho(yh: np.ndarray, ya: np.ndarray, lh: np.ndarray, la: np.ndarray) -> float:
    """Dixon-Coles ρ by maximum likelihood on the exact scores, the goal rates held fixed. τ keeps the score
    distribution normalised for any ρ, so only Σ log τ depends on it; that sum is concave in ρ, and the search runs
    over the whole range where every τ stays positive."""
    m00, m01 = (yh == 0) & (ya == 0), (yh == 0) & (ya == 1)
    m10, m11 = (yh == 1) & (ya == 0), (yh == 1) & (ya == 1)
    a00, a01, a10, n11 = lh[m00] * la[m00], lh[m01], la[m10], int(m11.sum())
    lo = max(-1.0 / float(a01.max()) if len(a01) else -1.0, -1.0 / float(a10.max()) if len(a10) else -1.0)
    hi = min(1.0, 1.0 / float(a00.max()) if len(a00) else 1.0)

    def _nll(r: float) -> float:
        return -float(
            np.sum(np.log1p(-a00 * r)) + np.sum(np.log1p(a01 * r)) + np.sum(np.log1p(a10 * r)) + n11 * math.log1p(-r)
        )

    eps = 1e-9 * (hi - lo)
    res = minimize_scalar(_nll, bounds=(lo + eps, hi - eps), method="bounded", options={"xatol": 1e-7})
    return round(float(res.x), 4)


def _profile_logloss(yh: np.ndarray, ya: np.ndarray, lh: np.ndarray, la: np.ndarray) -> tuple[float, float]:
    """(1X2 log-loss, ρ) with ρ fitted by maximum likelihood on these same matches and rates."""
    rho = fit_dc_rho(yh, ya, lh, la)
    return _ll_brier_1x2(yh, ya, lh, la, rho=rho)[0], rho


def _ll_brier_1x2(yh: np.ndarray, ya: np.ndarray, lh: np.ndarray, la: np.ndarray, *, rho: float) -> tuple[float, float]:
    probs = inplay_model.kickoff_outcome_probs(lh, la, rho)
    cls = np.where(yh > ya, 0, np.where(yh == ya, 1, 2))
    p_true = np.maximum(1e-9, probs[np.arange(len(cls)), cls])
    onehot = np.eye(3)[cls]
    return round(float(-np.mean(np.log(p_true))), 5), round(float(np.mean(((probs - onehot) ** 2).sum(axis=1))), 5)


def _club_glm_components(index: ClubRatingsIndex, rows: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Walk-forward (weekly snapped refits) per-row (base_h, base_a, glm_h, glm_a) and min matches-in-window."""
    comp = np.zeros((len(rows), 4), dtype=np.float64)
    n_min = np.zeros(len(rows), dtype=np.int64)
    for j, k in enumerate(rows.tolist()):
        g = index.glm_before(date.fromordinal(int(index.d[k])))
        h, a, dv = int(index.hi[k]), int(index.ai[k]), int(index.di[k])
        comp[j] = (g.base_h[dv], g.base_a[dv], g.att[h] + g.dfn[a], g.att[a] + g.dfn[h])
        n_min[j] = min(int(g.n_in_window[h]), int(g.n_in_window[a]))
    return comp, n_min


def _club_shot_components(index: ClubRatingsIndex, rows: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Walk-forward (weekly snapped refits) per-row shot-rating sums (satt_H + sdef_A, satt_A + sdef_H) and the
    smaller of the two clubs' shot-recorded matches in the window."""
    comp = np.zeros((len(rows), 2), dtype=np.float64)
    n_min = np.zeros(len(rows), dtype=np.int64)
    for j, k in enumerate(rows.tolist()):
        g = index.shots_before(date.fromordinal(int(index.d[k])))
        assert g is not None
        h, a = int(index.hi[k]), int(index.ai[k])
        comp[j] = (g.att[h] + g.dfn[a], g.att[a] + g.dfn[h])
        n_min[j] = min(int(g.n_in_window[h]), int(g.n_in_window[a]))
    return comp, n_min


def club_adjustment_inputs(index: ClubRatingsIndex, rows: np.ndarray) -> tuple[ClubInputs, ClubInputs]:
    """Short-term state (form, tier gap) of the home and away clubs of DOMESTIC league rows, as arrays, at the
    same cutoff the app uses (the fixture's date) and against the same GLM fit (the index's refit grid)."""
    return club_adjustment_inputs_by_length(index, rows, (None,))[None]


def club_adjustment_inputs_by_length(
    index: ClubRatingsIndex, rows: np.ndarray, lengths: tuple[int | None, ...]
) -> dict[int | None, tuple[ClubInputs, ClubInputs]]:
    """club_adjustment_inputs for several form window lengths (None: the config's) in one pass over the GLM fits."""
    vals = {n: np.zeros((len(rows), 2, 3), dtype=np.float64) for n in lengths}
    for j, k in enumerate(rows.tolist()):
        g = index.glm_before(date.fromordinal(int(index.d[k])))
        co, dv = int(index.d[k]), int(index.di[k])
        for n, v in vals.items():
            v[j, 0] = index.club_inputs(int(index.hi[k]), co, dv, g, n)
            v[j, 1] = index.club_inputs(int(index.ai[k]), co, dv, g, n)
    return {
        n: (ClubInputs(*(v[:, 0, c] for c in range(3))), ClubInputs(*(v[:, 1, c] for c in range(3))))
        for n, v in vals.items()
    }


def _adjust_design(h: ClubInputs, a: ClubInputs, groups: tuple[str, ...]) -> tuple[np.ndarray, np.ndarray]:
    """Regression columns of `adjustment_terms` (home-goal and away-goal equations share the coefficients)."""
    cols_h: list[np.ndarray] = []
    cols_a: list[np.ndarray] = []
    for group in ADJUST_GROUPS:
        if group not in groups:
            continue
        if group == "form":
            cols_h += [h.gf_dev, a.ga_dev]
            cols_a += [a.gf_dev, h.ga_dev]
        else:  # promotion
            cols_h += [h.tier_gap, a.tier_gap]
            cols_a += [a.tier_gap, h.tier_gap]
    return np.column_stack(cols_h), np.column_stack(cols_a)


def _fit_poisson_offset(
    off_h: np.ndarray, off_a: np.ndarray, x_h: np.ndarray, x_a: np.ndarray, yh: np.ndarray, ya: np.ndarray
) -> np.ndarray:
    """Poisson MLE of β in log E[goals] = offset + x·β (home and away equations stacked, no intercept)."""
    off, x, y = np.concatenate([off_h, off_a]), np.vstack([x_h, x_a]), np.concatenate([yh, ya])

    def _nll(b: np.ndarray) -> tuple[float, np.ndarray]:
        eta = off + x @ b
        mu = np.exp(eta)
        return float(np.sum(mu - y * eta)), x.T @ (mu - y)

    return np.asarray(minimize(_nll, np.zeros(x.shape[1]), jac=True, method="L-BFGS-B").x)


def _row_logloss(yh: np.ndarray, ya: np.ndarray, lh: np.ndarray, la: np.ndarray, *, rho: float) -> np.ndarray:
    cls = np.where(yh > ya, 0, np.where(yh == ya, 1, 2))
    return -np.log(np.maximum(1e-9, inplay_model.kickoff_outcome_probs(lh, la, rho)[np.arange(len(cls)), cls]))


def select_adjustments(
    index: ClubRatingsIndex, rows: np.ndarray, log_lh: np.ndarray, log_la: np.ndarray, *, rho: float
) -> tuple[ClubPriorConfig, dict[str, Any]]:
    """Which short-term groups (form / promotion) to add to the club prior, by two-fold
    cross-validation over the validation window split at ADJUST_CV_SPLIT: coefficients fitted on one fold are scored
    (1X2 log-loss) on the other, so a group is adopted only if it helps on seasons it was not fitted on. The final
    coefficients are refitted on the whole window."""
    cfg = index.config
    inputs = club_adjustment_inputs_by_length(index, rows, tuple(sorted(set(ADJUST_FORM_MATCHES) | {cfg.form_matches})))
    yh, ya = index.yh[rows], index.ya[rows]
    fold_a = index.d[rows] < ADJUST_CV_SPLIT.toordinal()
    base_ll = float(_row_logloss(yh, ya, np.exp(log_lh), np.exp(log_la), rho=rho).mean())
    candidates = [
        (groups, n)
        for r in range(1, len(ADJUST_GROUPS) + 1)
        for groups in itertools.combinations(ADJUST_GROUPS, r)
        for n in (ADJUST_FORM_MATCHES if "form" in groups else (cfg.form_matches,))
    ]
    cv_ll: dict[str, float] = {}
    best: tuple[float, tuple[str, ...], int] | None = None
    for groups, n in candidates:
        h_in, a_in = inputs[n]
        x_h, x_a = _adjust_design(h_in, a_in, groups)
        row_ll = np.zeros(len(rows))
        for fit_m in (fold_a, ~fold_a):
            b = _fit_poisson_offset(log_lh[fit_m], log_la[fit_m], x_h[fit_m], x_a[fit_m], yh[fit_m], ya[fit_m])
            sc = ~fit_m
            row_ll[sc] = _row_logloss(
                yh[sc], ya[sc], np.exp(log_lh[sc] + x_h[sc] @ b), np.exp(log_la[sc] + x_a[sc] @ b), rho=rho
            )
        cv_ll["+".join(groups) + (f",form_matches={n}" if "form" in groups else "")] = round(float(row_ll.mean()), 5)
        if best is None or row_ll.mean() < best[0]:
            best = (float(row_ll.mean()), groups, n)
    assert best is not None
    report: dict[str, Any] = {
        "validation_matches": int(len(rows)),
        "cv_split": ADJUST_CV_SPLIT.isoformat(),
        "logloss_without_adjustments": round(base_ll, 5),
        "cv_logloss": cv_ll,
    }
    if best[0] >= base_ll:
        report["adopted"] = False
        return cfg, report
    _ll, groups, n_form = best
    h_in, a_in = inputs[n_form]
    x_h, x_a = _adjust_design(h_in, a_in, groups)
    beta = _fit_poisson_offset(log_lh, log_la, x_h, x_a, yh, ya)
    new_cfg = replace(
        cfg, adjust_groups=groups, adjust_coefs=tuple(round(float(b), 5) for b in beta), form_matches=n_form
    )
    adj_h, adj_a = adjustment_terms(new_cfg, h_in, a_in)  # the app's own formula must match the regression design
    assert np.allclose(adj_h, x_h @ np.array(new_cfg.adjust_coefs)) and np.allclose(adj_a, x_a @ np.array(new_cfg.adjust_coefs))
    report.update(
        adopted=True,
        chosen="+".join(groups) + (f",form_matches={n_form}" if "form" in groups else ""),
        coefs={g: list(new_cfg.adjust_coefs[2 * i : 2 * i + 2]) for i, g in enumerate(groups)},
        logloss_in_sample=round(float(_row_logloss(yh, ya, np.exp(log_lh + adj_h), np.exp(log_la + adj_a), rho=rho).mean()), 5),
    )
    return new_cfg, report


class ClubPriorParts(NamedTuple):
    """Walk-forward pieces of the club prior for a set of league rows, from which the app's formula is composed for
    any rating threshold without refitting: GLM components, Elo difference, shot components, short-term inputs."""

    comp: np.ndarray  # (n, 4): division base home / away, GLM att+def home / away
    n_min: np.ndarray  # smaller of the two clubs' league matches in the GLM window
    dr: np.ndarray  # (Elo_H - Elo_A) / 400
    sc: np.ndarray | None  # (n, 2) shot-rating sums, when the config uses shots
    sn: np.ndarray | None  # smaller of the two clubs' shot-recorded matches in the window
    h_in: ClubInputs | None  # short-term inputs, when the config uses adjustments
    a_in: ClubInputs | None

    def take(self, m: np.ndarray) -> ClubPriorParts:
        return ClubPriorParts(
            self.comp[m],
            self.n_min[m],
            self.dr[m],
            None if self.sc is None else self.sc[m],
            None if self.sn is None else self.sn[m],
            None if self.h_in is None else ClubInputs(*(x[m] for x in self.h_in)),
            None if self.a_in is None else ClubInputs(*(x[m] for x in self.a_in)),
        )


def club_prior_parts(index: ClubRatingsIndex, rows: np.ndarray) -> ClubPriorParts:
    cfg = index.config
    comp, n_min = _club_glm_components(index, rows)
    pre = index.pre_match_elo()
    dr = (pre[rows, 0] - pre[rows, 1]) / 400.0
    sc, sn = _club_shot_components(index, rows) if cfg.uses_shots else (None, None)
    h_in, a_in = club_adjustment_inputs(index, rows) if cfg.uses_adjustments else (None, None)
    return ClubPriorParts(comp, n_min, dr, sc, sn, h_in, a_in)


def compose_club_log_lambdas(
    cfg: ClubPriorConfig,
    p: ClubPriorParts,
    min_matches: int,
    *,
    shots: bool = True,
    adjust: bool = True,
    adjust_cfg: ClubPriorConfig | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """The `ClubRatingsIndex.predict_ids` formula, vectorised: goals GLM x Elo blend, shot-based form where both clubs
    have >= `min_matches` shot-recorded matches, plus the short-term adjustments (`adjust_cfg`'s, default `cfg`'s)."""
    comp, dr = p.comp, p.dr
    c1, c2 = cfg.elo_lambda_coefs[:2]
    e_h, e_a = c1 * dr + c2 * dr * dr, -c1 * dr + c2 * dr * dr
    w = cfg.blend_w_glm
    log_lh = comp[:, 0] + w * comp[:, 2] + (1.0 - w) * e_h
    log_la = comp[:, 1] + w * comp[:, 3] + (1.0 - w) * e_a
    if shots and cfg.uses_shots:
        assert p.sc is not None and p.sn is not None
        m = p.sn >= max(1, min_matches)  # as shot_threshold() in the app
        w_g, w_s, w_e = cfg.blend_with_shots
        sl = cfg.shot_link
        log_lh[m] = comp[m, 0] + w_g * comp[m, 2] + w_s * sl * p.sc[m, 0] + w_e * e_h[m]
        log_la[m] = comp[m, 1] + w_g * comp[m, 3] + w_s * sl * p.sc[m, 1] + w_e * e_a[m]
    a_cfg = cfg if adjust_cfg is None else adjust_cfg
    if adjust and a_cfg.uses_adjustments:  # league rows are same-country fixtures
        assert p.h_in is not None and p.a_in is not None
        adj_h, adj_a = adjustment_terms(a_cfg, p.h_in, p.a_in)
        log_lh = log_lh + adj_h
        log_la = log_la + adj_a
    return log_lh, log_la


def club_prior_log_lambdas(index: ClubRatingsIndex, rows: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(log λ_H, log λ_A, min matches-in-window) of the app's club prior for DOMESTIC league rows of `index`, with the
    index's own refit grid and rating threshold: the `ClubRatingsIndex.predict_ids` formula, vectorised."""
    p = club_prior_parts(index, rows)
    log_lh, log_la = compose_club_log_lambdas(index.config, p, int(index.config.min_matches))
    return log_lh, log_la, p.n_min


def _fit_shot_link(base: np.ndarray, x: np.ndarray, y: np.ndarray) -> float:
    """Poisson MLE of the single slope c in log E[goals] = base + c·x (home and away rows stacked)."""

    def _nll(c: np.ndarray) -> tuple[float, np.ndarray]:
        eta = base + c[0] * x
        mu = np.exp(eta)
        return float(np.sum(mu - y * eta)), np.array([float(np.sum(x * (mu - y)))])

    return float(minimize(_nll, np.array([1.0]), jac=True, method="L-BFGS-B").x[0])


def select_shot_prior(
    results: list[ClubResult],
    cfg: ClubPriorConfig,
    rows: np.ndarray,
    comp: np.ndarray,
    dr: np.ndarray,
    *,
    rho: float,
) -> tuple[ClubPriorConfig, dict[str, Any]]:
    """Shot-based form, chosen on the club validation matches whose two clubs both have shot ratings.

    For every candidate (statistic, half-life, L2) the shot GLM is refitted weekly from earlier matches only, its
    ratings are mapped to the goal scale by a Poisson-fitted slope, and the (goals GLM, shots GLM, Elo) log-blend
    weights are searched on a 0.1 simplex grid by 1X2 log-loss. The goals-only blend already chosen is one point of
    that grid (w_s = 0), so shots are adopted only if they improve validation log-loss."""
    comps: dict[tuple[str, float, float], np.ndarray] = {}
    keep = np.ones(len(rows), dtype=bool)
    for stat in SHOT_GRID_STATS:
        for hl in SHOT_GRID_HALF_LIFE:
            for tau in SHOT_GRID_TAU:
                idx = ClubRatingsIndex(
                    results,
                    config=replace(cfg, glm_refit_step_days=7, shot_stat=stat, shot_half_life_days=hl, shot_l2_tau=tau),
                    cache_size=2,
                )
                comps[(stat, hl, tau)], n_min = _club_shot_components(idx, rows)
                keep &= n_min >= cfg.min_matches
                del idx
    probe = ClubRatingsIndex(results, cache_size=2)
    c, d = comp[keep], dr[keep]
    yh, ya = probe.yh[rows[keep]], probe.ya[rows[keep]]
    c1, c2 = cfg.elo_lambda_coefs[:2]
    e_h, e_a = c1 * d + c2 * d * d, -c1 * d + c2 * d * d
    base = np.concatenate([c[:, 0], c[:, 1]])
    y = np.concatenate([yh, ya])
    w0 = cfg.blend_w_glm
    goals_only_ll = _ll_brier_1x2(
        yh, ya, np.exp(c[:, 0] + w0 * c[:, 2] + (1.0 - w0) * e_h), np.exp(c[:, 1] + w0 * c[:, 3] + (1.0 - w0) * e_a), rho=rho
    )[0]
    shot_only_ll: dict[str, float] = {}
    links: dict[str, float] = {}
    best_by_cfg: dict[str, tuple[float, tuple[float, float, float]]] = {}
    weights = [(i / 10, j / 10, round(1.0 - i / 10 - j / 10, 1)) for i in range(11) for j in range(11 - i)]
    for (stat, hl, tau), sc_all in comps.items():
        label = f"{stat},hl={hl:.0f},tau={tau:g}"
        sc = sc_all[keep]
        link = _fit_shot_link(base, np.concatenate([sc[:, 0], sc[:, 1]]), y)
        links[label] = link
        s_h, s_a = link * sc[:, 0], link * sc[:, 1]
        shot_only_ll[label] = _ll_brier_1x2(yh, ya, np.exp(c[:, 0] + s_h), np.exp(c[:, 1] + s_a), rho=rho)[0]
        grid = {
            wt: _ll_brier_1x2(
                yh,
                ya,
                np.exp(c[:, 0] + wt[0] * c[:, 2] + wt[1] * s_h + wt[2] * e_h),
                np.exp(c[:, 1] + wt[0] * c[:, 3] + wt[1] * s_a + wt[2] * e_a),
                rho=rho,
            )[0]
            for wt in weights
        }
        best_wt = min(grid, key=lambda wt: grid[wt])
        best_by_cfg[label] = (grid[best_wt], best_wt)
    best_label = min(best_by_cfg, key=lambda k: best_by_cfg[k][0])
    best_ll, best_wt = best_by_cfg[best_label]
    stat, hl_s, tau_s = best_label.split(",")
    report: dict[str, Any] = {
        "validation_matches_with_shot_ratings": int(keep.sum()),
        "goals_only_blend_logloss": goals_only_ll,
        "shot_only_logloss": shot_only_ll,
        "link_by_candidate": {k: round(v, 4) for k, v in links.items()},
        "best_blend_by_candidate": {k: {"logloss": v[0], "w_goals_shots_elo": list(v[1])} for k, v in best_by_cfg.items()},
        "chosen": best_label,
    }
    if best_wt[1] <= 0.0 or best_ll >= goals_only_ll:
        report["adopted"] = False
        return cfg, report
    report["adopted"] = True
    return (
        replace(
            cfg,
            shot_stat=stat,
            shot_half_life_days=float(hl_s.split("=")[1]),
            shot_l2_tau=float(tau_s.split("=")[1]),
            shot_link=round(links[best_label], 4),
            blend_with_shots=best_wt,
        ),
        report,
    )


def _min_window_counts(index: ClubRatingsIndex, rows: np.ndarray, window_days: int, step: int) -> np.ndarray:
    """Smaller of the two clubs' match counts in the GLM window [cutoff - window, cutoff) of each row, the cutoff
    snapped to `step` days as in glm_before (domestic-only index): the GLM's n_in_window without fitting it."""
    n_t = int(max(index.hi.max(), index.ai.max())) + 1
    days: list[list[int]] = [[] for _ in range(n_t)]
    for k, (h, a) in enumerate(zip(index.hi.tolist(), index.ai.tolist(), strict=True)):
        days[h].append(int(index.d[k]))
        days[a].append(int(index.d[k]))
    arr = [np.array(x, dtype=np.int64) for x in days]
    out = np.zeros(len(rows), dtype=np.int64)
    for j, k in enumerate(rows.tolist()):
        end = int(index.d[k]) - int(index.d[k]) % step
        out[j] = min(
            int(np.searchsorted(arr[t], end, "left") - np.searchsorted(arr[t], end - window_days, "left"))
            for t in (int(index.hi[k]), int(index.ai[k]))
        )
    return out


def select_club_prior_config(results: list[ClubResult]) -> tuple[ClubPriorConfig, dict[str, Any]]:
    """Walk-forward selection of the club prior on league matches in [CLUB_VALIDATION_START, CLUB_VALIDATION_END).

    GLM (half-life, L2 tau) by 1X2 log-loss with weekly refits, then the GLM window; each GLM candidate is scored with
    its own maximum-likelihood Dixon-Coles ρ, and the chosen GLM's ρ scores every later choice. Elo (K, home
    advantage, goal-margin power) by Elo-only log-loss with the Elo->goals link refitted around the GLM division bases;
    then the GLM/Elo blend weight and shot-based form. Every prediction uses only matches dated before its own kickoff,
    and every match scored precedes the 2015/16 training seasons. Scored rows: both clubs have at least the default
    number of matches in the shortest window tried (the rating threshold itself is chosen last, on the final prior).
    """
    s_ord, e_ord = CLUB_VALIDATION_START.toordinal(), CLUB_VALIDATION_END.toordinal()
    probe = ClubRatingsIndex(results, cache_size=2)
    rows = np.where((probe.d >= s_ord) & (probe.d < e_ord))[0]
    win0 = 1460  # window while half-life and L2 are chosen (the previous fixed value); the window is chosen next
    comps: dict[tuple[float, float, int], tuple[np.ndarray, np.ndarray]] = {}
    for hl in CLUB_GLM_GRID_HALF_LIFE:
        for tau in CLUB_GLM_GRID_TAU:
            cfg = ClubPriorConfig(glm_half_life_days=hl, glm_l2_tau=tau, glm_window_days=win0, glm_refit_step_days=7)
            comps[(hl, tau, win0)] = _club_glm_components(probe.with_config(cfg), rows)
    # match counts depend on the window only: rows rated under the shortest window are rated under every window
    n_check = _min_window_counts(probe, rows, win0, step=7)
    assert np.array_equal(n_check, next(iter(comps.values()))[1]), "window-count shortcut disagrees with the GLM's counts"
    n_short = _min_window_counts(probe, rows, min(CLUB_GLM_GRID_WINDOW), step=7)
    keep = n_short >= ClubPriorConfig().min_matches
    rows_k = rows[keep]
    yh, ya = probe.yh[rows_k], probe.ya[rows_k]
    glm_ll: dict[str, list[float]] = {}
    for (hl, tau, _w), (comp, _n) in comps.items():
        c = comp[keep]
        glm_ll[f"hl={hl:.0f},tau={tau:g}"] = list(_profile_logloss(yh, ya, np.exp(c[:, 0] + c[:, 2]), np.exp(c[:, 1] + c[:, 3])))
    best_hl, best_tau = min(((k[0], k[1]) for k in comps), key=lambda k: glm_ll[f"hl={k[0]:.0f},tau={k[1]:g}"][0])
    win_ll: dict[str, list[float]] = {}
    for win in CLUB_GLM_GRID_WINDOW:
        if (best_hl, best_tau, win) not in comps:
            cfg = ClubPriorConfig(glm_half_life_days=best_hl, glm_l2_tau=best_tau, glm_window_days=win, glm_refit_step_days=7)
            comps[(best_hl, best_tau, win)] = _club_glm_components(probe.with_config(cfg), rows)
        c = comps[(best_hl, best_tau, win)][0][keep]
        win_ll[str(win)] = list(_profile_logloss(yh, ya, np.exp(c[:, 0] + c[:, 2]), np.exp(c[:, 1] + c[:, 3])))
    best_win = int(min(win_ll, key=lambda k: win_ll[k][0]))
    rho = float(win_ll[str(best_win)][1])
    comp = comps[(best_hl, best_tau, best_win)][0][keep]
    del comps

    elo_ll: dict[str, float] = {}
    elo_fit: dict[tuple[float, float, float], tuple[float, ...]] = {}
    for k_f in CLUB_ELO_GRID_K:
        for hfa in CLUB_ELO_GRID_HFA:
            for p_m in ELO_GRID_MARGIN_POWER:
                e_idx = probe.with_config(ClubPriorConfig(elo_k=k_f, elo_home_advantage=hfa, elo_margin_power=p_m))
                coefs = fit_club_elo_link(e_idx, rows_k, comp[:, 0], comp[:, 1])
                pre = e_idx.pre_match_elo()
                dr = (pre[rows_k, 0] - pre[rows_k, 1]) / 400.0
                lh = np.exp(comp[:, 0] + coefs[0] * dr + coefs[1] * dr * dr)
                la = np.exp(comp[:, 1] - coefs[0] * dr + coefs[1] * dr * dr)
                elo_ll[f"k={k_f:g},hfa={hfa:g},p={p_m:g}"] = _ll_brier_1x2(yh, ya, lh, la, rho=rho)[0]
                elo_fit[(k_f, hfa, p_m)] = coefs
    best_k, best_hfa, best_p = min(elo_fit, key=lambda k: elo_ll[f"k={k[0]:g},hfa={k[1]:g},p={k[2]:g}"])
    coefs = elo_fit[(best_k, best_hfa, best_p)]
    e_idx = probe.with_config(ClubPriorConfig(elo_k=best_k, elo_home_advantage=best_hfa, elo_margin_power=best_p))
    pre = e_idx.pre_match_elo()
    dr = (pre[rows_k, 0] - pre[rows_k, 1]) / 400.0
    blend_ll: dict[str, float] = {}
    for w in np.linspace(0.0, 1.0, 11):
        lh = np.exp(comp[:, 0] + w * comp[:, 2] + (1.0 - w) * (coefs[0] * dr + coefs[1] * dr * dr))
        la = np.exp(comp[:, 1] + w * comp[:, 3] + (1.0 - w) * (-coefs[0] * dr + coefs[1] * dr * dr))
        blend_ll[f"{w:.1f}"] = _ll_brier_1x2(yh, ya, lh, la, rho=rho)[0]
    best_w = float(min(blend_ll, key=lambda k: blend_ll[k]))
    cfg = ClubPriorConfig(
        glm_half_life_days=best_hl,
        glm_l2_tau=best_tau,
        glm_window_days=best_win,
        elo_k=best_k,
        elo_home_advantage=best_hfa,
        elo_margin_power=best_p,
        elo_lambda_coefs=coefs,
        blend_w_glm=best_w,
    )
    cfg, shot_report = select_shot_prior(results, cfg, rows_k, comp, dr, rho=rho)
    report = {
        "validation_window": [CLUB_VALIDATION_START.isoformat(), CLUB_VALIDATION_END.isoformat()],
        "validation_matches": int(len(rows_k)),
        "scoring_rho": rho,
        "glm_logloss_and_rho": glm_ll,
        "glm_window_logloss_and_rho": win_ll,
        "elo_logloss": elo_ll,
        "blend_logloss_by_w_glm": blend_ll,
        "shots": shot_report,
    }
    return cfg, report


def select_club_adjustments(
    cfg: ClubPriorConfig, results: list[ClubResult], aliases: dict[str, str], *, rho: float
) -> tuple[ClubPriorConfig, dict[str, Any]]:
    """Short-term adjustments on top of the final prior (cup linking included, as in the app), on the validation
    window's league rows where both clubs are rated."""
    idx = ClubRatingsIndex(results, config=replace(cfg, glm_refit_step_days=7), aliases=aliases, cache_size=8)
    s_ord, e_ord = CLUB_VALIDATION_START.toordinal(), CLUB_VALIDATION_END.toordinal()
    rows = np.where((idx.d >= s_ord) & (idx.d < e_ord) & ~idx.cup_row)[0]
    log_lh, log_la, n_min = club_prior_log_lambdas(idx, rows)
    ok = n_min >= cfg.min_matches
    new_cfg, report = select_adjustments(idx, rows[ok], log_lh[ok], log_la[ok], rho=rho)
    return replace(new_cfg, glm_refit_step_days=cfg.glm_refit_step_days), report


def _season_fallback_lambdas(index: ClubRatingsIndex, rows: np.ndarray, fallback: dict[str, Any]) -> np.ndarray:
    """The app's in-season walk-forward fallback (standings of the season so far) for league `rows`: each
    (division, season) is walked in date order from the fitted global means."""
    pos = {int(k): j for j, k in enumerate(rows.tolist())}
    fb = np.zeros((len(rows), 2))
    groups: dict[tuple[int, int], list[int]] = defaultdict(list)
    for k in rows.tolist():
        groups[(int(index.di[k]), _season_key(date.fromordinal(int(index.d[k]))))].append(int(k))
    for ks in groups.values():
        series = season_walkforward_lambdas_series(
            [(date.fromordinal(int(index.d[k])), int(index.hi[k]), int(index.ai[k]), int(index.yh[k]), int(index.ya[k])) for k in ks],
            fallback["global_home_goals"],
            fallback["global_away_goals"],
            fallback["k_team"],
            fallback["k_base"],
        )
        for k, pair in zip(ks, series, strict=True):
            fb[pos[k]] = pair
    return fb


def _rating_threshold_logloss(
    cfg: ClubPriorConfig,
    p: ClubPriorParts,
    yh: np.ndarray,
    ya: np.ndarray,
    fb: np.ndarray,
    thresholds: tuple[int, ...],
    *,
    rho: float,
) -> tuple[dict[str, float], dict[str, float]]:
    """Log-loss over ALL the league rows of `p` when the prior is used where both clubs have >= t matches in the
    window and the in-season fallback `fb` otherwise (as in the app), per threshold t; and the share the prior covers."""
    ll: dict[str, float] = {}
    share: dict[str, float] = {}
    for t in thresholds:
        log_lh, log_la = compose_club_log_lambdas(cfg, p, t)
        use = p.n_min >= t
        ll[str(t)] = _ll_brier_1x2(yh, ya, np.where(use, np.exp(log_lh), fb[:, 0]), np.where(use, np.exp(log_la), fb[:, 1]), rho=rho)[0]
        share[str(t)] = round(float(use.mean()), 4)
    return ll, share


def select_club_min_matches(
    cfg: ClubPriorConfig, results: list[ClubResult], aliases: dict[str, str], fallback: dict[str, Any], *, rho: float
) -> tuple[ClubPriorConfig, dict[str, Any]]:
    """How many league matches in the window a club needs before the prior is used instead of the in-season
    fallback: chosen on ALL validation league matches with the final prior (shot form uses the same threshold)."""
    idx = ClubRatingsIndex(results, config=replace(cfg, glm_refit_step_days=7), aliases=aliases, cache_size=8)
    s_ord, e_ord = CLUB_VALIDATION_START.toordinal(), CLUB_VALIDATION_END.toordinal()
    rows = np.where((idx.d >= s_ord) & (idx.d < e_ord) & ~idx.cup_row)[0]
    fb = _season_fallback_lambdas(idx, rows, fallback)
    ll, share = _rating_threshold_logloss(
        idx.config, club_prior_parts(idx, rows), idx.yh[rows], idx.ya[rows], fb, MIN_MATCHES_GRID, rho=rho
    )
    best = int(min(ll, key=lambda k: ll[k]))
    report = {"validation_matches": int(len(rows)), "logloss_by_min_matches": ll, "share_rated": share, "chosen": best}
    return replace(cfg, min_matches=best), report


def _season_key(d: date) -> int:
    """European-style season id (July-June) used to group the walk-forward fallback."""
    return d.year if d.month >= 7 else d.year - 1


def fit_season_fallback(results: list[ClubResult], *, rho: float) -> dict[str, Any]:
    """Leak-free fallback prior for competitions without rating coverage (women's leagues, older seasons, ISL):
    each team's earlier goals for / against in the SAME competition, shrunk toward the competition's earlier
    home / away means, which are themselves shrunk toward global means. Shrinkage strengths (pseudo-matches) are
    chosen by 1X2 log-loss on the validation seasons; global means are those seasons' league averages."""
    val = [r for r in results if CLUB_VALIDATION_START <= r.match_date < CLUB_VALIDATION_END]
    base_h = float(np.mean([r.home_score for r in val]))
    base_a = float(np.mean([r.away_score for r in val]))
    by_comp: dict[tuple[str, int], list[ClubResult]] = defaultdict(list)
    for r in val:
        by_comp[(r.division, _season_key(r.match_date))].append(r)
    groups = [sorted(g, key=lambda r: r.match_date) for g in by_comp.values()]
    yh = np.array([r.home_score for g in groups for r in g], dtype=np.float64)
    ya = np.array([r.away_score for g in groups for r in g], dtype=np.float64)
    grid: dict[str, float] = {}
    for k_team in (2.0, 4.0, 6.0, 8.0, 12.0, 16.0, 24.0):
        for k_base in (10.0, 20.0, 40.0, 80.0, 160.0, 320.0, 640.0, 1280.0):
            lam = np.array(
                [
                    lam_pair
                    for g in groups
                    for lam_pair in season_walkforward_lambdas_series(
                        [(r.match_date, r.home, r.away, r.home_score, r.away_score) for r in g], base_h, base_a, k_team, k_base
                    )
                ]
            )
            grid[f"k_team={k_team:g},k_base={k_base:g}"] = _ll_brier_1x2(yh, ya, lam[:, 0], lam[:, 1], rho=rho)[0]
    best = min(grid, key=lambda k: grid[k])
    k_team, k_base = (float(p.split("=")[1]) for p in best.split(","))
    return {
        "global_home_goals": round(base_h, 4),
        "global_away_goals": round(base_a, 4),
        "k_team": k_team,
        "k_base": k_base,
        "validation_matches": int(len(yh)),
        "validation_logloss": grid,
    }


def fit_posture_multipliers(
    acc: dict[str, list[float]],
    by_match: dict[str, dict[int, list[float]]],
    n_boot: int = 400,
    seed: int = 7,
) -> dict[str, dict[str, float]]:
    """Posture multipliers = (xG for / prior-expected for) and (xG against / prior-expected against), relative to
    'balanced'. `acc[p]` = [minutes, xG for, xG against, expected for, expected against]; `by_match[p][mid]` holds the
    same four sums per match for a match-cluster bootstrap standard error."""
    rng = np.random.default_rng(seed)
    bal = acc["balanced"]
    base_att, base_def = bal[1] / bal[3], bal[2] / bal[4]
    bal_rows = np.array(list(by_match["balanced"].values()))
    out: dict[str, dict[str, float]] = {}
    for posture in ("low_block", "balanced", "high_press", "all_out_attack"):
        a = acc.get(posture)
        if a is None or a[0] < POSTURE_MIN_MINUTES:
            continue
        if posture == "balanced":
            out[posture] = {"attack_mult": 1.0, "defense_mult": 1.0, "sample_minutes": round(a[0], 1), "attack_se": 0.0, "defense_se": 0.0}
            continue
        rows = np.array(list(by_match[posture].values()))
        boots = []
        for _ in range(n_boot):
            r = rows[rng.integers(0, len(rows), len(rows))].sum(axis=0)
            b = bal_rows[rng.integers(0, len(bal_rows), len(bal_rows))].sum(axis=0)
            boots.append(((r[0] / r[2]) / (b[0] / b[2]), (r[1] / r[3]) / (b[1] / b[3])))
        bt = np.array(boots)
        out[posture] = {
            "attack_mult": round((a[1] / a[3]) / base_att, 4),
            "defense_mult": round((a[2] / a[4]) / base_def, 4),
            "sample_minutes": round(a[0], 1),
            "attack_se": round(float(bt[:, 0].std(ddof=1)), 4),
            "defense_se": round(float(bt[:, 1].std(ddof=1)), 4),
        }
    return out


def fit_red_card_effects(snaps: list[dict[str, Any]], prior_fn: Any) -> dict[str, Any]:
    """Poisson regression of each team's goals per match-minute on its own / the opponent's red cards, with the
    leak-free pre-match prior as offset and 5-minute time bins + game state (lead / trail by 1 / 2+) as controls:
        log E[goals_t,m] = log(λ0_t / 90) + bin[m] + gs[state] − β_self·reds_own + β_opp·reds_opp
    Also returns the empirical red-card hazard per team-minute (home / away)."""
    n_min = 96  # minute intervals [0,1) .. [95, end)
    feats: list[np.ndarray] = []
    ys: list[np.ndarray] = []
    offs: list[np.ndarray] = []
    reds_home = reds_away = 0
    for sn in snaps:
        lh0, la0 = prior_fn(sn)
        mins = np.arange(n_min, dtype=np.float64)
        for side, team, opp, lam0 in ((0, sn["h_team"], sn["a_team"], lh0), (1, sn["a_team"], sn["h_team"], la0)):
            g_own = np.array([t for t, tn in sn["goals"] if tn == team], dtype=np.float64)
            g_opp = np.array([t for t, tn in sn["goals"] if tn == opp], dtype=np.float64)
            r_own = np.array([t for t, tn in sn["reds"] if tn == team], dtype=np.float64)
            r_opp = np.array([t for t, tn in sn["reds"] if tn == opp], dtype=np.float64)
            if side == 0:
                reds_home += len(r_own)
            else:
                reds_away += len(r_own)
            y = np.bincount(np.minimum(n_min - 1, np.floor(g_own).astype(np.int64)), minlength=n_min).astype(np.float64)
            diff = (g_own[:, None] < mins[None, :]).sum(0) - (g_opp[:, None] < mins[None, :]).sum(0) if (len(g_own) or len(g_opp)) else np.zeros(n_min)
            x = np.zeros((n_min, 20 + 4 + 2))
            x[np.arange(n_min), np.minimum(19, (mins // 5).astype(np.int64))] = 1.0
            x[:, 20] = diff == 1
            x[:, 21] = diff >= 2
            x[:, 22] = diff == -1
            x[:, 23] = diff <= -2
            x[:, 24] = (r_own[:, None] < mins[None, :]).sum(0) if len(r_own) else 0.0
            x[:, 25] = (r_opp[:, None] < mins[None, :]).sum(0) if len(r_opp) else 0.0
            feats.append(x)
            ys.append(y)
            offs.append(np.full(n_min, math.log(max(1e-3, lam0) / 90.0)))
    x_all, y_all, o_all = np.vstack(feats), np.concatenate(ys), np.concatenate(offs)

    def _nll(b: np.ndarray) -> tuple[float, np.ndarray]:
        eta = o_all + x_all @ b
        mu = np.exp(eta)
        return float(np.sum(mu - y_all * eta)), x_all.T @ (mu - y_all)

    b = minimize(_nll, np.zeros(x_all.shape[1]), jac=True, method="L-BFGS-B").x
    mu = np.exp(o_all + x_all @ b)
    cov = np.linalg.pinv((x_all * mu[:, None]).T @ x_all)
    se = np.sqrt(np.diag(cov))
    team_minutes = len(snaps) * 90.0
    return {
        "beta_self": round(float(-b[24]), 4),
        "beta_self_se": round(float(se[24]), 4),
        "beta_opp": round(float(b[25]), 4),
        "beta_opp_se": round(float(se[25]), 4),
        "n_matches": len(snaps),
        "n_red_cards": reds_home + reds_away,
        "hazard_home_per_min": round(reds_home / team_minutes, 6),
        "hazard_away_per_min": round(reds_away / team_minutes, 6),
    }


def _isotonic_non_increasing(values: Sequence[float], weights: Sequence[float]) -> list[float]:
    """Weighted least-squares fit of `values` under the constraint that it never increases (pool adjacent
    violators)."""
    blocks: list[list[float]] = []  # [weighted mean, weight, number of values pooled]
    for v, w in zip(values, weights, strict=True):
        blocks.append([float(v), float(w), 1.0])
        while len(blocks) > 1 and blocks[-2][0] < blocks[-1][0]:
            m2, w2, n2 = blocks.pop()
            m1, w1, n1 = blocks.pop()
            blocks.append([(m1 * w1 + m2 * w2) / (w1 + w2), w1 + w2, n1 + n2])
    return [m for m, _w, n in blocks for _ in range(int(n))]


def fit_stoppage_remaining(stoppages: Sequence[float]) -> dict[str, Any]:
    """Second-half stoppage still to come in a match still being played after k minutes of it, for k = 0, 1, ... up
    to the 99th percentile of the stoppage: the mean of (stoppage - k) over the matches whose stoppage lasted longer
    than k, made non-increasing in k by weighted isotonic regression (weights: those matches), so the time left never
    grows as stoppage goes on. The app adds it to the stoppage already played (`match_timeline.expected_stoppage`);
    an estimated clock runs to the 99th percentile at most."""
    s = np.asarray(stoppages, dtype=np.float64)
    p99 = float(np.percentile(s, 99))
    played = list(range(int(math.floor(p99)) + 1))  # every k here has matches beyond it: k <= p99 < max
    means = [float(np.mean(s[s > k] - k)) for k in played]
    counts = [int(np.sum(s > k)) for k in played]
    remaining = _isotonic_non_increasing(means, counts)
    return {
        "played_min": played,
        "expected_remaining_min": [round(v, 3) for v in remaining],
        "matches_still_playing": counts,
        "p99_min": round(p99, 2),
    }


def fit_fatigue_curve(count: np.ndarray, expo: np.ndarray) -> dict[str, Any]:
    """Fit the engine's linear retention curve r(m) = 1 − slope·max(0, m − onset)/35 (m = minutes on the pitch) to
    outfield players' pressing rate, with elapsed-match-time 5' bins as nuisance (so substitutes coming on late
    separate fatigue from the game's overall tempo). Onset profiled on a 5' grid; floor = r at the longest observed
    spell (no extrapolation beyond the data)."""
    on_mid = np.arange(FAT_BINS) * 5.0 + 2.5
    ok_rows = expo.sum(axis=1) > 0

    def _fit(onset: float) -> tuple[float, float]:
        hinge = np.maximum(0.0, on_mid - onset) / 35.0

        def _nll(sl: np.ndarray) -> float:
            r = np.clip(1.0 - sl[0] * hinge, 1e-4, None)
            # profile out the elapsed-time bins: a_i = log(sum_j c_ij / sum_j e_ij r_j)
            denom = (expo * r[None, :]).sum(axis=1)
            a = np.log(np.maximum(1e-12, count.sum(axis=1)) / np.maximum(1e-12, denom))
            mu = np.exp(a)[:, None] * expo * r[None, :]
            return float(np.sum((mu - count * np.log(np.maximum(1e-12, mu)))[ok_rows]))

        res = minimize(_nll, np.array([0.1]), method="L-BFGS-B", bounds=[(0.0, 2.0)])
        return float(res.x[0]), float(res.fun)

    grid = {onset: _fit(onset) for onset in np.arange(0.0, 85.0, 5.0)}
    best_onset = min(grid, key=lambda k: grid[k][1])
    slope = grid[best_onset][0]
    last_bin = int(np.max(np.nonzero(expo.sum(axis=0) > 0.01 * expo.sum(axis=0).max())[0]))
    max_obs = float(on_mid[last_bin])
    floor = 1.0 - slope * max(0.0, max_obs - best_onset) / 35.0
    return {
        "onset_minute": float(best_onset),
        "decay_per_35m": round(slope, 4),
        "floor": round(floor, 4),
        "max_observed_minutes_on_pitch": max_obs,
        "pressing_actions": int(count.sum()),
        "player_minutes": round(float(expo.sum()), 1),
        "nll_by_onset": {f"{k:g}": round(v[1], 2) for k, v in grid.items()},
    }


def club_fresh_test(index: ClubRatingsIndex, fallback: dict[str, Any], *, rho: float) -> dict[str, Any]:
    """Score the final club prior on league seasons nothing was tuned on (2016/17 .. 2025/26), next to two
    baselines: division home/away base rates only, and the in-season walk-forward fallback. Also re-checks the rating
    threshold: log-loss over ALL league matches (prior where both clubs are rated, fallback elsewhere, as in the app)
    for the chosen threshold and the previous fixed one."""
    s_ord, e_ord = CLUB_FRESH_TEST_START.toordinal(), CLUB_FRESH_TEST_END.toordinal()
    idx7 = index.with_config(replace(index.config, glm_refit_step_days=7))
    cfg = idx7.config
    all_rows = np.where((idx7.d >= s_ord) & (idx7.d < e_ord) & ~idx7.cup_row)[0]  # domestic league matches only
    parts_all = club_prior_parts(idx7, all_rows)
    fb_all = _season_fallback_lambdas(idx7, all_rows, fallback)
    t_now, t_old = int(cfg.min_matches), ClubPriorConfig().min_matches
    thr_ll, thr_share = _rating_threshold_logloss(
        cfg, parts_all, idx7.yh[all_rows], idx7.ya[all_rows], fb_all, tuple(sorted({t_now, t_old})), rho=rho
    )
    keep = parts_all.n_min >= t_now
    rows, p, fb = all_rows[keep], parts_all.take(keep), fb_all[keep]
    comp = p.comp
    lh_goals, la_goals = (np.exp(x) for x in compose_club_log_lambdas(cfg, p, t_now, shots=False, adjust=False))
    lh_noadj, la_noadj = (np.exp(x) for x in compose_club_log_lambdas(cfg, p, t_now, adjust=False))
    lh, la = (np.exp(x) for x in compose_club_log_lambdas(cfg, p, t_now))
    has_shots = (p.sn >= shot_threshold(cfg)) if p.sn is not None else np.zeros(len(rows), dtype=bool)
    ablation: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    if cfg.uses_adjustments:
        groups_on = cfg.adjust_groups
        for i, g in enumerate(groups_on):  # drop one group, keep the others' fitted coefficients
            kept = [j for j in range(len(groups_on)) if j != i]
            sub = replace(
                cfg,
                adjust_groups=tuple(groups_on[j] for j in kept),
                adjust_coefs=tuple(c for j in kept for c in cfg.adjust_coefs[2 * j : 2 * j + 2]),
            )
            ph, pa = compose_club_log_lambdas(cfg, p, t_now, adjust_cfg=sub)
            ablation[g] = (np.exp(ph), np.exp(pa))
    yh, ya = idx7.yh[rows], idx7.ya[rows]
    big5 = np.isin(np.array([idx7.divisions[int(d)] for d in idx7.di[rows]]), ["E0", "SP1", "I1", "D1", "F1"])
    out: dict[str, Any] = {
        "window": [CLUB_FRESH_TEST_START.isoformat(), CLUB_FRESH_TEST_END.isoformat()],
        "scoring_rho": rho,
        "rating_threshold_check": {
            "n_league_matches": int(len(all_rows)),
            "chosen_min_matches": t_now,
            "logloss_all_league_matches_by_min_matches": thr_ll,
            "share_rated": thr_share,
        },
    }
    cls = np.where(yh > ya, 0, np.where(yh == ya, 1, 2))
    ll_final = -np.log(np.maximum(1e-9, inplay_model.kickoff_outcome_probs(lh, la, rho)[np.arange(len(cls)), cls]))
    ll_goals = -np.log(np.maximum(1e-9, inplay_model.kickoff_outcome_probs(lh_goals, la_goals, rho)[np.arange(len(cls)), cls]))
    groups = [("all_divisions", np.ones(len(rows), dtype=bool)), ("big5_top_flights", big5)]
    if idx7.config.uses_shots:
        groups.append(("with_shot_ratings", has_shots))
    for label, m in groups:
        if not m.any():
            continue
        out[label] = {
            "n_matches": int(m.sum()),
            "club_prior": _ll_brier_1x2(yh[m], ya[m], lh[m], la[m], rho=rho),
            "division_base_rates_only": _ll_brier_1x2(yh[m], ya[m], np.exp(comp[m, 0]), np.exp(comp[m, 1]), rho=rho),
            "in_season_walkforward_fallback": _ll_brier_1x2(yh[m], ya[m], fb[m, 0], fb[m, 1], rho=rho),
        }
        if idx7.config.uses_adjustments:
            ll_noadj = _row_logloss(yh[m], ya[m], lh_noadj[m], la_noadj[m], rho=rho)
            d_adj = ll_noadj - ll_final[m]
            out[label]["club_prior_without_adjustments"] = _ll_brier_1x2(yh[m], ya[m], lh_noadj[m], la_noadj[m], rho=rho)
            out[label]["logloss_gain_vs_without_adjustments"] = round(float(d_adj.mean()), 5)
            out[label]["adjustment_gain_se"] = round(float(d_adj.std(ddof=1) / math.sqrt(len(d_adj))), 5) if len(d_adj) > 1 else None
            out[label]["logloss_dropping_group"] = {
                g: round(float(_row_logloss(yh[m], ya[m], ph[m], pa[m], rho=rho).mean()), 5) for g, (ph, pa) in ablation.items()
            }
        if idx7.config.uses_shots:
            diff = ll_goals[m] - ll_final[m]
            out[label]["n_with_shot_ratings"] = int(has_shots[m].sum())
            out[label]["club_prior_goals_only"] = _ll_brier_1x2(yh[m], ya[m], lh_goals[m], la_goals[m], rho=rho)
            out[label]["logloss_gain_vs_goals_only"] = round(float(diff.mean()), 5)
            out[label]["gain_se"] = round(float(diff.std(ddof=1) / math.sqrt(len(diff))), 5) if len(diff) > 1 else None
    return out


def _walkforward_predictions(index: ClubRatingsIndex, rows: list[ClubResult]) -> list[tuple[float, float] | None]:
    """Leak-free (λ_H, λ_A) for each listed match through the public prediction path (None if not rateable)."""
    return [
        index.predict_ids(r.home, r.away, r.match_date, neutral=r.neutral, division=r.division)
        for r in sorted(rows, key=lambda r: r.match_date)
    ]


def _per_match_logloss(rows: list[ClubResult], preds: list[tuple[float, float]], *, rho: float) -> np.ndarray:
    yh = np.array([r.home_score for r in rows], dtype=np.float64)
    ya = np.array([r.away_score for r in rows], dtype=np.float64)
    lam = np.array(preds, dtype=np.float64)
    probs = inplay_model.kickoff_outcome_probs(lam[:, 0], lam[:, 1], rho)
    cls = np.where(yh > ya, 0, np.where(yh == ya, 1, 2))
    return -np.log(np.maximum(1e-9, probs[np.arange(len(cls)), cls]))


def select_cup_linking(
    base_cfg: ClubPriorConfig,
    domestic: list[ClubResult],
    cups: list[ClubResult],
    aliases: dict[str, str],
    *,
    rho: float,
) -> tuple[ClubPriorConfig, dict[str, Any]]:
    """Choose Elo cup K and GLM country-offset L2 on UCL validation seasons (walk-forward, weekly refits), keeping
    only settings whose domestic log-loss on one validation season is within DOMESTIC_GUARD_TOL of the domestic-only
    model. (0, inf) IS the domestic-only model, so linking is adopted only if it helps."""
    val_cup = sorted(
        (r for r in cups if CUP_VALIDATION_START <= r.match_date < CUP_VALIDATION_END), key=lambda r: r.match_date
    )
    g0, g1 = CUP_DOMESTIC_GUARD
    val_dom = sorted((r for r in domestic if g0 <= r.match_date < g1), key=lambda r: r.match_date)
    preds: dict[tuple[float, float], tuple[list[Any], list[Any]]] = {}
    for k_cup in CUP_LINK_GRID_K:
        for tau_c in CUP_LINK_GRID_TAU:
            cfg = replace(base_cfg, elo_cup_k=k_cup, glm_country_tau=tau_c, glm_refit_step_days=7)
            idx = ClubRatingsIndex(domestic + cups, config=cfg, aliases=aliases, cache_size=8)
            preds[(k_cup, tau_c)] = (_walkforward_predictions(idx, val_cup), _walkforward_predictions(idx, val_dom))
    ok_cup = [all(p[0][i] is not None for p in preds.values()) for i in range(len(val_cup))]
    ok_dom = [all(p[1][i] is not None for p in preds.values()) for i in range(len(val_dom))]
    cup_rows = [r for r, ok in zip(val_cup, ok_cup, strict=True) if ok]
    dom_rows = [r for r, ok in zip(val_dom, ok_dom, strict=True) if ok]
    cup_ll: dict[str, float] = {}
    dom_ll: dict[str, float] = {}
    for key, (pc, pd_) in preds.items():
        label = f"k={key[0]:g},tau={key[1]:g}"
        cup_ll[label] = round(float(_per_match_logloss(cup_rows, [x for x, ok in zip(pc, ok_cup, strict=True) if ok], rho=rho).mean()), 5)
        dom_ll[label] = round(float(_per_match_logloss(dom_rows, [x for x, ok in zip(pd_, ok_dom, strict=True) if ok], rho=rho).mean()), 5)
    base_label = f"k=0,tau={math.inf:g}"
    allowed = [lbl for lbl in cup_ll if dom_ll[lbl] <= dom_ll[base_label] + DOMESTIC_GUARD_TOL]
    best = min(allowed, key=lambda lbl: cup_ll[lbl])
    k_best, tau_best = (float(part.split("=")[1]) for part in best.split(","))
    report = {
        "cup_validation_window": [CUP_VALIDATION_START.isoformat(), CUP_VALIDATION_END.isoformat()],
        "cup_validation_matches": len(cup_rows),
        "domestic_guard_window": [g0.isoformat(), g1.isoformat()],
        "domestic_guard_matches": len(dom_rows),
        "domestic_guard_tolerance": DOMESTIC_GUARD_TOL,
        "cup_logloss": cup_ll,
        "domestic_logloss": dom_ll,
        "chosen": best,
    }
    return replace(base_cfg, elo_cup_k=k_best, glm_country_tau=tau_best), report


def cup_fresh_test(
    linked_cfg: ClubPriorConfig, domestic: list[ClubResult], cups: list[ClubResult], aliases: dict[str, str], *, rho: float
) -> dict[str, Any]:
    """European cup matches 2016/17-2025/26 (never used for any choice): league-linked prior vs the domestic-only
    (equal league strength) prior vs pre-window average cup goals, with a paired per-match log-loss difference."""
    test = sorted(
        (r for r in cups if CLUB_FRESH_TEST_START <= r.match_date < CLUB_FRESH_TEST_END), key=lambda r: r.match_date
    )
    linked = ClubRatingsIndex(
        domestic + cups, config=replace(linked_cfg, glm_refit_step_days=7), aliases=aliases, cache_size=8
    )
    equal = ClubRatingsIndex(
        domestic,
        config=replace(linked_cfg, elo_cup_k=0.0, glm_country_tau=math.inf, glm_refit_step_days=7),
        aliases=aliases,
        cache_size=8,
    )
    p_link, p_eq = _walkforward_predictions(linked, test), _walkforward_predictions(equal, test)
    rows = [r for r, a, b in zip(test, p_link, p_eq, strict=True) if a is not None and b is not None]
    pl = [a for a, b in zip(p_link, p_eq, strict=True) if a is not None and b is not None]
    pe = [b for a, b in zip(p_link, p_eq, strict=True) if a is not None and b is not None]
    before = [r for r in cups if r.match_date < CLUB_FRESH_TEST_START]
    flat = (float(np.mean([r.home_score for r in before])), float(np.mean([r.away_score for r in before])))
    ll_l, ll_e = _per_match_logloss(rows, pl, rho=rho), _per_match_logloss(rows, pe, rho=rho)
    ll_f = _per_match_logloss(rows, [flat] * len(rows), rho=rho)
    out: dict[str, Any] = {"window": [CLUB_FRESH_TEST_START.isoformat(), CLUB_FRESH_TEST_END.isoformat()]}
    big5 = np.array([r.home[:3] in BIG5_COUNTRIES and r.away[:3] in BIG5_COUNTRIES for r in rows])
    cross = np.array([r.home[:3] != r.away[:3] for r in rows])
    for label, m in (("all", np.ones(len(rows), dtype=bool)), ("cross_country", cross), ("big5_vs_big5", big5), ("involving_non_big5", ~big5)):
        if not m.any():
            continue
        diff = ll_e[m] - ll_l[m]
        out[label] = {
            "n_matches": int(m.sum()),
            "logloss_linked": round(float(ll_l[m].mean()), 5),
            "logloss_equal_strength": round(float(ll_e[m].mean()), 5),
            "logloss_pre_window_average": round(float(ll_f[m].mean()), 5),
            "gain_vs_equal_strength": round(float(diff.mean()), 5),
            "gain_se": round(float(diff.std(ddof=1) / math.sqrt(len(diff))), 5) if len(diff) > 1 else None,
        }
    return out


def select_cup_only_ratings(
    base_cfg: ClubPriorConfig,
    domestic: list[ClubResult],
    cups: list[ClubResult],
    cup_only: list[ClubResult],
    aliases: dict[str, str],
    *,
    rho: float,
    fallback: tuple[float, float],
) -> tuple[ClubPriorConfig, dict[str, Any]]:
    """Clubs from countries without league data: choose the L2 strengths of their cup-fitted ratings on the cup
    matches with such a club in the cup validation seasons (walk-forward, weekly refits), and adopt the ratings only if
    they beat the app's fallback prior (`fallback`, what such fixtures get without them) on those matches. The league
    fit underneath is the final one (`base_cfg`) and does not depend on these choices."""
    val = sorted(
        (r for r in cup_only if CUP_VALIDATION_START <= r.match_date < CUP_VALIDATION_END), key=lambda r: r.match_date
    )
    report: dict[str, Any] = {
        "validation_window": [CUP_VALIDATION_START.isoformat(), CUP_VALIDATION_END.isoformat()],
        "validation_matches_with_a_cup_only_club": len(val),
    }
    cfg0 = replace(base_cfg, cup_only_clubs=True, glm_refit_step_days=7)
    if not cfg0.uses_cup_only or not val:
        report.update(adopted=False, reason="no country offsets in the league fit" if not cfg0.uses_cup_only else "no data")
        return replace(base_cfg, cup_only_clubs=False), report
    # cache every weekly league fit of the window: the grid only refits the (cheap) cup-only step
    idx = ClubRatingsIndex(domestic + cups + cup_only, config=cfg0, aliases=aliases, cache_size=400)
    preds: dict[tuple[float, float], list[Any]] = {}
    for tau in CUP_ONLY_GRID_TAU:
        for tau_c in CUP_ONLY_GRID_COUNTRY_TAU:
            idx.set_cup_only_shrinkage(tau, tau_c)
            preds[(tau, tau_c)] = _walkforward_predictions(idx, val)
    ok = [all(p[i] is not None for p in preds.values()) for i in range(len(val))]
    rows = [r for r, k in zip(val, ok, strict=True) if k]
    if not rows:
        report.update(adopted=False, reason="no validation match rated")
        return replace(base_cfg, cup_only_clubs=False), report
    ll_fb = float(_per_match_logloss(rows, [fallback] * len(rows), rho=rho).mean())
    lls: dict[str, float] = {}
    for (tau, tau_c), p in preds.items():
        rated = [x for x, k in zip(p, ok, strict=True) if k]
        lls[f"tau={tau:g},country_tau={tau_c:g}"] = round(float(_per_match_logloss(rows, rated, rho=rho).mean()), 5)
    best = min(lls, key=lambda lbl: lls[lbl])
    tau_b, tau_c_b = (float(part.split("=")[1]) for part in best.split(","))
    adopted = lls[best] < ll_fb
    report.update(
        rated_matches=len(rows),
        not_rated_first_cup_match=len(val) - len(rows),
        fallback_lambdas=list(fallback),
        logloss_fallback=round(ll_fb, 5),
        logloss=lls,
        chosen=best,
        adopted=adopted,
    )
    return replace(base_cfg, cup_only_clubs=adopted, cup_only_l2_tau=tau_b, cup_only_country_tau=tau_c_b), report


def cup_only_fresh_test(
    cfg: ClubPriorConfig,
    domestic: list[ClubResult],
    cups: list[ClubResult],
    cup_only: list[ClubResult],
    aliases: dict[str, str],
    *,
    rho: float,
    fallback: tuple[float, float],
) -> dict[str, Any]:
    """Cup matches with a club from a country without league data, 2016/17-2025/26 (never used for any choice): the
    cup-fitted ratings vs the app's fallback prior vs pre-window average cup goals, paired per-match log-loss."""
    test = sorted(
        (r for r in cup_only if CLUB_FRESH_TEST_START <= r.match_date < CLUB_FRESH_TEST_END), key=lambda r: r.match_date
    )
    out: dict[str, Any] = {
        "window": [CLUB_FRESH_TEST_START.isoformat(), CLUB_FRESH_TEST_END.isoformat()],
        "matches_with_a_cup_only_club": len(test),
    }
    if not cfg.uses_cup_only or not test:
        return out
    idx = ClubRatingsIndex(
        domestic + cups + cup_only, config=replace(cfg, glm_refit_step_days=7), aliases=aliases, cache_size=8
    )
    preds = _walkforward_predictions(idx, test)
    rows = [r for r, p in zip(test, preds, strict=True) if p is not None]
    rated = [p for p in preds if p is not None]
    out["rated"] = len(rows)
    out["not_rated_first_cup_match"] = len(test) - len(rows)
    if not rows:
        return out
    before = [r for r in cups + cup_only if r.match_date < CLUB_FRESH_TEST_START]
    flat = (float(np.mean([r.home_score for r in before])), float(np.mean([r.away_score for r in before])))
    ll_r = _per_match_logloss(rows, rated, rho=rho)
    ll_fb = _per_match_logloss(rows, [fallback] * len(rows), rho=rho)
    ll_avg = _per_match_logloss(rows, [flat] * len(rows), rho=rho)
    both = np.array([is_cup_only_team(r.home) and is_cup_only_team(r.away) for r in rows])
    for label, m in (("all", np.ones(len(rows), dtype=bool)), ("league_club_vs_cup_only", ~both), ("both_cup_only", both)):
        if not m.any():
            continue
        diff = ll_fb[m] - ll_r[m]
        out[label] = {
            "n_matches": int(m.sum()),
            "logloss_cup_only_rating": round(float(ll_r[m].mean()), 5),
            "logloss_fallback": round(float(ll_fb[m].mean()), 5),
            "logloss_pre_window_average": round(float(ll_avg[m].mean()), 5),
            "gain_vs_fallback": round(float(diff.mean()), 5),
            "gain_se": round(float(diff.std(ddof=1) / math.sqrt(len(diff))), 5) if len(diff) > 1 else None,
        }
    lam = np.array(rated, dtype=np.float64)
    out["mean_goals_predicted"] = [round(float(lam[:, 0].mean()), 3), round(float(lam[:, 1].mean()), 3)]
    out["mean_goals_actual"] = [
        round(float(np.mean([r.home_score for r in rows])), 3), round(float(np.mean([r.away_score for r in rows])), 3)
    ]
    return out


def intl_fresh_test(index: InternationalRatingsIndex, start: str, end: str, *, rho: float) -> dict[str, Any]:
    """Score the final national-team prior on competitive internationals after the validation window (untouched by
    any tuning; the StatsBomb holdout tournaments are a small part of this period). Teams below the rating threshold
    get the pre-window average, as in the app."""
    _w, ll_by_w, n = select_intl_blend_weight(index, start, end, rho=rho)
    rows = _intl_rows(index, start, end)
    yh, ya = index.yh[rows], index.ya[rows]
    base_h, base_a = _intl_pre_window_average(index, start)
    flat = _ll_brier_1x2(yh, ya, np.full(len(rows), base_h), np.full(len(rows), base_a), rho=rho)
    w = float(index.config.blend_w_glm)
    lam_glm, n_min = _intl_glm_walkforward(index, rows, start, end)
    lam = np.exp(w * np.log(lam_glm) + (1.0 - w) * np.log(_intl_elo_lambdas(index, rows)))
    use = n_min >= int(index.config.min_matches)
    system = _ll_brier_1x2(yh, ya, np.where(use, lam[:, 0], base_h), np.where(use, lam[:, 1], base_a), rho=rho)
    return {
        "window": [start, end],
        "n_matches": n,
        "scoring_rho": rho,
        "logloss_brier_app_prior": system,
        "share_rated": round(float(use.mean()), 4),
        "logloss_chosen_blend_all_rated": ll_by_w[f"{index.config.blend_w_glm:.1f}"],
        "logloss_by_w_glm_for_reference": ll_by_w,
        "logloss_brier_pre_window_average_goals": flat,
    }


def ensure_statsbomb_club_catalog(client: httpx.Client) -> list[dict[str, Any]]:
    """Every men's club match in the cached StatsBomb catalog (league seasons + European cup finals)."""
    comps = json.loads(ensure_cached_bytes(client, "competitions.json").decode("utf-8"))
    out: list[dict[str, Any]] = []
    for c in comps:
        if c.get("competition_gender") != "male" or c.get("competition_international"):
            continue
        cid, sid = int(c["competition_id"]), int(c["season_id"])
        for m in read_cached_json(client, f"matches/{cid}/{sid}.json"):
            if m.get("home_score") is None or not m.get("match_date"):
                continue
            out.append(
                {
                    "match_id": int(m["match_id"]),
                    "cid": cid,
                    "sid": sid,
                    "date": date.fromisoformat(str(m["match_date"])[:10]),
                    "home": m["home_team"]["home_team_name"],
                    "away": m["away_team"]["away_team_name"],
                    "hs": int(m["home_score"]),
                    "as": int(m["away_score"]),
                }
            )
    return out


def ensure_openfootball_fixtures(client: httpx.Client) -> list[tuple[date, str, str, int, int, str | None]]:
    """Recent openfootball (public-domain) league fixtures, used ONLY to learn club-name aliases by fixture matching."""
    cache = CACHE_DIR / "openfootball"
    cache.mkdir(parents=True, exist_ok=True)
    jobs = [(f"{y}-{(y + 1) % 100:02d}", code, div) for y in range(2010, 2026) for code, div in OPENFOOTBALL_TO_DIVISION.items()]
    jobs += [(str(y), "mls", "USA") for y in range(2020, 2027)]
    out: list[tuple[date, str, str, int, int, str | None]] = []
    for season, code, div in jobs:
        path = cache / f"{season}-{code}.json"
        miss = path.with_suffix(".missing")
        if not path.exists() and not miss.exists():
            resp = client.get(f"https://raw.githubusercontent.com/openfootball/football.json/master/{season}/{code}.json")
            if resp.status_code != 200:
                miss.write_text(str(resp.status_code), encoding="utf-8")
                continue
            path.write_bytes(resp.content)
        if not path.exists():
            continue
        for m in json.loads(path.read_text(encoding="utf-8")).get("matches", []):
            sc = m.get("score")
            ft = sc.get("ft") if isinstance(sc, dict) else sc
            if ft is None and m.get("score1") is not None:
                ft = [m.get("score1"), m.get("score2")]
            if not isinstance(ft, list) or len(ft) != 2 or not m.get("date"):
                continue
            try:
                out.append((date.fromisoformat(m["date"][:10]), m["team1"], m["team2"], int(ft[0]), int(ft[1]), div))
            except (ValueError, TypeError, KeyError):
                continue
    return out


def ensure_openfootball_cups(client: httpx.Client) -> list[CupFixture]:
    """European cup matches (openfootball/champions-league, CC0): UCL since 2011/12, UEL / UECL and qualifiers later."""
    cache = CACHE_DIR / "openfootball_cups"
    cache.mkdir(parents=True, exist_ok=True)
    out: list[CupFixture] = []
    for y in range(CUP_FIRST_SEASON, FD_LAST_SEASON + 1):
        for code, comp in OPENFOOTBALL_CUP_FILES.items():
            path = cache / f"{y}-{(y + 1) % 100:02d}-{code}.txt"
            miss = path.with_suffix(".missing")
            if not path.exists() and not miss.exists():
                resp = client.get(openfootball_cup_url(y, code))
                if resp.status_code != 200:
                    miss.write_text(str(resp.status_code), encoding="utf-8")
                    continue
                path.write_bytes(resp.content)
            if path.exists():
                out.extend(parse_openfootball_cup_txt(path.read_text(encoding="utf-8", errors="replace"), comp, y))
    return out


def eb_prior_minutes(totals: np.ndarray, minutes: np.ndarray, sum_sq: float) -> float | None:
    """Empirical-Bayes prior weight (in minutes) for per-minute xG-type rates: between-player variance by the method
    of moments, with compound-Poisson sampling noise (variance per minute = sum of squared shot xG / minutes).
    None = no detectable between-player spread (every player gets the position mean)."""
    m_tot = float(minutes.sum())
    if m_tot <= 0 or len(minutes) < 2:
        return None
    mu = float(totals.sum()) / m_tot
    s2 = sum_sq / m_tot
    rates = totals / minutes
    tau2 = (float(np.sum(minutes * (rates - mu) ** 2)) - len(minutes) * s2) / m_tot
    return round(s2 / tau2, 1) if tau2 > 0 else None


def eb_shrunk_per90(total: float, minutes: float, base_per90: float, prior_minutes: float | None) -> float:
    if prior_minutes is None:
        return base_per90
    return (total + prior_minutes * base_per90 / 90.0) / (minutes + prior_minutes) * 90.0


def eb_beta_prior_strength(successes: np.ndarray, trials: np.ndarray) -> float | None:
    """Beta-binomial prior strength (pseudo-trials) by the method of moments; None = no detectable spread."""
    n_tot = float(trials.sum())
    if n_tot <= 0 or len(trials) < 2:
        return None
    p = float(successes.sum()) / n_tot
    tau2 = (float(np.sum(trials * (successes / trials - p) ** 2)) - len(trials) * p * (1.0 - p)) / n_tot
    return round(p * (1.0 - p) / tau2 - 1.0, 2) if tau2 > 0 and p * (1.0 - p) / tau2 > 1.0 else None


def eb_shrunk_rate(successes: float, trials: float, base: float, strength: float | None) -> float:
    if strength is None:
        return base
    return (successes + strength * base) / (trials + strength)


# StatsBomb shot outcomes that reached the goal frame (goal or keeper save)
SHOT_ON_TARGET_OUTCOMES = frozenset({"Goal", "Saved", "Saved to Post"})


def extract_compact_match(client: httpx.Client, meta: dict[str, Any]) -> dict[str, Any]:
    """Download/read events JSON for one match, extract compact telemetry, and immediately free raw events."""
    mid = int(meta["match_id"])
    cid = int(meta["_comp_id"])
    sid = int(meta["_season_id"])
    split = str(meta["_split"])
    h_team = meta["home_team"]["home_team_name"]
    a_team = meta["away_team"]["away_team_name"]

    evs = read_cached_json(client, f"events/{mid}.json")
    total_evs = len(evs)

    shot_rows: list[tuple[list[float], int]] = []
    shots_without_location = 0  # left out of `shot_rows` (none in the corpus; the EDA report counts them)
    pen_attempts = 0
    pen_goals = 0
    # regulation-time [xG, shots on target, other shots] per team (fits the shot-count xG proxy)
    team_shot_tally: dict[str, list[float]] = {h_team: [0.0, 0.0, 0.0], a_team: [0.0, 0.0, 0.0]}
    shootout_kicks: list[tuple[str, str]] = []  # (team, outcome) in kick order
    band_goals = np.zeros(6, dtype=np.float64)
    bins_5m = np.zeros(18, dtype=np.float64)
    stop_1h_goals = 0.0
    stop_2h_goals = 0.0
    reg_total_goals = 0
    et_total_goals = 0
    has_et = False
    g_h_90 = 0
    g_a_90 = 0

    cur_form = {h_team: "balanced", a_team: "balanced"}
    last_form_min = 0.0
    # (team, posture) -> [minutes, xG for, xG against]; strength-adjusted later against each team's pre-match prior
    form_team: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])

    # Fatigue telemetry (outfield players, regulation time): pressing actions & exposure by
    # (elapsed-match 5' bin, minutes-on-pitch 5' bin)
    track_fatigue = split == "train_full"
    fat_count = np.zeros((FAT_BINS, FAT_BINS), dtype=np.float64)
    fat_expo = np.zeros((FAT_BINS, FAT_BINS), dtype=np.float64)
    fat_on: dict[str, float] = {}  # player -> elapsed minute he came on
    fat_spells: dict[str, list[tuple[float, float]]] = defaultdict(list)  # player -> closed (on, off) spells
    fat_presses: list[tuple[str, float]] = []  # (player, elapsed minute)
    fat_gk: set[str] = set()
    p1_len = 45.0

    # Regulation-time goals and red cards (team, minute) for the red-card effect fit; the in-play checkpoints read the
    # match timeline, built by the same parser as the app's replays from regulation time only: on the 90-minute clock,
    # as the app has it until extra time starts (with extra time the parser would fold second-half stoppage into 90')
    goal_evs: list[tuple[float, str]] = []
    red_evs: list[tuple[float, str]] = []
    timeline = parse_statsbomb_events(
        [e for e in evs if int(e.get("period", 1)) in (1, 2)], h_team, a_team, f"sb-{mid}"
    ).timeline()

    # Player per-90 collection (flagship bundles and national-team / UCL matches)
    flagship_player_deltas: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "mins": 0.0, "xg": 0.0, "xa": 0.0, "xg2": 0.0, "xa2": 0.0,
            "def_actions": 0, "pen_att": 0, "pen_scored": 0, "pos": "MF",
        }
    )
    collect_players = mid in FLAGSHIP_IDS or cid in (43, 55, 16)
    pass_by_id: dict[str, str] = {}
    on_pitch_start: dict[str, float] = {}
    max_p1_min = 45.0
    max_reg_min = 90.0

    if collect_players:
        for e in evs:
            if e["type"]["name"] == "Pass" and "player" in e:
                pass_by_id[e["id"]] = e["player"]["name"]

    for e in evs:
        period = int(e.get("period", 1))
        if period == 5:
            if e["type"]["name"] == "Shot":
                shootout_kicks.append((e.get("team", {}).get("name", ""), e["shot"]["outcome"]["name"]))
            if collect_players and e["type"]["name"] == "Shot" and "player" in e:
                pn = e["player"]["name"]
                flagship_player_deltas[pn]["pen_att"] += 1
                if e["shot"]["outcome"]["name"] == "Goal":
                    flagship_player_deltas[pn]["pen_scored"] += 1
            continue

        if period in (3, 4):
            has_et = True
        raw_t = float(e.get("minute", 0)) + float(e.get("second", 0)) / 60.0
        t_m_90 = 45.0 if (period == 1 and raw_t > 45.0) else raw_t
        if period == 1:
            max_p1_min = max(max_p1_min, raw_t)
            p1_len = max(p1_len, raw_t)
        # continuous elapsed playing time (first-half stoppage does not overlap the second half)
        elapsed = raw_t if period == 1 else raw_t + (p1_len - 45.0)
        if track_fatigue and period <= 2 and "player" in e:
            pn_f = e["player"]["name"]
            if e["type"]["name"] == "Pressure" and pn_f not in fat_gk:
                fat_presses.append((pn_f, elapsed))
            elif e["type"]["name"] == "Substitution":
                if pn_f in fat_on:
                    fat_spells[pn_f].append((fat_on.pop(pn_f), elapsed))
                rep = (e.get("substitution") or {}).get("replacement", {}).get("name")
                if rep:
                    fat_on[rep] = elapsed
            elif e["type"]["name"] in ("Foul Committed", "Bad Behaviour"):
                card_f = ((e.get("foul_committed") or {}).get("card") or (e.get("bad_behaviour") or {}).get("card") or {}).get("name", "")
                if ("Red" in card_f or "Second Yellow" in card_f) and pn_f in fat_on:
                    fat_spells[pn_f].append((fat_on.pop(pn_f), elapsed))
        elif period == 2:
            max_reg_min = max(max_reg_min, raw_t)

        etype = e["type"]["name"]
        tname = e.get("team", {}).get("name", "")
        if etype == "Starting XI":
            form = e.get("tactics", {}).get("formation")
            if tname in cur_form:
                cur_form[tname] = classify_formation_posture(form)
            if track_fatigue:
                for pl in e.get("tactics", {}).get("lineup", []):
                    if "Goalkeeper" in pl.get("position", {}).get("name", ""):
                        fat_gk.add(pl["player"]["name"])
                    else:
                        fat_on[pl["player"]["name"]] = 0.0
            if collect_players:
                for pl in e.get("tactics", {}).get("lineup", []):
                    pn = pl["player"]["name"]
                    flagship_player_deltas[pn]["pos"] = normalize_pos(pl.get("position", {}).get("name", ""))
                    on_pitch_start[pn] = 0.0
        elif etype == "Tactical Shift" and period <= 2:
            dt = max(0.0, min(90.0, raw_t) - last_form_min)
            if dt > 0:
                form_team[(h_team, cur_form[h_team])][0] += dt
                form_team[(a_team, cur_form[a_team])][0] += dt
                last_form_min = min(90.0, raw_t)
            form = e.get("tactics", {}).get("formation")
            if tname in cur_form:
                cur_form[tname] = classify_formation_posture(form)
        elif collect_players and etype == "Substitution" and "player" in e:
            p_out = e["player"]["name"]
            p_in = e.get("substitution", {}).get("replacement", {}).get("name")
            if p_out in on_pitch_start:
                flagship_player_deltas[p_out]["mins"] += max(1.0, raw_t - on_pitch_start.pop(p_out))
            if p_in:
                on_pitch_start[p_in] = raw_t
        elif collect_players and etype in ("Interception", "Block", "Clearance", "Ball Recovery") and "player" in e:
            flagship_player_deltas[e["player"]["name"]]["def_actions"] += 1
        elif collect_players and etype == "Duel" and "player" in e:
            if "Tackle" in e.get("duel", {}).get("type", {}).get("name", ""):
                flagship_player_deltas[e["player"]["name"]]["def_actions"] += 1

        if period <= 2 and etype in ("Foul Committed", "Bad Behaviour"):
            card = (
                e.get("foul_committed", {}).get("card") or e.get("bad_behaviour", {}).get("card") or {}
            ).get("name", "")
            if "Red" in card or "Second Yellow" in card:
                red_evs.append((t_m_90, tname))

        if etype == "Own Goal Against" and period <= 2:
            scorer = a_team if tname == h_team else h_team
            if scorer == h_team:
                g_h_90 += 1
            else:
                g_a_90 += 1
            goal_evs.append((t_m_90, scorer))
            b_idx = 2 if (period == 1 and raw_t >= 45.0) else min(5, max(0, int(raw_t // 15)))
            band_goals[b_idx] += 1.0
            if period == 1 and raw_t >= 45.0:
                stop_1h_goals += 1.0
            elif period == 2 and raw_t >= 90.0:
                stop_2h_goals += 1.0
            else:
                bins_5m[min(17, max(0, int(raw_t // 5.0)))] += 1.0
            reg_total_goals += 1

        if etype == "Shot":
            sh = e["shot"]
            stype = sh.get("type", {}).get("name", "Open Play")
            outcome = sh["outcome"]["name"]
            is_goal = 1 if outcome == "Goal" else 0
            sb_xg = float(sh["statsbomb_xg"])
            loc = e.get("location")  # every corpus shot has one (plan 07, item 12); one without is left out below

            if collect_players:
                pname = e.get("player", {}).get("name", "")
                if pname:
                    flagship_player_deltas[pname]["xg"] += sb_xg
                    flagship_player_deltas[pname]["xg2"] += sb_xg * sb_xg
                kp_id = sh.get("key_pass_id")
                if kp_id and kp_id in pass_by_id:
                    flagship_player_deltas[pass_by_id[kp_id]]["xa"] += sb_xg
                    flagship_player_deltas[pass_by_id[kp_id]]["xa2"] += sb_xg * sb_xg

            if period <= 2 and tname in team_shot_tally:
                tally = team_shot_tally[tname]
                tally[0] += sb_xg
                tally[1 if outcome in SHOT_ON_TARGET_OUTCOMES else 2] += 1.0
            if period <= 2:
                opp = a_team if tname == h_team else h_team
                if tname in cur_form and opp in cur_form:
                    form_team[(tname, cur_form[tname])][1] += sb_xg
                    form_team[(opp, cur_form[opp])][2] += sb_xg

            if is_goal:
                if period <= 2:
                    if tname == h_team:
                        g_h_90 += 1
                    else:
                        g_a_90 += 1
                    goal_evs.append((t_m_90, tname))
                    b_idx = 2 if (period == 1 and raw_t >= 45.0) else min(5, max(0, int(raw_t // 15)))
                    band_goals[b_idx] += 1.0
                    if period == 1 and raw_t >= 45.0:
                        stop_1h_goals += 1.0
                    elif period == 2 and raw_t >= 90.0:
                        stop_2h_goals += 1.0
                    else:
                        bins_5m[min(17, max(0, int(raw_t // 5.0)))] += 1.0
                    reg_total_goals += 1
                elif period in (3, 4):
                    et_total_goals += 1

            if stype == "Penalty":
                pen_attempts += 1
                pen_goals += is_goal
                if collect_players and e.get("player", {}).get("name"):
                    pn = e["player"]["name"]
                    flagship_player_deltas[pn]["pen_att"] += 1
                    flagship_player_deltas[pn]["pen_scored"] += is_goal
            elif not loc:
                shots_without_location += 1
            else:
                dist_m, angle_rad = shot_geometry_from_sb(loc)
                bpart = sh.get("body_part", {}).get("name", "Right Foot")
                is_header = 1.0 if "Head" in bpart else 0.0
                is_sp = 1.0 if stype != "Open Play" else 0.0
                u_press = 1.0 if e.get("under_pressure") else 0.0
                shot_rows.append(([1.0, dist_m, angle_rad, dist_m * angle_rad, is_header, is_sp, u_press], is_goal))

    rem_dt = max(0.0, 90.0 - last_form_min)
    form_team[(h_team, cur_form[h_team])][0] += rem_dt
    form_team[(a_team, cur_form[a_team])][0] += rem_dt

    if track_fatigue and not has_et:
        end_el = max_reg_min + (p1_len - 45.0)
        for pn_f, on_t in fat_on.items():
            fat_spells[pn_f].append((on_t, end_el))
        for spells in fat_spells.values():
            for on_t, off_t in spells:
                m = math.floor(on_t)
                while m < off_t:
                    seg = min(m + 1.0, off_t) - max(float(m), on_t)
                    if seg > 0:
                        fat_expo[min(FAT_BINS - 1, int(m // 5)), min(FAT_BINS - 1, int(max(0.0, m - on_t) // 5))] += seg
                    m += 1
        # each pressing action is attributed to the pressing player's spell that contains it
        for pn_f, t_el in fat_presses:
            spell = next(((a, b) for a, b in fat_spells.get(pn_f, []) if a <= t_el <= b), None)
            if spell is None:
                continue
            fat_count[min(FAT_BINS - 1, int(t_el // 5)), min(FAT_BINS - 1, int(max(0.0, t_el - spell[0]) // 5))] += 1.0

    if collect_players:
        end_match_min = 120.0 if has_et else max_reg_min
        for pn, st_min in on_pitch_start.items():
            flagship_player_deltas[pn]["mins"] += max(1.0, end_match_min - st_min)

    return {
        "mid": mid,
        "cid": cid,
        "sid": sid,
        "split": split,
        "h_team": h_team,
        "a_team": a_team,
        "total_events": total_evs,
        "shot_rows": shot_rows,
        "team_shot_tally": [tuple(v) for v in team_shot_tally.values()],
        "shootout_kicks": shootout_kicks,
        "pen_attempts": pen_attempts,
        "shots_without_location": shots_without_location,
        "pen_goals": pen_goals,
        "band_goals": band_goals,
        "bins_5m": bins_5m,
        "stop_1h_goals": stop_1h_goals,
        "stop_2h_goals": stop_2h_goals,
        "p1_extra": max(0.0, max_p1_min - 45.0),
        "p2_extra": max(0.0, max_reg_min - 90.0),
        "reg_total_goals": reg_total_goals,
        "et_total_goals": et_total_goals,
        "has_et": has_et,
        "form_team": {k: list(v) for k, v in form_team.items()},
        "fat_count": fat_count,
        "fat_expo": fat_expo,
        "player_deltas": dict(flagship_player_deltas),
        "snapshot": {
            "mid": mid,
            "cid": cid,
            "sid": sid,
            "split": split,
            "match_date": str(meta.get("match_date") or ""),
            "h_team": h_team,
            "a_team": a_team,
            "ft_h": g_h_90,
            "ft_a": g_a_90,
            "goals": goal_evs,
            "reds": red_evs,
            "timeline": timeline,
            "p2_extra": max(0.0, max_reg_min - 90.0),
        },
    }


def clustered_logloss_diff(
    match_ids: Sequence[Any],
    y_true: Sequence[int],
    probs_model: np.ndarray,
    probs_baseline: np.ndarray,
) -> dict[str, float | int]:
    """
    Paired Log-Loss difference with match-level Cluster-Robust Standard Error (SE).

    Eliminates pseudo-replication across correlated in-play minute checkpoints within
    the same match by averaging log-loss deltas per match ID before computing SE.
    Positive `diff` and `n_sd > 2.0` indicate statistically significant improvement.
    """
    n_rows = len(y_true)
    if n_rows == 0:
        return {
            "n_rows": 0,
            "n_matches": 0,
            "ll_model": 0.0,
            "ll_baseline": 0.0,
            "diff": 0.0,
            "se_cluster": 0.0,
            "n_sd": 0.0,
        }
    yi = np.asarray(y_true, dtype=np.int64)
    idx = np.arange(n_rows)
    pm = np.clip(np.asarray(probs_model, dtype=np.float64)[idx, yi], 1e-12, 1.0)
    pb = np.clip(np.asarray(probs_baseline, dtype=np.float64)[idx, yi], 1e-12, 1.0)
    ll_m = -np.log(pm)
    ll_b = -np.log(pb)
    point_diff = ll_b - ll_m  # positive => probs_model beats probs_baseline

    grouped: dict[Any, list[float]] = {}
    for mid, d_val in zip(match_ids, point_diff, strict=True):
        grouped.setdefault(mid, []).append(float(d_val))

    cluster_means = np.array([float(np.mean(vs)) for vs in grouped.values()], dtype=np.float64)
    n_clusters = len(cluster_means)
    mean_diff = float(np.mean(cluster_means))
    se_cluster = (
        float(np.std(cluster_means, ddof=1) / math.sqrt(n_clusters))
        if n_clusters > 1
        else 0.0
    )
    n_sd = (mean_diff / se_cluster) if se_cluster > 1e-12 else 0.0
    return {
        "n_rows": n_rows,
        "n_matches": n_clusters,
        "ll_model": round(float(np.mean(ll_m)), 5),
        "ll_baseline": round(float(np.mean(ll_b)), 5),
        "diff": round(mean_diff, 5),
        "se_cluster": round(se_cluster, 5),
        "n_sd": round(n_sd, 3),
    }


def snapshot_prior(
    sn: dict[str, Any],
    *,
    intl_index: InternationalRatingsIndex,
    sb_club_priors: dict[str, list[float]],
    season_snaps: Sequence[dict[str, Any]],
    fb_cfg: SeasonFallbackConfig,
) -> tuple[tuple[float, float], str]:
    """(pre-match prior, its source) of a StatsBomb match snapshot, leak-free for every match: national-team or club
    Elo x GLM ratings built from results dated before kickoff; otherwise the in-competition walk-forward fallback
    over `season_snaps` (the snapshots of its competition-season; earlier dates only). Shared with
    `holdout_report.py`."""
    pr: tuple[float, float] | None = None
    src = "season_fallback"
    if sn["cid"] in NATIONAL_TEAM_CIDS and sn.get("match_date"):
        cutoff, host = intl_index.fixture_context(sn["h_team"], sn["a_team"], sn["match_date"])
        pr = intl_index.predict_lambdas(
            sn["h_team"], sn["a_team"], cutoff, host=None if host == "unknown" else host, major=True
        )
        src = "intl_elo_glm"
    elif str(int(sn["mid"])) in sb_club_priors:
        lam = sb_club_priors[str(int(sn["mid"]))]
        pr, src = (float(lam[0]), float(lam[1])), "club_elo_glm"
    if pr is None:
        src = "season_fallback"
        hist = [
            (date.fromisoformat(o["match_date"][:10]), o["h_team"], o["a_team"], o["ft_h"], o["ft_a"])
            for o in season_snaps
            if o.get("match_date")
        ]
        pr = season_walkforward_lambdas(hist, sn["h_team"], sn["a_team"], sn["match_date"][:10], fb_cfg)
    return pr, src


def checkpoint_row(timeline: MatchTimeline, minute: float) -> dict[str, Any]:
    """The in-play model's inputs at `minute`, exactly as the app computes them: the state and live statistics from
    the match timeline, made into evidence by the served `live_evidence` (no live update until a shot is recorded)."""
    st = timeline.state_at(minute)
    stats = timeline.live_stats_at(minute)
    ev = live_evidence(stats)
    return {
        "minute": float(minute),
        "gh": st.home_goals,
        "ga": st.away_goals,
        "rh": st.home_reds,
        "ra": st.away_reds,
        "live": ev is not None,
        "h_xg": ev.xg_home if ev is not None else 0.0,
        "a_xg": ev.xg_away if ev is not None else 0.0,
        "poss_h": float(stats.home_possession),
        "mom_d": momentum_diffs(stats),
    }


# Shot xG logistic: features [1, distance, angle, distance x angle, header, set piece, under pressure]; its L2 strength
# (on every weight but the intercept) is chosen from this grid by 5-fold cross-validation grouped by match
XG_L2_GRID: tuple[float, ...] = (0.0, 0.2, 1.0, 3.0, 10.0, 30.0, 100.0)
XG_START = np.array([-1.5, -0.14, 1.1, 0.15, -1.1, 0.3, -0.3])


def fit_xg_logistic(x: np.ndarray, y: np.ndarray, l2: float) -> np.ndarray:
    """Maximum-likelihood logistic weights with an L2 penalty `l2` / 2 * |w[1:]|^2."""

    def nll(w: np.ndarray) -> float:
        z = np.clip(x @ w, -25.0, 25.0)
        p = 1.0 / (1.0 + np.exp(-z))
        ll = y * np.log(p + 1e-12) + (1.0 - y) * np.log(1.0 - p + 1e-12)
        return -float(np.sum(ll)) + 0.5 * l2 * float(np.sum(w[1:] ** 2))

    return np.asarray(minimize(nll, XG_START, method="BFGS").x)


def xg_shot_log_loss(w: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Per-shot log-loss of the logistic weights `w`."""
    p = 1.0 / (1.0 + np.exp(-np.clip(x @ w, -25.0, 25.0)))
    return -(y * np.log(p + 1e-12) + (1.0 - y) * np.log(1.0 - p + 1e-12))


def choose_xg_l2(
    x: np.ndarray, y: np.ndarray, groups: np.ndarray, grid: Sequence[float] = XG_L2_GRID, folds: int = 5
) -> tuple[float, dict[str, float]]:
    """The L2 strength with the lowest out-of-fold log-loss per shot (5 folds grouped by match; the smaller strength
    on a tie), and that log-loss for every strength of `grid`."""
    ids = np.unique(groups)
    fold_of = dict(zip(ids.tolist(), (np.arange(len(ids)) % folds).tolist(), strict=True))
    fold = np.array([fold_of[g] for g in groups.tolist()])
    oof = {float(l2): np.zeros(len(y)) for l2 in grid}
    for f in range(folds):
        tr, ev = fold != f, fold == f
        for l2 in grid:
            oof[float(l2)][ev] = xg_shot_log_loss(fit_xg_logistic(x[tr], y[tr], l2), x[ev], y[ev])
    table = {f"{l2:g}": round(float(v.mean()), 6) for l2, v in oof.items()}
    best = min(oof, key=lambda l2: (round(float(oof[l2].mean()), 6), l2))
    return best, table


def ensure_espn_fit_months() -> None:
    """The ESPN scoreboards of season 2024/25 of every followed competition, downloaded if missing: the fit stops
    rather than run on part of them."""
    fetched = espn_scoreboards.ensure_cached(espn_scoreboards.STOPPAGE_FIT_MONTHS)
    missing = [
        f"{c.slug}/{ym}"
        for c in ESPN_SYNC_COMPETITIONS
        for ym in espn_scoreboards.STOPPAGE_FIT_MONTHS
        if not (espn_scoreboards.CACHE / c.slug / f"{ym}.json").exists()
    ]
    if missing:
        raise SystemExit(f"ESPN scoreboards missing ({dict(fetched)}): {missing[:5]} ...; rerun when ESPN answers")


def goal_timing_summary(
    bins_5m: np.ndarray, stop_1h_goals: float, stop_2h_goals: float, mean_stoppage_2h: float
) -> dict[str, Any]:
    """The goal-timing curve of `inplay_model.remaining_share` from goal counts: the 18 regular-time 5-minute shares
    (first-half stoppage folded into 40'-45', so regular time sums to 1), the second-half stoppage weight per minute
    (stoppage goals per regular-time goal, per minute of stoppage played) with its Poisson standard error from the
    stoppage goal count, and the 15-minute and stoppage shares shown in the app."""
    with_1h = np.asarray(bins_5m, dtype=np.float64).copy()
    with_1h[8] += stop_1h_goals
    reg_tot = max(1.0, float(with_1h.sum()))
    shares = [round(float(x), 5) for x in with_1h / reg_tot]
    weight = (stop_2h_goals / reg_tot) / max(1.0, mean_stoppage_2h)
    return {
        "shares_5m": shares,
        "shares_15m": [round(sum(shares[i * 3 : (i + 1) * 3]), 5) for i in range(6)],
        "stop_1h_share": round(stop_1h_goals / max(1.0, reg_tot + stop_2h_goals), 4),
        "stop_2h_share": round(stop_2h_goals / max(1.0, reg_tot + stop_2h_goals), 4),
        "weight_per_min": round(weight, 5),
        "weight_se": round(weight / math.sqrt(max(1.0, stop_2h_goals)), 5),
        "n_goals": int(reg_tot + stop_2h_goals),
    }


def served_stoppage_weight(training: dict[str, Any], recent: dict[str, Any]) -> float:
    """The second-half stoppage weight the app serves: the recent matches' only when it differs from the training
    matches' by more than 2 standard errors of the difference, otherwise the training value the in-play settings were
    fitted with. Plan 07, item 12: 2024/25 gives 0.0131 against 0.0137, within noise; serving it anyway made the feed
    replay's win/draw/loss worse from 80'."""
    diff = recent["weight_per_min"] - training["weight_per_min"]
    se = math.hypot(recent["weight_se"], training["weight_se"])
    return float(recent["weight_per_min"] if abs(diff) > 2.0 * se else training["weight_per_min"])


# ----------------------------------------------------------------------------------------------- the in-play fit

# Training checkpoints of the in-play fit, and the second-half stoppage checkpoints 90' + k, each only for the matches
# still being played then (plan 07, item 3: the late minutes are where the game state matters most)
INPLAY_CHECKPOINTS: tuple[float, ...] = (0, 15, 30, 45, 60, 75, 80, 85, 88)
INPLAY_STOPPAGE_PLAYED: tuple[int, ...] = (1, 2, 3, 4, 5)
INPLAY_FOLDS = 5
LATE_GOAL_CHECKPOINTS: tuple[float, ...] = (60, 75, 85)
_ROW_CHUNK = 20_000


def clustered_mean(values: np.ndarray, keys: np.ndarray) -> tuple[float, float]:
    """Mean of `values` and its standard error clustered by `keys` (CR1: G / (G - 1) on the cluster sums)."""
    n = len(values)
    mean = float(np.mean(values))
    sums: dict[Any, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for v, k in zip(values, keys, strict=True):
        sums[k][0] += float(v)
        sums[k][1] += 1.0
    g = len(sums)
    if g < 2:
        return mean, float("nan")
    resid = np.array([s - mean * c for s, c in sums.values()])
    return mean, float(math.sqrt(g / (g - 1) * float(np.sum(resid**2))) / n)


class InplayFixed(NamedTuple):
    """What the in-play fit holds fixed: the pieces fitted before it, and the second-half stoppage of the training
    matches' era (mean, remaining table), what was known in them at each minute (`match_timeline.expected_stoppage`)."""

    rho: float
    beta_self: float
    beta_opp: float
    shares_5m: tuple[float, ...]
    stoppage_2h_weight_per_min: float
    era: tuple[float, StoppageRemaining]

    def params(
        self, x: np.ndarray, mom_scales: tuple[float, ...], temps: tuple[float, float, float] = (1.0, 1.0, 1.0)
    ) -> inplay_model.InPlayParams:
        """The in-play model with x = [6 game-state effects, kappa, 5 momentum weights, possession coef] (temperatures
        1 = no scaling)."""
        return inplay_model.InPlayParams(
            rho=self.rho,
            kappa=float(x[6]),
            possession_coef=float(x[12]),
            momentum_weights=tuple(float(v) for v in x[7:12]),
            momentum_scales=mom_scales,
            game_state=tuple(float(v) for v in x[:6]),
            beta_self=self.beta_self,
            beta_opp=self.beta_opp,
            shares_5m=self.shares_5m,
            stoppage_2h_weight_per_min=self.stoppage_2h_weight_per_min,
            temperatures=temps,
        )


def inplay_rows(
    snaps: Sequence[dict[str, Any]],
    prior_of: Any,
    era: tuple[float, StoppageRemaining] | None,
    checkpoints: Sequence[float] = INPLAY_CHECKPOINTS,
    stoppage_played: Sequence[int] = INPLAY_STOPPAGE_PLAYED,
) -> dict[str, np.ndarray]:
    """One row per (match, checkpoint): the state and live evidence (`checkpoint_row`), the pre-match prior, the 90'
    score (stoppage included), and the stoppage known at that minute: `expected_stoppage` with `era` (None: the
    served one), never the stoppage played. 90' + k only for the matches still being played then."""
    recs: list[dict[str, Any]] = []
    for sn in snaps:
        lh0, la0 = prior_of(sn)
        fh, fa = int(sn["ft_h"]), int(sn["ft_a"])
        minutes = [*checkpoints, *(90.0 + k for k in stoppage_played if float(sn["p2_extra"]) > k)]
        for c in minutes:
            recs.append(
                {
                    "mid": int(sn["mid"]),
                    "lh0": float(lh0),
                    "la0": float(la0),
                    "fh": fh,
                    "fa": fa,
                    "tc": 0 if fh > fa else (1 if fh == fa else 2),
                    "added": float(expected_stoppage(float(c), 90, era=era)),
                    **checkpoint_row(sn["timeline"], float(c)),
                }
            )
    if not recs:
        return {}
    ints = {"mid", "fh", "fa", "tc", "gh", "ga", "rh", "ra"}
    out: dict[str, np.ndarray] = {}
    for k in recs[0]:
        dt: Any = np.int64 if k in ints else (bool if k == "live" else np.float64)
        out[k] = np.array([r[k] for r in recs], dtype=dt)
    return out


def inplay_rates(p: inplay_model.InPlayParams, rows: dict[str, np.ndarray], idx: np.ndarray) -> inplay_model.Rates:
    """The served remaining-goal rates of the rows `idx`."""
    return inplay_model.rates(
        p, rows["lh0"][idx], rows["la0"][idx], rows["minute"][idx], rows["gh"][idx], rows["ga"][idx],
        rows["rh"][idx], rows["ra"][idx], added_time=rows["added"][idx],
        live=inplay_model.LiveEvidence(
            rows["h_xg"][idx], rows["a_xg"][idx], rows["poss_h"][idx], rows["mom_d"][idx], rows["live"][idx]
        ),
    )


def final_score_log_lik(
    p: inplay_model.InPlayParams,
    lam_h: np.ndarray,
    lam_a: np.ndarray,
    phi: np.ndarray,
    gh: np.ndarray,
    ga: np.ndarray,
    fh: np.ndarray,
    fa: np.ndarray,
) -> np.ndarray:
    """log P(the final score) under the served score matrix at temperature 1 (`inplay_model.score_matrices`), in
    closed form: the Dixon-Coles probability of the goals still to come, (fh - gh, fa - ga), over the grid's total
    (a test checks it against the matrix). Folded final scores (10+ goals by one side) do not occur in the data and
    are not handled."""
    k = np.asarray(fh) - np.asarray(gh)
    m = np.asarray(fa) - np.asarray(ga)
    lh = np.maximum(0.0, np.asarray(lam_h, dtype=np.float64))
    la = np.maximum(0.0, np.asarray(lam_a, dtype=np.float64))
    rho = p.rho * np.asarray(phi, dtype=np.float64)
    ph, pa = inplay_model._poisson_pmf(lh), inplay_model._poisson_pmf(la)
    rows = np.arange(len(lh))
    total = ph.sum(axis=1) * pa.sum(axis=1)
    factor = np.ones_like(lh)
    for (i, j), tau in (
        ((0, 0), 1.0 - lh * la * rho),
        ((0, 1), 1.0 + lh * rho),
        ((1, 0), 1.0 + la * rho),
        ((1, 1), 1.0 - rho),
    ):
        tau = np.maximum(0.0, tau)
        total = total + (tau - 1.0) * ph[:, i] * pa[:, j]
        factor = np.where((k == i) & (m == j), tau, factor)
    cell = ph[rows, np.clip(k, 0, inplay_model.MAX_REMAINING_GOALS)] * pa[rows, np.clip(m, 0, inplay_model.MAX_REMAINING_GOALS)]
    return np.log(np.maximum(1e-300, cell * factor)) - np.log(total)


def log_scaled(log_mats: np.ndarray, temps: np.ndarray) -> np.ndarray:
    """log P' of the served temperature scaling P' ~ P^(1/T) (`inplay_model._scaled`), from the log matrices flattened
    to (rows, cells): equal to it except within 1e-4 of T = 1, where `_scaled` leaves the matrix as it is."""
    scaled = log_mats / np.asarray(temps, dtype=np.float64)[:, None]
    return scaled - logsumexp(scaled, axis=1)[:, None]


def _fit_temperatures(
    p: inplay_model.InPlayParams, rows: dict[str, np.ndarray], idx: np.ndarray
) -> tuple[float, float, float]:
    """The three temperatures by maximum likelihood of the final score on the rows `idx`, the rest of `p` fixed: the
    served matrices at temperature 1, scaled as served (P' ~ P^(1/T), `inplay_model._scaled`). Computed in log space
    here: `_scaled` leaves a matrix as it is within 1e-4 of T = 1, a flat spot where the optimiser, which starts at
    1, would never move."""
    r = inplay_rates(p, rows, idx)
    raw = inplay_model.score_matrices(p, r.home, r.away, rows["gh"][idx], rows["ga"][idx], r.phi, rows["minute"][idx])
    log_raw = np.where(raw > 0.0, np.log(np.where(raw > 0.0, raw, 1.0)), -np.inf).reshape(len(idx), -1)
    cell = np.minimum(10, rows["fh"][idx]) * 11 + np.minimum(10, rows["fa"][idx])
    minutes = rows["minute"][idx]

    def _nll(t: np.ndarray) -> float:
        temps = np.asarray(inplay_model.temperature_at(minutes, 90, replace(p, temperatures=(t[0], t[1], t[2]))))
        return -float(np.mean(log_scaled(log_raw, temps)[np.arange(len(idx)), cell]))

    res = minimize(_nll, np.ones(3), method="L-BFGS-B", bounds=[(0.25, 4.0)] * 3)
    return float(res.x[0]), float(res.x[1]), float(res.x[2])


class InplayFit(NamedTuple):
    x: np.ndarray  # [6 game-state effects, kappa, 5 momentum weights, possession coef]: the mean of the fold fits
    temps: tuple[float, float, float]
    mom_scales: tuple[float, ...]
    at_bound: list[int]  # indexes of x on an optimiser bound
    fold_of_mid: dict[int, int]
    fold_x: list[np.ndarray]
    fold_temps: list[tuple[float, float, float]]


def momentum_scales_of(rows: dict[str, np.ndarray]) -> tuple[float, ...]:
    """Spread of each momentum difference on the training minutes that carry live evidence (standardisation, not a
    choice); 1 for an input that never varies (always 0 in a feed without it: its weight then has no effect)."""
    in_play = (rows["minute"] > 0) & rows["live"]
    sds = [float(np.std(rows["mom_d"][in_play, j])) if in_play.any() else 0.0 for j in range(rows["mom_d"].shape[1])]
    return tuple(round(sd, 4) if round(sd, 4) > 0.0 else 1.0 for sd in sds)


def fold_of_rows(rows: dict[str, np.ndarray], folds: int = INPLAY_FOLDS) -> tuple[dict[int, int], np.ndarray]:
    """Deterministic GroupKFold by match: the i-th match id (sorted) goes to fold i % folds."""
    fold_of_mid = {m: i % folds for i, m in enumerate(sorted(set(rows["mid"].tolist())))}
    return fold_of_mid, np.array([fold_of_mid[int(m)] for m in rows["mid"]], dtype=np.int64)


def fit_inplay(rows: dict[str, np.ndarray], fixed: InplayFixed) -> InplayFit:
    """The in-play settings by 5-fold GroupKFold(match): in each fold, (1) the 13 settings by maximum likelihood of the
    final score on the fold's training rows after kick-off, temperatures 1, from the neutral point (no effect, data
    weight 1); (2) the three temperatures by the same likelihood on all the fold's training rows. The served values
    are the means over the folds. The final score carries both the 1X2 outcome and the goal counts (plan 07, item 3:
    a leader's extra goal rarely changes the outcome, so the outcome alone barely constrains its scoring rate)."""
    mom_scales = momentum_scales_of(rows)
    fold_of_mid, folds = fold_of_rows(rows)
    neutral = np.array([0.0] * 6 + [1.0] + [0.0] * 6)
    fold_x: list[np.ndarray] = []
    fold_t: list[tuple[float, float, float]] = []
    for f in range(INPLAY_FOLDS):
        tr = np.where((folds != f) & (rows["minute"] > 0))[0]
        gh, ga, fh, fa = rows["gh"][tr], rows["ga"][tr], rows["fh"][tr], rows["fa"][tr]

        def _nll(x: np.ndarray, _tr: np.ndarray = tr, _s: tuple[np.ndarray, ...] = (gh, ga, fh, fa)) -> float:
            p = fixed.params(x, mom_scales)
            r = inplay_rates(p, rows, _tr)
            return -float(np.mean(final_score_log_lik(p, r.home, r.away, r.phi, *_s)))

        x_f = minimize(_nll, neutral, method="L-BFGS-B", bounds=INPLAY_BOUNDS).x
        fold_x.append(x_f)
        fold_t.append(_fit_temperatures(fixed.params(x_f, mom_scales), rows, np.where(folds != f)[0]))
    x = np.mean(fold_x, axis=0)
    at_bound = [i for i, (v, (lo, hi)) in enumerate(zip(x, INPLAY_BOUNDS, strict=True)) if min(v - lo, hi - v) < 1e-3]
    t = np.mean(fold_t, axis=0)
    return InplayFit(
        x=x,
        temps=(float(t[0]), float(t[1]), float(t[2])),
        mom_scales=mom_scales,
        at_bound=at_bound,
        fold_of_mid=fold_of_mid,
        fold_x=fold_x,
        fold_temps=fold_t,
    )


def inplay_scores(p: inplay_model.InPlayParams, rows: dict[str, np.ndarray], idx: np.ndarray | None = None) -> dict[str, np.ndarray]:
    """Per row of `idx` (all by default), from the served score matrix: log-loss of the 1X2 outcome, of the exact
    final score and of over / under 2.5 goals, the 1X2 probabilities, and each side's expected goals still to come."""
    idx = np.arange(len(rows["minute"])) if idx is None else idx
    n = len(idx)
    out = {k: np.empty(n) for k in ("ll_1x2", "ll_exact", "ll_ou25", "exp_h", "exp_a")}
    out["probs"] = np.empty((n, 3))
    goals = np.arange(11, dtype=np.float64)
    over = (goals[:, None] + goals[None, :]) > 2.5
    for s in range(0, n, _ROW_CHUNK):
        sel = idx[s : s + _ROW_CHUNK]
        sl = slice(s, s + len(sel))
        r = inplay_rates(p, rows, sel)
        mats = inplay_model.score_matrices(
            p, r.home, r.away, rows["gh"][sel], rows["ga"][sel], r.phi, rows["minute"][sel]
        )
        probs = inplay_model.outcome_probs(mats)
        k = np.arange(len(sel))
        fh, fa = np.minimum(10, rows["fh"][sel]), np.minimum(10, rows["fa"][sel])
        p_over = mats[:, over].sum(axis=1)
        out["probs"][sl] = probs
        out["ll_1x2"][sl] = -np.log(np.maximum(1e-12, probs[k, rows["tc"][sel]]))
        out["ll_exact"][sl] = -np.log(np.maximum(1e-12, mats[k, fh, fa]))
        out["ll_ou25"][sl] = -np.log(np.maximum(1e-12, np.where(fh + fa > 2, p_over, 1.0 - p_over)))
        out["exp_h"][sl] = mats.sum(axis=2) @ goals - rows["gh"][sel]
        out["exp_a"][sl] = mats.sum(axis=1) @ goals - rows["ga"][sel]
    return out


def _r4(x: float) -> float | None:
    return round(x, 4) if math.isfinite(x) else None


def score_summary(rows: dict[str, np.ndarray], scores: dict[str, np.ndarray], sel: np.ndarray) -> dict[str, Any]:
    """Mean log-losses (1X2, exact score, over / under 2.5) of the selected rows, standard errors clustered by
    match. `scores` rows line up with `rows`."""
    keys = rows["mid"][sel]
    out: dict[str, Any] = {"n_matches": len(set(keys.tolist())), "n_predictions": int(sel.sum())}
    for name in ("ll_1x2", "ll_exact", "ll_ou25"):
        mean, se = clustered_mean(scores[name][sel], keys)
        out[name.removeprefix("ll_")] = {"log_loss": _r4(mean), "se": _r4(se)}
    return out


def late_goal_calibration(
    rows: dict[str, np.ndarray], scores: dict[str, np.ndarray], sel: np.ndarray, checkpoints: Sequence[float] = LATE_GOAL_CHECKPOINTS
) -> list[dict[str, Any]]:
    """Goals each side scores from a checkpoint to the end (stoppage included), predicted (the served matrix's mean)
    against actual, by that side's game state, with the standard error of actual - predicted clustered by match."""
    out: list[dict[str, Any]] = []
    for c in checkpoints:
        at = np.where(sel & (rows["minute"] == c))[0]
        if not len(at):
            continue
        diff_h = rows["gh"][at] - rows["ga"][at]
        state = np.concatenate([np.sign(diff_h), -np.sign(diff_h)])
        pred = np.concatenate([scores["exp_h"][at], scores["exp_a"][at]])
        actual = np.concatenate([rows["fh"][at] - rows["gh"][at], rows["fa"][at] - rows["ga"][at]]).astype(np.float64)
        keys = np.concatenate([rows["mid"][at], rows["mid"][at]])
        for name, s in (("leading", 1), ("level", 0), ("trailing", -1)):
            m = state == s
            if not m.any():
                continue
            d_mean, d_se = clustered_mean(actual[m] - pred[m], keys[m])
            out.append(
                {
                    "minute": c,
                    "team": name,
                    "n_team_rows": int(m.sum()),
                    "predicted": _r4(float(pred[m].mean())),
                    "actual": _r4(float(actual[m].mean())),
                    "actual_minus_predicted": _r4(d_mean),
                    "se": _r4(d_se),
                }
            )
    return out


def inplay_oof_scores(rows: dict[str, np.ndarray], fixed: InplayFixed, fit: InplayFit) -> dict[str, np.ndarray]:
    """`inplay_scores` of every training row by the fold fit that did not see its match (out of fold)."""
    _, folds = fold_of_rows(rows)
    out: dict[str, np.ndarray] = {}
    for f in range(INPLAY_FOLDS):
        idx = np.where(folds == f)[0]
        sc = inplay_scores(fixed.params(fit.fold_x[f], fit.mom_scales, fit.fold_temps[f]), rows, idx)
        for k, v in sc.items():
            if k not in out:
                out[k] = np.empty((len(rows["minute"]), *v.shape[1:]))
            out[k][idx] = v
    return out


def inplay_report(rows: dict[str, np.ndarray], scores: dict[str, np.ndarray]) -> dict[str, Any]:
    """The in-play diagnostics of plan 07 item 3: log-losses at 0'-75' (the headline's checkpoints), after 75' and in
    stoppage, and the late-goal calibration by game state."""
    m = rows["minute"]
    return {
        "checkpoints_0_75": score_summary(rows, scores, m <= 75),
        "checkpoints_80_90": score_summary(rows, scores, (m > 75) & (m <= 90)),
        "stoppage_90_plus": score_summary(rows, scores, m > 90) if (m > 90).any() else None,
        "late_goals": late_goal_calibration(rows, scores, np.ones(len(m), dtype=bool)),
    }



def main() -> None:
    print("1. Fetching Hudl/StatsBomb Open Data catalogs across 16 competition-seasons...")
    limits = httpx.Limits(max_connections=24, max_keepalive_connections=16)
    all_meta: list[dict[str, Any]] = []

    with httpx.Client(timeout=25.0, limits=limits, follow_redirects=True) as client:
        # Also refresh cached global competitions.json for the web catalog
        comps_bytes = ensure_cached_bytes(client, "competitions.json")
        print(f"   Cached competitions.json ({len(json.loads(comps_bytes.decode()))} global seasons).")

        for cid, sid, label, split in CORPUS_SEASONS:
            ms = read_cached_json(client, f"matches/{cid}/{sid}.json")
            for m in ms:
                m["_comp_id"] = cid
                m["_season_id"] = sid
                m["_comp_label"] = label
                m["_split"] = split
            all_meta.extend(ms)
            print(f"   - {label} ({cid}/{sid}, {split}): {len(ms)} matches")

        print(f"   Total corpus: {len(all_meta)} real matches.")

        # Pre-cache lineups for flagship bundles (others only need events for model fitting)
        for fid in FLAGSHIP_IDS:
            read_cached_json(client, f"lineups/{fid}.json")

        intl_results = parse_international_results_csv(ensure_cached_intl_results(client))
        first_kicker = fit_first_kicker(ensure_cached_intl_shootouts(client), INTL_VALIDATION_END)
        print(
            f"   Cached {len(intl_results):,} full-international results ({intl_results[0].match_date} .. "
            f"{intl_results[-1].match_date}) @ martj42/international_results {INTL_RESULTS_SHA[:12]}."
        )
        club_results = ensure_cached_football_data(client)
        print(
            f"   Cached {len(club_results):,} club league results from football-data.co.uk "
            f"({min(r.match_date for r in club_results)} .. {max(r.match_date for r in club_results)}, "
            f"{len({r.division for r in club_results})} divisions)."
        )
        sb_club_catalog = ensure_statsbomb_club_catalog(client)
        of_fixtures = ensure_openfootball_fixtures(client)
        cup_fixtures = ensure_openfootball_cups(client)
        print(
            f"   StatsBomb men's club catalog: {len(sb_club_catalog):,} matches; openfootball alias fixtures: "
            f"{len(of_fixtures):,}; European cup matches: {len(cup_fixtures):,}."
        )

        print("2. Streaming & extracting real match telemetry (parallel HTTP/disk, low-RAM)...")
        shot_rows_train: list[tuple[list[float], int]] = []
        shot_rows_test: list[tuple[list[float], int]] = []
        shot_mid_train: list[int] = []  # the match of each training shot (cross-validation folds)
        shot_single_team_train: list[bool] = []  # from a single-team season (`train_shots`)
        shot_mid_test: list[int] = []
        pen_single_team = [0, 0]  # (attempts, goals) of the single-team seasons
        pen_attempts = 0
        pen_goals = 0
        shot_tallies_train: list[tuple[float, float, float]] = []
        shootouts_train: list[list[tuple[str, str]]] = []
        band_goals = np.zeros(6, dtype=np.float64)
        bins_5m_train = np.zeros(18, dtype=np.float64)
        stop_1h_train = 0.0
        stop_2h_train = 0.0
        p1_extras_train: list[float] = []
        p2_extras_train: list[float] = []
        reg_matches_count = 0
        et_matches_count = 0
        reg_total_goals = 0
        et_total_goals = 0
        # per (match, team, posture): minutes / xG for / xG against (training matches only)
        posture_rows: list[tuple[int, str, str, float, float, float]] = []
        fat_count_tr = np.zeros((FAT_BINS, FAT_BINS), dtype=np.float64)
        fat_expo_tr = np.zeros((FAT_BINS, FAT_BINS), dtype=np.float64)

        player_match_deltas: list[tuple[str, str, dict[str, dict[str, Any]]]] = []
        total_events_count = 0
        match_snapshots: list[dict[str, Any]] = []

        with ThreadPoolExecutor(max_workers=12) as pool:
            futs = [pool.submit(extract_compact_match, client, m) for m in all_meta]
            for idx, fut in enumerate(as_completed(futs), 1):
                res = fut.result()
                total_events_count += res["total_events"]
                split = res["split"]

                if split == "test_full":
                    shot_rows_test.extend(res["shot_rows"])
                    shot_mid_test.extend([int(res["mid"])] * len(res["shot_rows"]))
                else:
                    shot_rows_train.extend(res["shot_rows"])
                    shot_mid_train.extend([int(res["mid"])] * len(res["shot_rows"]))
                    shot_single_team_train.extend([split == "train_shots"] * len(res["shot_rows"]))
                if split == "train_shots":
                    pen_single_team[0] += res["pen_attempts"]
                    pen_single_team[1] += res["pen_goals"]

                if split == "train_full":
                    bins_5m_train += res["bins_5m"]
                    stop_1h_train += res["stop_1h_goals"]
                    stop_2h_train += res["stop_2h_goals"]
                    p1_extras_train.append(res["p1_extra"])
                    p2_extras_train.append(res["p2_extra"])

                if split != "test_full":
                    # fitted quantities never see the holdout matches
                    pen_attempts += res["pen_attempts"]
                    pen_goals += res["pen_goals"]
                    shot_tallies_train.extend(res["team_shot_tally"])
                    if res["shootout_kicks"]:
                        shootouts_train.append(res["shootout_kicks"])
                    band_goals += res["band_goals"]
                    reg_matches_count += 1
                    reg_total_goals += res["reg_total_goals"]
                    if res["has_et"]:
                        et_matches_count += 1
                        et_total_goals += res["et_total_goals"]
                if split == "train_full":
                    for (tm_name, posture), (f_min, f_xg, f_xga) in res["form_team"].items():
                        posture_rows.append((int(res["mid"]), tm_name, posture, f_min, f_xg, f_xga))
                    fat_count_tr += res["fat_count"]
                    fat_expo_tr += res["fat_expo"]

                if res["player_deltas"]:
                    # kept per match: a bundle's player profiles may only use matches played BEFORE it
                    player_match_deltas.append((str(res["snapshot"]["match_date"])[:10], split, res["player_deltas"]))

                sn = res["snapshot"]
                match_snapshots.append(sn)

                if idx % 250 == 0 or idx == len(futs):
                    print(f"   Processed {idx}/{len(futs)} matches ({total_events_count:,} events)...")
                    gc.collect()

    train_match_count = sum(1 for s in match_snapshots if s["split"] != "test_full")
    test_match_count = sum(1 for s in match_snapshots if s["split"] == "test_full")

    # 3. Shot xG logistic regression fitted on train shots, scored on the holdout
    x_tr = np.array([r[0] for r in shot_rows_train], dtype=np.float64)
    y_tr = np.array([r[1] for r in shot_rows_train], dtype=np.float64)
    x_te = np.array([r[0] for r in shot_rows_test], dtype=np.float64)
    y_te = np.array([r[1] for r in shot_rows_test], dtype=np.float64)

    g_tr = np.array(shot_mid_train, dtype=np.int64)
    xg_l2, xg_l2_cv = choose_xg_l2(x_tr, y_tr, g_tr)
    w_xg = fit_xg_logistic(x_tr, y_tr, xg_l2)
    # plan 07, item 12: the two single-team seasons (Leverkusen 2023/24, Arsenal 2003/04) feed the xG model, the
    # shot-count proxy and the penalty rate; how much they move them (report only: they stay unless beyond noise)
    single = np.array(shot_single_team_train, dtype=bool)
    w_xg_without = fit_xg_logistic(x_tr[~single], y_tr[~single], xg_l2)
    ll_with, _ = clustered_mean(xg_shot_log_loss(w_xg, x_te, y_te), np.array(shot_mid_test))
    ll_diff, ll_diff_se = clustered_mean(
        xg_shot_log_loss(w_xg_without, x_te, y_te) - xg_shot_log_loss(w_xg, x_te, y_te), np.array(shot_mid_test)
    )
    pen_without = (pen_attempts - pen_single_team[0], pen_goals - pen_single_team[1])
    single_team_report = {
        "about": "the xG model and the penalty rate refitted without the single-team seasons (train_shots); "
        "report only: they stay unless the difference is beyond noise",
        "seasons": [c[2] for c in CORPUS_SEASONS if c[3] == "train_shots"],
        "n_shots": int(single.sum()),
        "xg_holdout_log_loss": round(ll_with, 5),
        "xg_holdout_log_loss_without_minus_with": {"diff": round(ll_diff, 5), "se": round(ll_diff_se, 5)},
        "penalty_conversion_without": round(pen_without[1] / max(1, pen_without[0]), 4),
        "penalties": {"attempts": pen_single_team[0], "goals": pen_single_team[1]},
    }
    p_te_xg = 1.0 / (1.0 + np.exp(-np.clip(x_te @ w_xg, -25.0, 25.0)))
    shot_brier = float(np.mean((p_te_xg - y_te) ** 2))
    shot_auc = roc_auc_binary(y_te.astype(np.int64), p_te_xg)
    shot_pr_auc = pr_auc_binary(y_te.astype(np.int64), p_te_xg)
    shot_f1_max = best_f1_binary(y_te.astype(np.int64), p_te_xg)
    pen_conv = round(pen_goals / max(1, pen_attempts), 4)

    # Shot-count xG proxy for feeds without shot locations: team xG ~ a * shots on target + b * other shots
    # (least squares through the origin on regulation-time team totals of the non-holdout matches)
    tallies = np.array(shot_tallies_train, dtype=np.float64)
    coef, *_ = np.linalg.lstsq(tallies[:, 1:], tallies[:, 0], rcond=None)
    resid = tallies[:, 0] - tallies[:, 1:] @ coef
    shot_proxy = {
        "per_shot_on_target": round(float(coef[0]), 4),
        "per_other_shot": round(float(coef[1]), 4),
        "n_team_matches": int(len(tallies)),
        "r2": round(float(1.0 - resid.var() / tallies[:, 0].var()), 4),
    }
    # Shoot-out base rates (non-holdout StatsBomb shoot-outs)
    so_kicks = [k for so in shootouts_train for k in so]
    so_goals = sum(1 for _t, out in so_kicks if out == "Goal")
    so_saved = sum(1 for _t, out in so_kicks if out in ("Saved", "Saved To Post"))
    # kick conversion and keeper saves from the StatsBomb kicks; who wins when kicking first from the hundreds of
    # full-international shoot-outs that record it (not used by the app's shoot-out model, which is symmetric: before
    # a shoot-out the coin toss is unknown)
    shootout_fit = {
        "n_shootouts": len(shootouts_train),
        "kicks": len(so_kicks),
        "conversion_rate": round(so_goals / max(1, len(so_kicks)), 4),
        "keeper_save_share": round(so_saved / max(1, len(so_kicks)), 4),
        "first_kicker_win_rate": first_kicker["win_rate"],
        "first_kicker": first_kicker,
    }
    print(
        f"   Shot-count xG proxy: {shot_proxy} | shoot-outs: {shootout_fit}"
    )
    print(
        f"3. Fitted Shot xG Logistic Model on {len(y_tr):,} train shots (L2 {xg_l2:g} by 5-fold CV: {xg_l2_cv}) -> "
        f"Out-of-Sample Test ({len(y_te):,} shots): ROC-AUC={shot_auc:.4f}, PR-AUC={shot_pr_auc:.4f}, "
        f"F1-Max={shot_f1_max:.4f}, Brier={shot_brier:.4f}\n"
        f"   Single-team seasons ({single_team_report['n_shots']} shots): holdout xG log-loss without them minus with "
        f"{ll_diff:+.5f} +/- {ll_diff_se:.5f}; penalty conversion {pen_conv} with, "
        f"{single_team_report['penalty_conversion_without']} without."
    )

    # 4. Empirical 15-minute goal arrival shares & Extra-Time intensity factor
    reg_goals_per_match = reg_total_goals / max(1, reg_matches_count)
    et_goals_per_match = et_total_goals / max(1, et_matches_count)
    # extra-time goals per match (30') relative to regulation goals per match (90')
    et_intensity_factor = round(et_goals_per_match / reg_goals_per_match, 4)

    # 6a. Leak-free national-team priors: Elo x neutral-aware time-decayed Poisson GLM from full-international
    #     results strictly before kickoff. Every setting (GLM half-life / L2 / friendly weight / window, Elo K rule /
    #     goal-margin power / home advantage, the Elo->goals link, the blend weight, the rating threshold) is chosen
    #     here by walk-forward validation on competitive internationals that all precede the holdout tournaments.
    intl_cfg, intl_val_report = select_intl_prior_config(intl_results)
    intl_index = InternationalRatingsIndex(intl_results, config=intl_cfg)
    intl_rho = float(intl_val_report["scoring_rho"])
    n_intl_val, blend_ll_by_w = intl_val_report["validation_matches"], intl_val_report["blend_logloss_by_w_glm"]
    print(
        f"3b. National-team priors on {n_intl_val:,} competitive internationals [{INTL_VALIDATION_START}, "
        f"{INTL_VALIDATION_END}): GLM half-life={intl_cfg.glm_half_life_days:g}d tau={intl_cfg.glm_l2_tau:g} "
        f"friendly weight={intl_cfg.glm_friendly_weight:g} window={intl_cfg.glm_window_days}d | Elo K base="
        f"{intl_cfg.elo_k_base:g} importance power={intl_cfg.elo_k_importance_power:g} margin power="
        f"{intl_cfg.elo_margin_power:g} HFA={intl_cfg.elo_home_advantage:g} | link {intl_cfg.elo_lambda_coefs} | blend "
        f"w_glm={intl_cfg.blend_w_glm:.1f} (val log-loss {blend_ll_by_w[f'{intl_cfg.blend_w_glm:.1f}']}) | min matches="
        f"{intl_cfg.min_matches} | scoring rho={intl_rho}"
    )

    # 6c. Leak-free club priors: Elo x division-aware time-decayed Poisson GLM over football-data.co.uk league results
    #     strictly before kickoff; hyper-parameters chosen on 2010/11-2014/15, before every StatsBomb training season.
    club_cfg, club_val_report = select_club_prior_config(club_results)
    club_rho = float(club_val_report["scoring_rho"])
    season_fb = fit_season_fallback(club_results, rho=club_rho)
    fb_cfg = SeasonFallbackConfig(
        global_home_goals=season_fb["global_home_goals"],
        global_away_goals=season_fb["global_away_goals"],
        k_team=season_fb["k_team"],
        k_base=season_fb["k_base"],
    )
    alias_probe = ClubRatingsIndex(club_results, config=club_cfg)
    sb_alias_fixtures = [
        (m["date"], m["home"], m["away"], m["hs"], m["as"], SB_LEAGUE_DIVISION[m["cid"]])
        for m in sb_club_catalog
        if m["cid"] in SB_LEAGUE_DIVISION
    ]
    sb_aliases = learn_aliases_from_fixtures(alias_probe, sb_alias_fixtures)
    of_aliases = learn_aliases_from_fixtures(alias_probe, of_fixtures)
    # ESPN's names (plan 07, item 12: the data report found Flamengo, Braga, Sheffield Wed, LAFC ... unresolved, so
    # their matches got the league-average prior): from the 2024/25 league scoreboards, short and full names
    ensure_espn_fit_months()
    espn_months = espn_scoreboards.STOPPAGE_FIT_MONTHS
    espn_aliases = {
        **learn_aliases_from_fixtures(alias_probe, espn_scoreboards.alias_fixtures(espn_months, display=True)),
        **learn_aliases_from_fixtures(alias_probe, espn_scoreboards.alias_fixtures(espn_months)),
    }
    club_aliases = {**espn_aliases, **of_aliases, **sb_aliases}
    # League strength: European cup results (resolved with the learned aliases) link the national ladders. Matches
    # with a club from a country without league data are kept apart (`cup_only_results`) for the cup-only ratings,
    # which sit on top of the final league fit and change nothing in it.
    cup_all, cup_cov = resolve_cup_fixtures(
        ClubRatingsIndex(club_results, aliases=club_aliases), cup_fixtures, cup_only_clubs=True
    )
    cup_results = [r for r in cup_all if not (is_cup_only_team(r.home) or is_cup_only_team(r.away))]
    cup_only_results = [r for r in cup_all if is_cup_only_team(r.home) or is_cup_only_team(r.away)]
    club_cfg, cup_link_report = select_cup_linking(club_cfg, club_results, cup_results, club_aliases, rho=club_rho)
    # Short-term form / promotion adjustments, selected on top of the final (cup-linked) prior
    club_cfg, club_val_report["adjustments"] = select_club_adjustments(
        club_cfg, club_results + cup_results, club_aliases, rho=club_rho
    )
    # Matches a club needs in the window before the prior replaces the in-season fallback (on the final prior)
    club_cfg, club_val_report["min_matches"] = select_club_min_matches(
        club_cfg, club_results + cup_results, club_aliases, season_fb, rho=club_rho
    )
    # Clubs from countries without league data: cup-fitted ratings, vs the fallback such fixtures get without them
    app_club_fallback = (round(season_fb["global_home_goals"], 2), round(season_fb["global_away_goals"], 2))
    club_cfg, cup_only_report = select_cup_only_ratings(
        club_cfg, club_results, cup_results, cup_only_results, club_aliases, rho=club_rho, fallback=app_club_fallback
    )
    club_index = ClubRatingsIndex(club_results + cup_results + cup_only_results, config=club_cfg, aliases=club_aliases)
    print(
        f"    European cups: {cup_cov['resolved']:,}/{cup_cov['total']:,} matches between clubs in the league data "
        f"({cup_cov['host_league']:,} through a host league), {cup_cov['cup_only']:,} with a club from a country without "
        f"league data, {cup_cov['unresolved_name']:,} with an unmatched club name | linking chosen: "
        f"{cup_link_report['chosen']} (val cup log-loss {cup_link_report['cup_logloss'][cup_link_report['chosen']]} vs "
        f"equal strength {cup_link_report['cup_logloss'][f'k=0,tau={math.inf:g}']}, "
        f"n={cup_link_report['cup_validation_matches']})"
    )
    print(
        f"    Cup-only clubs: {len(club_index.cup_only_teams)} clubs from {len(club_index.cup_only_countries)} countries | "
        f"adopted={cup_only_report['adopted']} {cup_only_report.get('chosen', cup_only_report.get('reason', ''))} | val "
        f"log-loss {cup_only_report.get('logloss', {}).get(cup_only_report.get('chosen', ''))} vs fallback "
        f"{cup_only_report.get('logloss_fallback')} on {cup_only_report.get('rated_matches', 0)} matches"
    )
    print(
        f"3c. Club priors: GLM half-life={club_cfg.glm_half_life_days:.0f}d tau={club_cfg.glm_l2_tau:g} window="
        f"{club_cfg.glm_window_days}d | Elo K={club_cfg.elo_k:g} margin power={club_cfg.elo_margin_power:g} "
        f"| min matches={club_cfg.min_matches} scoring rho={club_rho} "
        f"HFA={club_cfg.elo_home_advantage:g} link={club_cfg.elo_lambda_coefs} | blend w_glm={club_cfg.blend_w_glm:.1f} "
        f"(val {club_val_report['validation_matches']:,} matches, log-loss "
        f"{club_val_report['blend_logloss_by_w_glm'][f'{club_cfg.blend_w_glm:.1f}']}) | aliases learned: "
        f"{len(sb_aliases)} StatsBomb + {len(of_aliases)} openfootball + {len(espn_aliases)} ESPN names"
    )
    shot_rep = club_val_report["shots"]
    print(
        f"    Shot-based form: {shot_rep['chosen']} adopted={shot_rep['adopted']} | link={club_cfg.shot_link} "
        f"blend (goals, shots, Elo)={club_cfg.blend_with_shots} | val log-loss "
        f"{shot_rep['best_blend_by_candidate'][shot_rep['chosen']]['logloss']} vs goals-only "
        f"{shot_rep['goals_only_blend_logloss']} on {shot_rep['validation_matches_with_shot_ratings']:,} matches"
    )
    adj_rep = club_val_report["adjustments"]
    print(
        f"    Short-term adjustments: adopted={adj_rep['adopted']} {adj_rep.get('chosen', '')} coefs={adj_rep.get('coefs')} | "
        f"2-fold CV log-loss {min(adj_rep['cv_logloss'].values())} vs {adj_rep['logloss_without_adjustments']} without"
    )
    print(
        f"    In-season fallback: k_team={season_fb['k_team']:g}, k_base={season_fb['k_base']:g}, global means "
        f"{season_fb['global_home_goals']}/{season_fb['global_away_goals']}"
    )

    # Leak-free priors for EVERY StatsBomb men's club match in the catalog: shipped for app replays and reused below
    sb_club_priors: dict[str, list[float]] = {}
    sb_club_cov: dict[str, int] = defaultdict(int)
    catalog_by_comp: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
    for m in sb_club_catalog:
        catalog_by_comp[(m["cid"], m["sid"])].append(m)
    for m in sorted(sb_club_catalog, key=lambda r: r["date"]):
        comp = by_statsbomb(m["cid"])
        div = comp.league_division if comp else None
        cross = bool(comp and comp.cross_league)
        pr_c: tuple[float, float] | None = None
        if comp is not None and (div is not None or cross):
            country = ALL_DIVISIONS[div][0] if div is not None else None
            h_id, a_id = club_index.resolve(m["home"], country), club_index.resolve(m["away"], country)
            if h_id is not None and a_id is not None:
                pr_c = club_index.predict_ids(h_id, a_id, m["date"], neutral=cross, division=comp.division)
        if pr_c is None:
            sb_club_cov["not_covered"] += 1
            continue
        sb_club_cov["club_elo_glm"] += 1
        sb_club_priors[str(m["match_id"])] = [round(pr_c[0], 3), round(pr_c[1], 3)]
    print(f"    StatsBomb club catalog priors: {dict(sb_club_cov)}")

    snaps_by_comp: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
    for s_c in match_snapshots:
        snaps_by_comp[(s_c["cid"], s_c["sid"])].append(s_c)

    prior_cache: dict[int, tuple[float, float]] = {}
    prior_sources: dict[str, int] = defaultdict(int)

    def _match_priors(sn: dict[str, Any]) -> tuple[float, float]:
        mid = int(sn["mid"])
        hit = prior_cache.get(mid)
        if hit is not None:
            return hit
        pr, src = snapshot_prior(
            sn,
            intl_index=intl_index,
            sb_club_priors=sb_club_priors,
            season_snaps=snaps_by_comp[(sn["cid"], sn["sid"])],
            fb_cfg=fb_cfg,
        )
        prior_sources[f"{src}:{sn['split']}"] += 1
        prior_cache[mid] = pr
        return pr

    # 5. Strength-adjusted tactical posture multipliers (training matches only): xG for / against while in a posture
    #    relative to what the team's and opponent's leak-free pre-match priors predict for those minutes, normalised so
    #    'balanced' = 1. Postures with fewer than POSTURE_MIN_MINUTES of data are not shipped.
    snap_by_mid = {int(s_c["mid"]): s_c for s_c in match_snapshots}
    post_acc: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0, 0.0])
    post_by_match: dict[str, dict[int, list[float]]] = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0, 0.0, 0.0]))
    for p_mid, p_team, posture, f_min, f_xg, f_xga in posture_rows:
        sn_p = snap_by_mid[p_mid]
        lh_p, la_p = _match_priors(sn_p)
        own, opp = (lh_p, la_p) if p_team == sn_p["h_team"] else (la_p, lh_p)
        acc = post_acc[posture]
        acc[0] += f_min
        for j_v, v in enumerate((f_xg, f_xga, own * f_min / 90.0, opp * f_min / 90.0)):
            acc[1 + j_v] += v
            post_by_match[posture][p_mid][j_v] += v
    fitted_postures = fit_posture_multipliers(post_acc, post_by_match)
    print(
        "3d. Strength-adjusted postures (train only): "
        + ", ".join(f"{k}: att={v['attack_mult']} def={v['defense_mult']} ({v['sample_minutes']:.0f} min)" for k, v in fitted_postures.items())
    )

    # 5a. Position baselines for player profiles (training matches only): per-90 xG / xA and defensive actions
    # Per-player totals over the non-holdout matches -> position means + empirical-Bayes prior minutes
    player_tot: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for _d_m, split_m, deltas in player_match_deltas:
        if split_m == "test_full":
            continue
        for pn, pd in deltas.items():
            acc = player_tot[(pd["pos"], pn)]
            for key in ("mins", "xg", "xa", "xg2", "xa2", "def_actions", "pen_att", "pen_scored"):
                acc[key] += float(pd.get(key, 0.0))
    pos_baselines: dict[str, dict[str, Any]] = {}
    for pos_k in sorted({pos for pos, _pn in player_tot}):
        rows_p = [v for (pos, _pn), v in player_tot.items() if pos == pos_k and v["mins"] > 0]
        mins_p = np.array([v["mins"] for v in rows_p])
        entry: dict[str, Any] = {"player_minutes": round(float(mins_p.sum()), 1), "players": len(rows_p)}
        for stat in ("xg", "xa"):
            tot = np.array([v[stat] for v in rows_p])
            mu = float(tot.sum() / mins_p.sum())  # per minute
            entry[f"{stat}_per90"] = round(mu * 90.0, 4)
            entry[f"{stat}_prior_minutes"] = eb_prior_minutes(tot, mins_p, float(sum(v[f"{stat}2"] for v in rows_p)))
        entry["def_actions_per90"] = round(float(sum(v["def_actions"] for v in rows_p) / mins_p.sum() * 90.0), 3)
        pos_baselines[pos_k] = entry
    pen_att_arr = np.array([v["pen_att"] for v in player_tot.values() if v["pen_att"] > 0])
    pen_sc_arr = np.array([v["pen_scored"] for v in player_tot.values() if v["pen_att"] > 0])
    pen_prior_strength = eb_beta_prior_strength(pen_sc_arr, pen_att_arr)
    print("3e. Position baselines (train only): " + ", ".join(f"{k}: xG90={v['xg_per90']} xA90={v['xa_per90']}" for k, v in pos_baselines.items()))

    # 5b. Red-card scoring effects (Poisson regression on train_full goal timelines, leak-free prior offsets)
    red_fit = fit_red_card_effects([s_c for s_c in match_snapshots if s_c["split"] == "train_full"], _match_priors)
    beta_self, beta_opp = red_fit["beta_self"], red_fit["beta_opp"]
    print(
        f"3f. Red cards ({red_fit['n_red_cards']} in {red_fit['n_matches']} train matches): beta_self={beta_self} "
        f"+/- {red_fit['beta_self_se']}, beta_opp={beta_opp} +/- {red_fit['beta_opp_se']}"
    )

    # 5c. Player fatigue retention curve from pressing intensity by minutes on the pitch (train_full, no-ET matches)
    fatigue_fit = fit_fatigue_curve(fat_count_tr, fat_expo_tr)
    print(
        f"3g. Fatigue: onset={fatigue_fit['onset_minute']:.0f}' decay={fatigue_fit['decay_per_35m']}/35' "
        f"floor={fatigue_fit['floor']} ({fatigue_fit['pressing_actions']:,} pressures over "
        f"{fatigue_fit['player_minutes']:,.0f} player-minutes)"
    )

    # 7. Dixon-Coles rho by plain maximum likelihood over the train_full matches (no prior, no hand-set bounds:
    # the search runs over the whole range where every tau stays positive)
    train_full_snaps = [s for s in match_snapshots if s["split"] == "train_full"]
    rho_priors = np.array([_match_priors(s) for s in train_full_snaps], dtype=np.float64)
    fitted_rho = fit_dc_rho(
        np.array([s["ft_h"] for s in train_full_snaps]),
        np.array([s["ft_a"] for s in train_full_snaps]),
        rho_priors[:, 0],
        rho_priors[:, 1],
    )
    print(f"4. Fitted Dixon-Coles rho={fitted_rho:.4f} (plain MLE) over {len(train_full_snaps)} full train matches.")

    # 4b. Empirical 18 x 5-minute goal curve with 45'+/90'+ stoppage, from train_full only: what the training
    # matches' in-play checkpoints use (the app serves the recent matches' curve, 4c)
    mean_p1_extra = round(float(np.mean(p1_extras_train)) if p1_extras_train else 1.46, 2)
    mean_p2_extra = round(float(np.mean(p2_extras_train)) if p2_extras_train else 4.01, 2)
    train_timing = goal_timing_summary(bins_5m_train, stop_1h_train, stop_2h_train, mean_p2_extra)
    stoppage_remaining = fit_stoppage_remaining(p2_extras_train)
    print(
        f"4b. Second-half stoppage still to come after 0/2/4' played (training matches): "
        f"{', '.join(str(v) for v in stoppage_remaining['expected_remaining_min'][:5:2])}' "
        f"(99th percentile {stoppage_remaining['p99_min']}')."
    )

    # 4c. The served second-half stoppage and goal timing: the training matches (2015/16-2022) are from before
    # stoppage got longer, so the app's expected stoppage comes from ESPN's final clocks of season 2024/25 of the
    # competitions it follows, and its goal-timing curve from those matches' goal minutes (plan 07, item 12: with
    # longer first-half stoppage, more of the goals come before half-time). The holdout report checks both on the
    # later matches only. The first-half stoppage mean stays the training matches' (ESPN's scoreboards don't give it).
    ensure_espn_fit_months()
    recent_stoppage = list(espn_scoreboards.final_stoppages(espn_scoreboards.STOPPAGE_FIT_MONTHS).values())
    served_mean_p2 = round(float(np.mean(recent_stoppage)), 2)
    served_stoppage = {
        **fit_stoppage_remaining(recent_stoppage),
        "source": "ESPN final clocks (90'+k: k - 0.5 minutes), finished matches 2024-08..2025-07 of the followed "
        "competitions",
        "n_matches": len(recent_stoppage),
    }
    served_era = (served_mean_p2, StoppageRemaining.model_validate(served_stoppage))
    recent_goals = espn_scoreboards.goal_timing(espn_scoreboards.STOPPAGE_FIT_MONTHS)
    served_timing = {
        **goal_timing_summary(
            recent_goals["bins_5m"],
            recent_goals["stop_1h_goals"],
            recent_goals["stop_2h_goals"],
            round(recent_goals["mean_stoppage_2h"], 2),
        ),
        "source": "ESPN scoreboard goal minutes, finished matches 2024-08..2025-07 of the followed competitions whose "
        "details give the 90' score and whose final clock records the stoppage",
        "n_matches": recent_goals["n_matches"],
    }
    served_weight = served_stoppage_weight(train_timing, served_timing)
    print(
        f"4c. Served second-half stoppage ({len(recent_stoppage)} ESPN matches, 2024/25): mean {served_mean_p2}' "
        f"(training matches {mean_p2_extra}'), still to come after 0/2/4' played: "
        f"{', '.join(str(v) for v in served_stoppage['expected_remaining_min'][:5:2])}'.\n"
        f"    Served goal timing ({served_timing['n_matches']} matches, {served_timing['n_goals']} goals): 15-minute "
        f"shares {served_timing['shares_15m']} (training {train_timing['shares_15m']}), 40'-45' incl. 45'+ "
        f"{served_timing['shares_5m'][8]} (training {train_timing['shares_5m'][8]}), stoppage weight/min "
        f"{served_timing['weight_per_min']} +/- {served_timing['weight_se']} (training {train_timing['weight_per_min']} "
        f"+/- {train_timing['weight_se']}; served {served_weight})."
    )

    def _build_ck_rows(
        snaps_in: list[dict[str, Any]],
        checkpoints: tuple[int, ...],
        prior_fn: Any = None,
    ) -> list[dict[str, Any]]:
        prior_of = prior_fn or _match_priors
        out_rows: list[dict[str, Any]] = []
        for sn in snaps_in:
            lh0, la0 = prior_of(sn)
            ft_h, ft_a = sn["ft_h"], sn["ft_a"]
            true_cls = 0 if ft_h > ft_a else (1 if ft_h == ft_a else 2)
            for ck in checkpoints:
                out_rows.append(
                    {
                        "mid": int(sn["mid"]),
                        "lh0": lh0,
                        "la0": la0,
                        "ft_h": ft_h,
                        "ft_a": ft_a,
                        "true_cls": true_cls,
                        **checkpoint_row(sn["timeline"], float(ck)),
                    }
                )
        return out_rows

    # 8. The in-play settings (plan 07, item 3): 5-fold GroupKFold(match) on the train_full matches, by the likelihood
    # of the final score, at 0'-88' and 90'+1..+5 (matches still being played), with the stoppage known then in those
    # matches (the training-era table above, never the stoppage played)
    train_era = (mean_p2_extra, StoppageRemaining.model_validate(stoppage_remaining))
    fixed = InplayFixed(
        rho=fitted_rho,
        beta_self=beta_self,
        beta_opp=beta_opp,
        shares_5m=tuple(train_timing["shares_5m"]),
        stoppage_2h_weight_per_min=train_timing["weight_per_min"],
        era=train_era,
    )
    train_full_sorted = sorted(train_full_snaps, key=lambda s: int(s["mid"]))
    train_rows = inplay_rows(train_full_sorted, _match_priors, train_era)
    inplay_fit = fit_inplay(train_rows, fixed)
    best_x = np.round(inplay_fit.x, 4)
    best_gs = tuple(float(v) for v in best_x[:6])
    best_kappa = float(best_x[6])
    best_mom_w = tuple(float(v) for v in best_x[7:12])
    best_poss = float(best_x[12])
    best_temps = tuple(round(t, 4) for t in inplay_fit.temps)
    mom_scales = inplay_fit.mom_scales
    inplay_at_bound = inplay_fit.at_bound
    # served: the fitted settings with the recent matches' stoppage and goal timing
    served_inplay = fixed._replace(
        shares_5m=tuple(served_timing["shares_5m"]),
        stoppage_2h_weight_per_min=served_weight,
        era=served_era,
    ).params(best_x, mom_scales, best_temps)
    cv_report = inplay_report(train_rows, inplay_oof_scores(train_rows, fixed, inplay_fit))
    fold_sd = np.std(inplay_fit.fold_x, axis=0)
    print(
        f"4b. 5-Fold GroupKFold(match_id) on {len(train_full_sorted)} matches ({len(train_rows['minute'])} checkpoints), "
        f"final-score likelihood:\n"
        f"    GS={best_gs} | kappa={best_kappa} | possession={best_poss} | mom={best_mom_w} (scales {mom_scales}) | "
        f"temps={best_temps} | fold sd {np.round(fold_sd, 3).tolist()} | parameters at an optimiser bound: "
        f"{inplay_at_bound or 'none'}\n"
        f"    out of fold 0'-75': {cv_report['checkpoints_0_75']}\n"
        f"    late goals (actual - predicted): "
        + ", ".join(f"{r['minute']:g}' {r['team']} {r['actual_minus_predicted']:+.3f}±{r['se']:.3f}" for r in cv_report["late_goals"])
    )

    # 8b. Out-of-sample validation on the holdout matches (Euro 2024, Copa America 2024, AFCON 2023, UCL finals)
    def _eval_snapshots(
        snaps: list[dict[str, Any]],
        *,
        return_cluster_arrays: bool = False,
        prior_fn: Any = None,
    ) -> dict[str, Any]:
        brier_list: list[float] = []
        logloss_list: list[float] = []
        rps_all: list[float] = []
        rps_inplay_list: list[float] = []
        pre_top1: list[int] = []
        pre_top3: list[int] = []
        pre_goal_mae: list[float] = []
        inplay_top1: list[int] = []
        inplay_top3: list[int] = []
        inplay_goal_mae: list[float] = []

        y_true_all: list[int] = []
        probs_all: list[list[float]] = []
        mids_all: list[int] = []
        minutes_all: list[int] = []
        y_true_in: list[int] = []
        probs_in: list[list[float]] = []
        mids_in: list[int] = []
        prematch_repeated_probs: list[list[float]] = []

        by_min_stats: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
        rel_pairs: list[tuple[float, int]] = []

        rows_eval = _build_ck_rows(snaps, (0, 15, 30, 45, 60, 75), prior_fn=prior_fn)
        pre_by_mid: dict[int, list[float]] = {}

        # the served model with this run's fitted values, over every checkpoint at once
        def _col(key: str) -> np.ndarray:
            return np.array([r_c[key] for r_c in rows_eval], dtype=np.float64)

        if rows_eval:
            eval_rates, eval_mats = inplay_model.batch(
                served_inplay,
                _col("lh0"), _col("la0"), _col("minute"),
                _col("gh").astype(np.int64), _col("ga").astype(np.int64),
                _col("rh").astype(np.int64), _col("ra").astype(np.int64),
                added_time=round(served_mean_p2),  # what the app uses before 90' (`expected_stoppage`)
                live=inplay_model.LiveEvidence(
                    _col("h_xg"),
                    _col("a_xg"),
                    _col("poss_h"),
                    np.array([r_c["mom_d"] for r_c in rows_eval], dtype=np.float64),
                    np.array([r_c["live"] for r_c in rows_eval], dtype=bool),
                ),
            )

        for i_row, r in enumerate(rows_eval):
            ck_min = int(r["minute"])
            gh, ga = r["gh"], r["ga"]
            ft_h, ft_a, true_cls = r["ft_h"], r["ft_a"], r["true_cls"]
            actual_1x2 = [1.0 if true_cls == 0 else 0.0, 1.0 if true_cls == 1 else 0.0, 1.0 if true_cls == 2 else 0.0]

            lh_rem, la_rem = float(eval_rates.home[i_row]), float(eval_rates.away[i_row])
            mat = eval_mats[i_row]

            preds = [
                float(np.tril(mat, k=-1).sum()),
                float(np.trace(mat)),
                float(np.triu(mat, k=1).sum()),
            ]
            if ck_min == 0:
                pre_by_mid[r["mid"]] = preds
            ll = -math.log(max(1e-6, preds[true_cls]))
            logloss_list.append(ll)

            bs = sum((preds[k] - actual_1x2[k]) ** 2 for k in range(3))
            rps = 0.5 * ((preds[0] - actual_1x2[0]) ** 2 + ((preds[0] + preds[1]) - (actual_1x2[0] + actual_1x2[1])) ** 2)
            brier_list.append(bs)
            rps_all.append(rps)
            y_true_all.append(true_cls)
            probs_all.append(preds)
            mids_all.append(r["mid"])
            minutes_all.append(ck_min)
            prematch_repeated_probs.append(pre_by_mid.get(r["mid"], preds))
            for k in range(3):
                rel_pairs.append((preds[k], int(actual_1x2[k])))

            flat_scores = sorted([(mat[i, j], i, j) for i in range(11) for j in range(11)], reverse=True)
            actual_pair = (min(10, ft_h), min(10, ft_a))
            hit1 = 1 if (flat_scores[0][1], flat_scores[0][2]) == actual_pair else 0
            hit3 = 1 if any((s[1], s[2]) == actual_pair for s in flat_scores[:3]) else 0
            g_mae = 0.5 * (abs((gh + lh_rem) - ft_h) + abs((ga + la_rem) - ft_a))

            by_min_stats[ck_min]["top1"].append(float(hit1))
            by_min_stats[ck_min]["top3"].append(float(hit3))
            by_min_stats[ck_min]["goal_mae"].append(g_mae)
            by_min_stats[ck_min]["brier"].append(bs)

            if ck_min == 0:
                pre_top1.append(hit1)
                pre_top3.append(hit3)
                pre_goal_mae.append(g_mae)
            else:
                inplay_top1.append(hit1)
                inplay_top3.append(hit3)
                inplay_goal_mae.append(g_mae)
                rps_inplay_list.append(rps)
                y_true_in.append(true_cls)
                probs_in.append(preds)
                mids_in.append(r["mid"])

        macro_f1_all, weighted_f1_all, macro_auc_all = multiclass_f1_and_auc(y_true_all, np.array(probs_all))
        macro_f1_in, _, macro_auc_in = multiclass_f1_and_auc(y_true_in, np.array(probs_in))

        bins_out: list[dict[str, Any]] = []
        for b_i in range(10):
            lo, hi = b_i * 0.1, (b_i + 1) * 0.1
            pts = [y for p, y in rel_pairs if (lo <= p < hi or (b_i == 9 and lo <= p <= 1.0))]
            p_pts = [p for p, _ in rel_pairs if (lo <= p < hi or (b_i == 9 and lo <= p <= 1.0))]
            if pts:
                bins_out.append(
                    {
                        "bin_label": f"{int(lo * 100)}–{int(hi * 100)}%",
                        "predicted_mean": round(float(np.mean(p_pts)), 4),
                        "observed_freq": round(float(np.mean(pts)), 4),
                        "count": len(pts),
                    }
                )
        tot_rel = max(1, sum(b["count"] for b in bins_out))
        ece = float(sum((b["count"] / tot_rel) * abs(b["observed_freq"] - b["predicted_mean"]) for b in bins_out))

        out_dict: dict[str, Any] = {
            "multiclass_brier": round(float(np.mean(brier_list)), 4),
            "multiclass_log_loss": round(float(np.mean(logloss_list)), 4),
            "rps_overall": round(float(np.mean(rps_all)), 4),
            "rps_inplay": round(float(np.mean(rps_inplay_list)), 4),
            "macro_f1_overall": round(macro_f1_all, 4),
            "weighted_f1_overall": round(weighted_f1_all, 4),
            "macro_roc_auc_overall": round(macro_auc_all, 4),
            "macro_f1_inplay": round(macro_f1_in, 4),
            "macro_roc_auc_inplay": round(macro_auc_in, 4),
            "calibration_ece": round(ece, 4),
            "exact_score_top1_prematch_pct": round(float(np.mean(pre_top1)) * 100.0, 2),
            "exact_score_top3_prematch_pct": round(float(np.mean(pre_top3)) * 100.0, 2),
            "goal_mae_prematch": round(float(np.mean(pre_goal_mae)), 4),
            "exact_score_top1_inplay_pct": round(float(np.mean(inplay_top1)) * 100.0, 2),
            "exact_score_top3_inplay_pct": round(float(np.mean(inplay_top3)) * 100.0, 2),
            "goal_mae_inplay": round(float(np.mean(inplay_goal_mae)), 4),
            "checkpoint_accuracy": [
                {
                    "minute": ck,
                    "top1_exact_pct": round(float(np.mean(by_min_stats[ck]["top1"])) * 100.0, 2),
                    "top3_exact_pct": round(float(np.mean(by_min_stats[ck]["top3"])) * 100.0, 2),
                    "goal_mae": round(float(np.mean(by_min_stats[ck]["goal_mae"])), 4),
                    "brier": round(float(np.mean(by_min_stats[ck]["brier"])), 4),
                }
                for ck in (0, 15, 30, 45, 60, 75)
            ],
            "reliability_bins": bins_out,
        }
        if return_cluster_arrays:
            out_dict["_cluster"] = {
                "mids_all": mids_all,
                "minutes_all": minutes_all,
                "y_true_all": y_true_all,
                "probs_all": np.array(probs_all, dtype=np.float64),
                "probs_pre": np.array(prematch_repeated_probs, dtype=np.float64),
                "mids_in": mids_in,
                "y_true_in": y_true_in,
                "probs_in": np.array(probs_in, dtype=np.float64),
            }
        return out_dict

    test_snaps = [s for s in match_snapshots if s["split"] == "test_full"]
    test_eval = _eval_snapshots(test_snaps, return_cluster_arrays=True)
    # the item-3 diagnostics on the holdout too: the served settings and stoppage, every checkpoint up to 90'+5
    test_rows = inplay_rows(test_snaps, _match_priors, served_era)
    holdout_inplay = inplay_report(test_rows, inplay_scores(served_inplay, test_rows))
    # Same fitted in-play parameters with a no-information prior (average home / away goals of the fitted results):
    # isolates what the team-strength priors add
    def _base_rate_priors(sn: dict[str, Any]) -> tuple[float, float]:
        if sn["cid"] in NATIONAL_TEAM_CIDS:
            return float(intl_base_rates[0]), float(intl_base_rates[1])
        return float(season_fb["global_home_goals"]), float(season_fb["global_away_goals"])

    intl_val_mask = (intl_index.d >= date.fromisoformat(INTL_VALIDATION_START).toordinal()) & (
        intl_index.d < date.fromisoformat(INTL_VALIDATION_END).toordinal()
    )
    intl_base_rates = (float(np.mean(intl_index.yh[intl_val_mask])), float(np.mean(intl_index.ya[intl_val_mask])))
    test_eval_legacy = _eval_snapshots(test_snaps, return_cluster_arrays=True, prior_fn=_base_rate_priors)
    cl_team = test_eval.pop("_cluster")
    cl_legacy = test_eval_legacy.pop("_cluster")

    inplay_vs_pre_se = clustered_logloss_diff(
        cl_team["mids_all"], cl_team["y_true_all"], cl_team["probs_all"], cl_team["probs_pre"]
    )
    prior_vs_legacy_se = clustered_logloss_diff(
        cl_team["mids_all"], cl_team["y_true_all"], cl_team["probs_all"], cl_legacy["probs_all"]
    )

    def _paired_brier_at(cl_new: dict[str, Any], cl_old: dict[str, Any], minute: int) -> dict[str, float | int]:
        """Paired per-match multiclass Brier improvement (old - new) at one checkpoint, with its standard error."""
        mins = np.array(cl_new["minutes_all"])
        sel = np.where(mins == minute)[0]
        y_oh = np.eye(3)[np.array(cl_new["y_true_all"])[sel]]
        b_new = ((cl_new["probs_all"][sel] - y_oh) ** 2).sum(axis=1)
        b_old = ((cl_old["probs_all"][sel] - y_oh) ** 2).sum(axis=1)
        d = b_old - b_new
        se = float(np.std(d, ddof=1) / math.sqrt(len(d))) if len(d) > 1 else 0.0
        return {
            "n_matches": len(d),
            "brier_new": round(float(b_new.mean()), 4),
            "brier_base_rate_prior": round(float(b_old.mean()), 4),
            "diff": round(float(d.mean()), 4),
            "se": round(se, 4),
            "n_sd": round(float(d.mean() / se), 2) if se > 0 else 0.0,
        }

    prematch_prior_gain = _paired_brier_at(cl_team, cl_legacy, 0)
    test_eval["prior_comparison"] = {
        "baseline": "average home / away goals, no team information",
        "prematch_brier_vs_base_rate_prior": prematch_prior_gain,
        "base_rate_prior_checkpoint_brier": [
            {"minute": c["minute"], "brier": c["brier"]} for c in test_eval_legacy["checkpoint_accuracy"]
        ],
        "base_rate_prior_multiclass_brier": test_eval_legacy["multiclass_brier"],
        "cluster_se_logloss_vs_base_rate_prior": prior_vs_legacy_se,
    }
    print(
        f"5. Holdout Validation ({len(test_snaps)} matches, reused to compare versions since v3: indicative), kappa={best_kappa}:\n"
        f"   Priors used: {dict(prior_sources)}\n"
        f"   0' Brier: leak-free team prior={prematch_prior_gain['brier_new']} vs base-rate prior="
        f"{prematch_prior_gain['brier_base_rate_prior']} -> diff={prematch_prior_gain['diff']:+.4f} +/- "
        f"{prematch_prior_gain['se']:.4f} (n_sd={prematch_prior_gain['n_sd']:+.2f})\n"
        f"   Cluster-SE all checkpoints (team prior vs base-rate prior, N={prior_vs_legacy_se['n_matches']} matches): "
        f"diff={prior_vs_legacy_se['diff']:+.4f} +/- {prior_vs_legacy_se['se_cluster']:.4f} (n_sd={prior_vs_legacy_se['n_sd']:+.2f})\n"
        f"   Pre-Match Top-1={test_eval['exact_score_top1_prematch_pct']}%, Top-3={test_eval['exact_score_top3_prematch_pct']}%, MAE={test_eval['goal_mae_prematch']}\n"
        f"   In-Play   Top-1={test_eval['exact_score_top1_inplay_pct']}%, Top-3={test_eval['exact_score_top3_inplay_pct']}%, MAE={test_eval['goal_mae_inplay']}\n"
        f"   Overall Macro F1={test_eval['macro_f1_overall']}, ROC-AUC={test_eval['macro_roc_auc_overall']} | In-Play Macro F1={test_eval['macro_f1_inplay']}, ROC-AUC={test_eval['macro_roc_auc_inplay']}\n"
        f"   Brier={test_eval['multiclass_brier']}, Log-Loss={test_eval['multiclass_log_loss']}, RPS={test_eval['rps_overall']}, ECE={test_eval['calibration_ece']}\n"
        f"   Cluster-SE (In-Play vs Pre-Match, N={inplay_vs_pre_se['n_matches']} matches): diff={inplay_vs_pre_se['diff']:+.4f} +/- {inplay_vs_pre_se['se_cluster']:.4f} (n_sd={inplay_vs_pre_se['n_sd']:+.2f})"
    )

    # Untouched-period checks of both pre-match priors (nothing above was tuned on these matches)
    club_fresh = club_fresh_test(club_index, season_fb, rho=club_rho)
    cup_fresh = cup_fresh_test(club_cfg, club_results, cup_results, club_aliases, rho=club_rho)
    cup_only_fresh = cup_only_fresh_test(
        club_cfg, club_results, cup_results, cup_only_results, club_aliases, rho=club_rho, fallback=app_club_fallback
    )
    cup_only_end = club_index.cup_only_before(FD_HISTORY_END)
    cup_only_offsets = (
        {
            c: round(float(cup_only_end.mean + e), 4)
            for c, e in zip(club_index.cup_only_countries, cup_only_end.country_eps, strict=True)
        }
        if cup_only_end is not None
        else {}
    )
    strength_glm = club_index.glm_before(FD_HISTORY_END)
    cup_countries = sorted({r.home[:3] for r in cup_results} | {r.away[:3] for r in cup_results})
    country_strength = {
        c: round(float(strength_glm.country_delta[club_index.cidx[c]]), 4) for c in cup_countries if c in club_index.cidx
    }
    intl_fresh = intl_fresh_test(intl_index, INTL_VALIDATION_END, INTL_FRESH_TEST_END, rho=intl_rho)
    intl_val_rows = (intl_index.d >= date.fromisoformat(INTL_VALIDATION_START).toordinal()) & (
        intl_index.d < date.fromisoformat(INTL_VALIDATION_END).toordinal()
    ) & ~intl_index.friendly
    intl_fallback = [round(float(np.mean(intl_index.yh[intl_val_rows])), 4), round(float(np.mean(intl_index.ya[intl_val_rows])), 4)]
    print(
        "6. Fresh tests on periods untouched by any tuning:\n"
        f"   Clubs {club_fresh['window']}: all divisions {club_fresh['all_divisions']} | Big-5 {club_fresh['big5_top_flights']}\n"
        f"   Club rating threshold on all {club_fresh['rating_threshold_check']['n_league_matches']:,} league matches "
        f"(prior if rated, else in-season fallback): log-loss by min matches "
        f"{club_fresh['rating_threshold_check']['logloss_all_league_matches_by_min_matches']} | share rated "
        f"{club_fresh['rating_threshold_check']['share_rated']}\n"
        f"   European cups {cup_fresh['window']}: {cup_fresh.get('all')} | cross-country {cup_fresh.get('cross_country')}\n"
        f"   Cup matches with a cup-only club {cup_only_fresh['window']} ({cup_only_fresh.get('rated', 0)}/"
        f"{cup_only_fresh['matches_with_a_cup_only_club']} rated): {cup_only_fresh.get('all')} | league club v cup-only "
        f"{cup_only_fresh.get('league_club_vs_cup_only')} | both cup-only {cup_only_fresh.get('both_cup_only')}\n"
        f"   Cup-only country strength (mean + offset) as of {FD_HISTORY_END}: "
        f"{dict(sorted(cup_only_offsets.items(), key=lambda kv: -kv[1]))}\n"
        f"   League strength offsets as of {FD_HISTORY_END}: "
        f"{dict(sorted(country_strength.items(), key=lambda kv: -kv[1]))}\n"
        f"   Internationals {intl_fresh['window']} (n={intl_fresh['n_matches']}): app prior (log-loss, Brier) "
        f"{intl_fresh['logloss_brier_app_prior']} ({intl_fresh['share_rated']:.1%} rated) | chosen blend, all rated "
        f"{intl_fresh['logloss_chosen_blend_all_rated']} | pre-window average goals "
        f"{intl_fresh['logloss_brier_pre_window_average_goals']}"
    )

    calibrated_payload = {
        "schema_version": "3.6.0",
        "dataset_summary": {
            "source": "Hudl / StatsBomb Open Data (Official Event & Lineup Streams)",
            "competitions": [c[2] for c in CORPUS_SEASONS],
            "total_matches": len(match_snapshots),
            "train_matches": train_match_count,
            "test_matches": test_match_count,
            "total_shots_fitted": len(shot_rows_train) + len(shot_rows_test),
            "total_pitch_events": total_events_count,
            "international_results_matches": len(intl_results),
        },
        "international_prior": {
            "source": "martj42/international_results (CC0) full-international results, strictly pre-kickoff",
            "results_url": INTL_RESULTS_URL,
            "statsbomb_competition_ids": sorted(NATIONAL_TEAM_CIDS),
            "glm": {
                "half_life_days": intl_cfg.glm_half_life_days,
                "l2_tau": intl_cfg.glm_l2_tau,
                "friendly_weight": intl_cfg.glm_friendly_weight,
                "window_days": intl_cfg.glm_window_days,
            },
            "elo": {
                "home_advantage": intl_cfg.elo_home_advantage,
                "k_base": intl_cfg.elo_k_base,
                "k_importance_power": intl_cfg.elo_k_importance_power,
                "margin_power": intl_cfg.elo_margin_power,
                "k_rule": "K = k_base * (eloratings K / 30)^k_importance_power; eloratings K: world cup 60, continental"
                " finals 50, qualifiers & Nations League 40, other 30, friendly 20",
                "lambda_coefs": list(intl_cfg.elo_lambda_coefs),
                "lambda_link": "log lam_H = c0 + c1*d + c2*home + c4*d^2 + c5*major; log lam_A = c0 - c1*d + c3*home + c4*d^2 + c5*major; d = (Elo_H - Elo_A)/400",
            },
            "blend_w_glm": intl_cfg.blend_w_glm,
            "min_matches": intl_cfg.min_matches,
            "selection": intl_val_report,
            "validation_window": [INTL_VALIDATION_START, INTL_VALIDATION_END],
            "validation_matches": n_intl_val,
            "validation_logloss_by_w_glm": blend_ll_by_w,
            "fresh_test": intl_fresh,
            "fallback_lambdas": intl_fallback,
        },
        "club_prior": {
            "source": "football-data.co.uk domestic league results (scores and, where recorded, shot counts) + "
            "openfootball European cup results (90' scores), strictly pre-kickoff",
            "divisions": sorted({r.division for r in club_results}),
            "history": [min(r.match_date for r in club_results).isoformat(), max(r.match_date for r in club_results).isoformat()],
            "glm": {
                "half_life_days": club_cfg.glm_half_life_days,
                "l2_tau": club_cfg.glm_l2_tau,
                "window_days": club_cfg.glm_window_days,
                "country_tau": club_cfg.glm_country_tau if math.isfinite(club_cfg.glm_country_tau) else None,
            },
            "elo": {
                "k": club_cfg.elo_k,
                "margin_power": club_cfg.elo_margin_power,
                "cup_k": club_cfg.elo_cup_k,
                "home_advantage": club_cfg.elo_home_advantage,
                "lambda_coefs": list(club_cfg.elo_lambda_coefs),
                "lambda_link": "log lam_H = bH[div] + c1*d + c2*d^2; log lam_A = bA[div] - c1*d + c2*d^2; d = (Elo_H - Elo_A)/400",
            },
            "blend_w_glm": club_cfg.blend_w_glm,
            "min_matches": club_cfg.min_matches,
            "shots": {
                "stat": club_cfg.shot_stat or None,
                "half_life_days": club_cfg.shot_half_life_days,
                "l2_tau": club_cfg.shot_l2_tau,
                "link": club_cfg.shot_link,
                "blend": list(club_cfg.blend_with_shots),
                "formula": "same-country fixture with shot ratings for both clubs: log lam_H = bH + w_g*(att_H+def_A)"
                " + w_s*link*(satt_H+sdef_A) + w_e*(c1*d + c2*d^2); cross-country fixtures (European cups) and clubs"
                " without shot counts: the goals-only blend",
            },
            "adjustments": {
                "coefs": {g: list(club_cfg.adjust_coefs[2 * i : 2 * i + 2]) for i, g in enumerate(club_cfg.adjust_groups)},
                "form_matches": club_cfg.form_matches,
                "formula": "same-country fixtures: log lam_H += form*(gf_dev_H, ga_dev_A) + promotion*(tier_gap_H, tier_gap_A);"
                " away side mirrored. gf/ga_dev: last form_matches league goals for/against minus the division mean; tier_gap:"
                " decay-weighted (tier of window matches - current tier). Rest days were tested and dropped.",
            },
            "selection": club_val_report,
            "season_fallback": season_fb,
            "fallback_lambdas": [season_fb["global_home_goals"], season_fb["global_away_goals"]],
            "fresh_test": club_fresh,
            "statsbomb_catalog_coverage": dict(sb_club_cov),
            "aliases_learned": {"statsbomb": len(sb_aliases), "openfootball": len(of_aliases)},
            "cup_linking": cup_link_report,
            "cup_coverage": cup_cov,
            "cup_fresh_test": cup_fresh,
            "country_strength_offsets": country_strength,
            "cross_league_note": (
                "UEFA cup results link the leagues (Elo points flow between countries; GLM country offsets identified by "
                "cup matches only). Countries without cup data (other continents) keep offset 0, i.e. an average "
                "European league."
            ),
            "cup_only": {
                "adopted": club_cfg.cup_only_clubs,
                "l2_tau": club_cfg.cup_only_l2_tau,
                "country_tau": club_cfg.cup_only_country_tau,
                "formula": "cup fixture with a club from a country without league data: log lam_H = bH[cup] + A_H + D_A"
                " + (S_H - S_A), log lam_A = bA[cup] + A_A + D_H - (S_H - S_A); league club: (att, def, country offset)"
                " of the league fit at the same cutoff; cup-only club: (att_u, def_u, mu + eps[country]) fitted on"
                " earlier non-neutral cup matches with that fit held fixed (L2 l2_tau on att_u/def_u, country_tau on eps,"
                " mu free). No Elo, shot or short-term terms.",
                "coverage": {
                    "cup_matches_with_a_cup_only_club": cup_cov["cup_only"],
                    "clubs": len(club_index.cup_only_teams),
                    "countries": len(club_index.cup_only_countries),
                    "host_league_codes": dict(CUP_HOST_LEAGUE),
                    "cup_matches_through_a_host_league": cup_cov["host_league"],
                },
                "selection": cup_only_report,
                "fresh_test": cup_only_fresh,
                "country_offsets": cup_only_offsets,
            },
        },
        "prior_sources": dict(prior_sources),
        "time_intensity_15min_shares": served_timing["shares_15m"],
        "time_intensity_5min_shares": served_timing["shares_5m"],
        "stoppage_1h_goal_share": served_timing["stop_1h_share"],
        "stoppage_2h_goal_share": served_timing["stop_2h_share"],
        "mean_stoppage_1h_min": mean_p1_extra,
        "mean_stoppage_2h_min": served_mean_p2,
        "stoppage_2h_weight_per_min": served_weight,
        "stoppage_2h_remaining": served_stoppage,
        "extra_time_intensity_factor": et_intensity_factor,
        "dixon_coles_rho": fitted_rho,
        "bayesian_prior_kappa": best_kappa,
        "possession_pace_coef": best_poss,
        "momentum_scales": dict(zip(inplay_model.MOMENTUM_FEATURES, mom_scales, strict=True)),
        "inplay_params_at_bound": inplay_at_bound,
        "inplay_fit": {
            "objective": "log-likelihood of the 90' final score (stoppage included) under the served score matrix",
            "checkpoints": [*INPLAY_CHECKPOINTS, *(f"90+{k}" for k in INPLAY_STOPPAGE_PLAYED)],
            "stoppage_checkpoints": "90'+k only for matches still being played then, with the stoppage known then",
            "folds": INPLAY_FOLDS,
            "n_matches": len(train_full_sorted),
            "n_checkpoints": len(train_rows["minute"]),
            "fold_sd": [round(float(v), 4) for v in fold_sd],
            "training_era": {
                "about": "second-half stoppage and goal timing of the training matches (StatsBomb train_full, "
                "2015/16-2022), what their checkpoints use; the app serves the recent matches' instead "
                "(stoppage_2h_remaining, time_intensity_5min_shares; stoppage_2h_weight_per_min only when it differs "
                "beyond noise, see served_goal_timing)",
                "mean_stoppage_2h_min": mean_p2_extra,
                "stoppage_2h_remaining": stoppage_remaining,
                "time_intensity_5min_shares": train_timing["shares_5m"],
                "stoppage_2h_weight_per_min": train_timing["weight_per_min"],
            },
            "served_goal_timing": {
                **{k: v for k, v in served_timing.items() if k in ("source", "n_matches", "n_goals")},
                "stoppage_2h_weight_per_min": {
                    "recent": served_timing["weight_per_min"],
                    "recent_se": served_timing["weight_se"],
                    "training": train_timing["weight_per_min"],
                    "training_se": train_timing["weight_se"],
                    "served": served_weight,
                    "rule": "the recent value only if it differs from the training one by more than 2 standard errors",
                },
            },
            "cross_validation_out_of_fold": cv_report,
            "holdout": holdout_inplay,
        },
        "shot_count_xg_proxy": shot_proxy,
        "shootout": shootout_fit,
        "game_state_params": {
            "lead1_early": best_gs[0],
            "lead1_counter_late": best_gs[1],
            "trail1_base": best_gs[2],
            "trail1_late": best_gs[3],
            "lead2plus": best_gs[4],
            "trail2plus": best_gs[5],
        },
        "momentum_weights": {
            "w_shots_10m": best_mom_w[0],
            "w_xg_5m_decay": best_mom_w[1],
            "w_xg_15m_decay": best_mom_w[2],
            "w_box_shots_15m": best_mom_w[3],
            "w_field_tilt_15m": best_mom_w[4],
        },
        "time_bucket_temperatures": {
            "t_0_30": best_temps[0],
            "t_30_60": best_temps[1],
            "t_60_90p": best_temps[2],
        },
        "player_position_baselines": pos_baselines,
        "penalty_conversion_prior_strength": pen_prior_strength,
        "red_card_beta_self": beta_self,
        "red_card_beta_opp": beta_opp,
        "red_card_fit": red_fit,
        "fatigue_onset_minute": fatigue_fit["onset_minute"],
        "fatigue_decay_per_35m": fatigue_fit["decay_per_35m"],
        "fatigue_floor": fatigue_fit["floor"],
        "fatigue_fit": fatigue_fit,
        "shot_xg_logistic": {
            "features": [
                "intercept",
                "distance_m",
                "goal_angle_rad",
                "distance_x_angle",
                "is_header",
                "is_set_piece",
                "under_pressure",
            ],
            "weights": [round(float(v), 5) for v in w_xg.tolist()],
            "l2_strength": xg_l2,
            "l2_cross_validation": xg_l2_cv,
            "single_team_seasons": single_team_report,
            "penalty_conversion_rate": pen_conv,
            "out_of_sample_brier": round(shot_brier, 4),
            "out_of_sample_roc_auc": round(shot_auc, 4),
            "out_of_sample_pr_auc": round(shot_pr_auc, 4),
            "out_of_sample_f1_max": round(shot_f1_max, 4),
        },
        "formation_postures": fitted_postures,
        "backtest_metrics": test_eval,
    }
    FittedParams.model_validate(calibrated_payload)
    CALIBRATED_OUT.parent.mkdir(parents=True, exist_ok=True)
    CALIBRATED_OUT.write_text(json.dumps(calibrated_payload, indent=2), encoding="utf-8")
    CLUB_ALIASES_OUT.write_text(
        json.dumps(
            {"_source": "learned by fixture matching (StatsBomb, openfootball) against football-data.co.uk", "aliases": dict(sorted(club_aliases.items()))},
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    SB_CLUB_PRIORS_OUT.write_text(
        json.dumps(
            {
                "_source": "leak-free club Elo x GLM pre-match (lambda_H, lambda_A) per StatsBomb match_id (football-data.co.uk results before kickoff)",
                "schema_version": calibrated_payload["schema_version"],
                "priors": sb_club_priors,
            },
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )
    print(f"   Wrote {len(club_aliases)} club-name aliases and {len(sb_club_priors)} StatsBomb club priors to app/data/")
    print(f"6. Wrote calibrated parameters to {CALIBRATED_OUT}")

    # 9. Re-export the flagship bundles from the local cache
    BUNDLED_DIR.mkdir(parents=True, exist_ok=True)
    snap_by_id = {s["mid"]: s for s in match_snapshots}

    with httpx.Client(timeout=20.0) as client:
        for spec in FLAGSHIP_BUNDLES:
            sb_id = int(spec["sb_id"])
            sn = snap_by_id[sb_id]
            evs = read_cached_json(client, f"events/{sb_id}.json")
            lus = read_cached_json(client, f"lineups/{sb_id}.json")
            h_name, a_name = sn["h_team"], sn["a_team"]
            cid, sid = sn["cid"], sn["sid"]

            # Same leak-free pre-match prior the backtest scored for this match
            lam_h_pre, lam_a_pre = (round(v, 2) for v in _match_priors(sn))

            # Player profiles from matches played strictly BEFORE this one (the replayed match never informs itself)
            p_stats: dict[str, dict[str, Any]] = defaultdict(
                lambda: {"mins": 0.0, "xg": 0.0, "xa": 0.0, "def_actions": 0, "pen_att": 0, "pen_scored": 0, "pos": "MF"}
            )
            for d_m, _split_m, deltas in player_match_deltas:
                if d_m >= str(sn["match_date"])[:10]:
                    continue
                for pn, pd in deltas.items():
                    ps = p_stats[pn]
                    for key_s in ("mins", "xg", "xa", "def_actions", "pen_att", "pen_scored"):
                        ps[key_s] += pd[key_s]
                    if pd["pos"] != "MF" or ps["pos"] == "MF":
                        ps["pos"] = pd["pos"]

            starters_set: dict[str, set[str]] = {h_name: set(), a_name: set()}
            for e in evs:
                if e["type"]["name"] == "Starting XI":
                    tn = e["team"]["name"]
                    for pl in e.get("tactics", {}).get("lineup", []):
                        starters_set[tn].add(pl["player"]["name"])

            roster_list: list[dict[str, Any]] = []
            for lu_team in lus:
                tname = lu_team["team_name"]
                side = "home" if tname == h_name else "away"
                for pl in lu_team.get("lineup", []):
                    pname = pl["player_name"]
                    jersey = pl.get("jersey_number")
                    pos_list = pl.get("positions") or []
                    raw_pos = pos_list[0].get("position", "") if pos_list else p_stats[pname]["pos"]
                    pos = normalize_pos(raw_pos) if len(raw_pos) > 2 else (raw_pos or "MF")
                    is_st = pname in starters_set[tname]
                    ps = p_stats[pname]
                    base_p = pos_baselines.get(pos) or pos_baselines["MF"]
                    xg90 = round(eb_shrunk_per90(ps["xg"], ps["mins"], base_p["xg_per90"], base_p["xg_prior_minutes"]), 3)
                    xa90 = round(eb_shrunk_per90(ps["xa"], ps["mins"], base_p["xa_per90"], base_p["xa_prior_minutes"]), 3)
                    pen_conv_p = round(
                        eb_shrunk_rate(ps["pen_scored"], ps["pen_att"], pen_conv, pen_prior_strength), 3
                    )
                    roster_list.append(
                        {
                            "player_id": f"sb-p-{pl['player_id']}",
                            "name": pname,
                            "team": side,
                            "jersey": jersey,
                            "position": pos,
                            "is_starter": is_st,
                            "is_on_pitch": is_st,
                            "minutes_played": 0.0,
                            "xg_per90": xg90,
                            "xa_per90": xa90,
                            "penalty_conversion": pen_conv_p,
                            "gk_penalty_save_pct": shootout_fit["keeper_save_share"],
                            "source": "statsbomb",
                        }
                    )

            feed = parse_statsbomb_events(evs, h_name, a_name, f"sb-{sb_id}")
            meta_row = next(m for m in all_meta if int(m["match_id"]) == sb_id)
            out_bundle = {
                "match_id": f"sb-{sb_id}",
                "statsbomb_match_id": sb_id,
                "match_date": meta_row.get("match_date", ""),
                "league_vi": spec["league_vi"],
                "league_en": spec["league_en"],
                "home_team": h_name,
                "away_team": a_name,
                "lambda_home_pre": lam_h_pre,
                "lambda_away_pre": lam_a_pre,
                "initial_minute": spec["initial_minute"],
                "headline_vi": spec["headline_vi"],
                "headline_en": spec["headline_en"],
                "knockout": spec["knockout"],
                "roster": roster_list,
                **feed.bundle_fields(),
            }
            out_path = BUNDLED_DIR / f"sb-{sb_id}.json"
            out_path.write_text(json.dumps(out_bundle, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"   Bundled {out_path.name}: {h_name} vs {a_name} ({len(feed.shots)} shots, {len(roster_list)} players)")


    # 10. Report-only holdouts of the parameters just written (plan 07, items 4a and 5; nothing in them chooses a
    #     setting): the holdout by the inputs each feed gives, its late and stoppage checkpoints, the club holdout and
    #     the ESPN feed replay (when its scoreboards were collected), into backtest_metrics. In a fresh process: it
    #     reads the written file, and this one holds the whole corpus in memory.
    gc.collect()
    report = subprocess.run(
        [sys.executable, "-u", str(Path(__file__).with_name("holdout_report.py")), "--write", "--workers", "3"],
        check=False,
    )
    if report.returncode != 0:
        print(f"   holdout_report.py failed ({report.returncode}): run it again with --write")


if __name__ == "__main__":
    main()
