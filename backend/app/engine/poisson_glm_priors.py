"""Time-Decayed L2-Regularized Poisson GLM Team Strength Model & Canonical Club Mapper.

Implements pure NumPy/SciPy L2-penalized Poisson regression with exponential time decay
(strength-of-schedule aware latent attack, defense, and home-advantage ratings) plus
canonical club-name mapping across ESPN, OpenFootball, and StatsBomb datasets, and
cluster-robust paired Log-Loss significance testing grouped by match ID.
"""

from __future__ import annotations

import difflib
import math
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import numpy as np
from scipy.optimize import minimize

# Canonical Big-5 club name dictionary normalizing ESPN, OpenFootball, and StatsBomb spellings
DEFAULT_TEAM_MAP: dict[str, str] = {
    # Premier League (en.1)
    "Arsenal FC": "Arsenal",
    "Aston Villa FC": "Aston Villa",
    "AFC Bournemouth": "Bournemouth",
    "Brentford FC": "Brentford",
    "Brighton & Hove Albion": "Brighton",
    "Brighton & Hove Albion FC": "Brighton",
    "Brighton and Hove Albion": "Brighton",
    "Burnley FC": "Burnley",
    "Cardiff City": "Cardiff",
    "Chelsea FC": "Chelsea",
    "Coventry City": "Coventry",
    "Crystal Palace FC": "Crystal Palace",
    "Everton FC": "Everton",
    "Fulham FC": "Fulham",
    "Huddersfield Town": "Huddersfield",
    "Hull City": "Hull",
    "Ipswich Town": "Ipswich",
    "Ipswich Town FC": "Ipswich",
    "Leeds United": "Leeds",
    "Leeds United FC": "Leeds",
    "Leicester City": "Leicester",
    "Leicester City FC": "Leicester",
    "Liverpool FC": "Liverpool",
    "Luton Town": "Luton",
    "Manchester City": "Man City",
    "Manchester City FC": "Man City",
    "Manchester United": "Man United",
    "Manchester United FC": "Man United",
    "Man Utd": "Man United",
    "Manchester Utd": "Man United",
    "Newcastle United": "Newcastle",
    "Newcastle United FC": "Newcastle",
    "Norwich City": "Norwich",
    "Nottingham Forest": "Nott'm Forest",
    "Nottingham Forest FC": "Nott'm Forest",
    "Nottm Forest": "Nott'm Forest",
    "Sheffield Utd": "Sheffield United",
    "Sheffield United FC": "Sheffield United",
    "Southampton FC": "Southampton",
    "Stoke City": "Stoke",
    "Sunderland AFC": "Sunderland",
    "Swansea City": "Swansea",
    "Tottenham Hotspur": "Tottenham",
    "Tottenham Hotspur FC": "Tottenham",
    "Spurs": "Tottenham",
    "West Bromwich Albion": "West Brom",
    "West Ham United": "West Ham",
    "West Ham United FC": "West Ham",
    "Wolverhampton Wanderers": "Wolves",
    "Wolverhampton Wanderers FC": "Wolves",
    "Wolverhampton": "Wolves",
    # 1. Bundesliga (de.1)
    "FC Bayern Munich": "Bayern Munich",
    "FC Bayern München": "Bayern Munich",
    "Bayern München": "Bayern Munich",
    "Bayern Munchen": "Bayern Munich",
    "FC Bayern Munchen": "Bayern Munich",
    "Borussia Dortmund": "Dortmund",
    "BV Borussia 09 Dortmund": "Dortmund",
    "Bayer Leverkusen": "Leverkusen",
    "Bayer 04 Leverkusen": "Leverkusen",
    "Borussia Monchengladbach": "M'gladbach",
    "Borussia Mönchengladbach": "M'gladbach",
    "Borussia M'gladbach": "M'gladbach",
    "Monchengladbach": "M'gladbach",
    "Eintracht Frankfurt": "Ein Frankfurt",
    "1. FC Koln": "FC Koln",
    "1. FC Köln": "FC Koln",
    "FC Köln": "FC Koln",
    "Cologne": "FC Koln",
    "Mainz 05": "Mainz",
    "1. FSV Mainz 05": "Mainz",
    "TSG Hoffenheim": "Hoffenheim",
    "TSG 1899 Hoffenheim": "Hoffenheim",
    "VfB Stuttgart": "Stuttgart",
    "VfL Wolfsburg": "Wolfsburg",
    "VfL Bochum": "Bochum",
    "VfL Bochum 1848": "Bochum",
    "SC Freiburg": "Freiburg",
    "FC Augsburg": "Augsburg",
    "Hertha BSC": "Hertha",
    "Hertha Berlin": "Hertha",
    "Arminia Bielefeld": "Bielefeld",
    "SV Darmstadt 98": "Darmstadt",
    "1. FC Heidenheim": "Heidenheim",
    "1. FC Heidenheim 1846": "Heidenheim",
    "1. FC Union Berlin": "Union Berlin",
    "FC St. Pauli": "St Pauli",
    "FC St. Pauli 1910": "St Pauli",
    "Hamburger SV": "Hamburg",
    "Hannover 96": "Hannover",
    "Holstein Kiel": "Holstein Kiel",
    "SV Werder Bremen": "Werder Bremen",
    "FC Schalke 04": "Schalke 04",
    "Schalke": "Schalke 04",
    "RB Leipzig": "RB Leipzig",
    "RasenBallsport Leipzig": "RB Leipzig",
    # Ligue 1 (fr.1)
    "Paris Saint-Germain": "Paris SG",
    "Paris Saint-Germain FC": "Paris SG",
    "Paris Saint Germain": "Paris SG",
    "PSG": "Paris SG",
    "Olympique Lyonnais": "Lyon",
    "Olympique Marseille": "Marseille",
    "Olympique de Marseille": "Marseille",
    "AS Monaco": "Monaco",
    "AS Monaco FC": "Monaco",
    "AS Saint-Etienne": "St Etienne",
    "AS Saint-Étienne": "St Etienne",
    "Saint-Etienne": "St Etienne",
    "Saint-Étienne": "St Etienne",
    "Stade Rennais": "Rennes",
    "Stade Rennais FC 1901": "Rennes",
    "Stade de Reims": "Reims",
    "Stade Brestois 29": "Brest",
    "RC Lens": "Lens",
    "Racing Club de Lens": "Lens",
    "LOSC Lille": "Lille",
    "Lille OSC": "Lille",
    "OGC Nice": "Nice",
    "FC Nantes": "Nantes",
    "Montpellier HSC": "Montpellier",
    "RC Strasbourg": "Strasbourg",
    "RC Strasbourg Alsace": "Strasbourg",
    "Strasbourg Alsace": "Strasbourg",
    "Toulouse FC": "Toulouse",
    "FC Lorient": "Lorient",
    "FC Metz": "Metz",
    "Clermont Foot": "Clermont",
    "AJ Auxerre": "Auxerre",
    "Angers SCO": "Angers",
    "Le Havre AC": "Le Havre",
    "Paris FC": "Paris FC",
    # Serie A (it.1)
    "Internazionale": "Inter",
    "Inter Milan": "Inter",
    "FC Internazionale": "Inter",
    "FC Internazionale Milano": "Inter",
    "AC Milan": "Milan",
    "AS Roma": "Roma",
    "SSC Napoli": "Napoli",
    "SS Lazio": "Lazio",
    "Juventus FC": "Juventus",
    "Atalanta BC": "Atalanta",
    "ACF Fiorentina": "Fiorentina",
    "Hellas Verona": "Verona",
    "Hellas Verona FC": "Verona",
    "Parma Calcio 1913": "Parma",
    "US Salernitana 1919": "Salernitana",
    "US Sassuolo": "Sassuolo",
    "US Sassuolo Calcio": "Sassuolo",
    "Udinese Calcio": "Udinese",
    "Torino FC": "Torino",
    "Genoa CFC": "Genoa",
    "Cagliari Calcio": "Cagliari",
    "Empoli FC": "Empoli",
    "US Lecce": "Lecce",
    "AC Monza": "Monza",
    "Frosinone Calcio": "Frosinone",
    "Spezia Calcio": "Spezia",
    "UC Sampdoria": "Sampdoria",
    "US Cremonese": "Cremonese",
    "Venezia FC": "Venezia",
    "Como 1907": "Como",
    "Pisa SC": "Pisa",
    "Bologna FC": "Bologna",
    "Bologna FC 1909": "Bologna",
    # La Liga (es.1)
    "Real Madrid CF": "Real Madrid",
    "Atletico Madrid": "Ath Madrid",
    "Atlético Madrid": "Ath Madrid",
    "Club Atletico de Madrid": "Ath Madrid",
    "Club Atlético de Madrid": "Ath Madrid",
    "Athletic Bilbao": "Ath Bilbao",
    "Athletic Club": "Ath Bilbao",
    "FC Barcelona": "Barcelona",
    "Real Betis": "Betis",
    "Real Betis Balompié": "Betis",
    "Real Sociedad": "Sociedad",
    "Real Sociedad de Fútbol": "Sociedad",
    "RC Celta": "Celta",
    "RC Celta de Vigo": "Celta",
    "Celta Vigo": "Celta",
    "RCD Espanyol": "Espanol",
    "RCD Espanyol de Barcelona": "Espanol",
    "Espanyol": "Espanol",
    "Rayo Vallecano": "Vallecano",
    "Rayo Vallecano de Madrid": "Vallecano",
    "Deportivo Alaves": "Alaves",
    "Deportivo Alavés": "Alaves",
    "Alavés": "Alaves",
    "Real Valladolid": "Valladolid",
    "Real Valladolid CF": "Valladolid",
    "Real Mallorca": "Mallorca",
    "RCD Mallorca": "Mallorca",
    "Real Oviedo": "Oviedo",
    "UD Las Palmas": "Las Palmas",
    "UD Almeria": "Almeria",
    "CD Leganes": "Leganes",
    "CD Leganés": "Leganes",
    "CA Osasuna": "Osasuna",
    "Villarreal CF": "Villarreal",
    "Valencia CF": "Valencia",
    "Sevilla FC": "Sevilla",
    "Getafe CF": "Getafe",
    "Girona FC": "Girona",
    "Granada CF": "Granada",
    "Cadiz CF": "Cadiz",
    "Cádiz CF": "Cadiz",
    "Elche CF": "Elche",
    "Levante UD": "Levante",
}

_LOWER_TEAM_MAP: dict[str, str] = {k.lower(): v for k, v in DEFAULT_TEAM_MAP.items()}


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


_ASCII_TEAM_MAP: dict[str, str] = {
    _strip_accents(k).lower(): v for k, v in DEFAULT_TEAM_MAP.items()
}


def canonicalize_team_name(
    name: str,
    known_teams: Iterable[str] | None = None,
) -> str:
    """Normalize club spellings across ESPN, OpenFootball, and StatsBomb into canonical keys."""
    clean = " ".join(str(name or "").strip().split())
    if not clean:
        return ""
    mapped = (
        DEFAULT_TEAM_MAP.get(clean)
        or _LOWER_TEAM_MAP.get(clean.lower())
        or _ASCII_TEAM_MAP.get(_strip_accents(clean).lower())
        or clean
    )
    if known_teams is None:
        return mapped

    known_list = list(known_teams)
    if mapped in known_list:
        return mapped
    lower_known = {k.lower(): k for k in known_list}
    if mapped.lower() in lower_known:
        return lower_known[mapped.lower()]
    if clean.lower() in lower_known:
        return lower_known[clean.lower()]
    ascii_known = {_strip_accents(k).lower(): k for k in known_list}
    mapped_ascii = _strip_accents(mapped).lower()
    if mapped_ascii in ascii_known:
        return ascii_known[mapped_ascii]

    # Mild suffix-stripped fallback (e.g. "FC ", " CF", " AFC")
    stripped = (
        mapped_ascii.replace(" fc", "")
        .replace("fc ", "")
        .replace(" cf", "")
        .replace(" afc", "")
        .strip()
    )
    if stripped in ascii_known:
        return ascii_known[stripped]

    close = difflib.get_close_matches(mapped, known_list, n=1, cutoff=0.82)
    return close[0] if close else mapped


def _parse_iso_date(raw: str | date | datetime) -> date:
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    txt = str(raw).strip()[:10]
    try:
        return date.fromisoformat(txt)
    except ValueError:
        return date(2026, 1, 1)


@dataclass(frozen=True)
class PoissonGLMLeagueModel:
    """Fitted time-decayed L2 Poisson GLM strength ratings for a single league."""

    league_code: str
    intercept: float
    home_advantage: float
    attack: dict[str, float]
    defense: dict[str, float]
    n_matches: int
    half_life_days: float
    alpha: float
    ref_date: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "league_code": self.league_code,
            "intercept": round(self.intercept, 6),
            "home_advantage": round(self.home_advantage, 6),
            "attack": {k: round(v, 5) for k, v in self.attack.items()},
            "defense": {k: round(v, 5) for k, v in self.defense.items()},
            "n_matches": self.n_matches,
            "half_life_days": self.half_life_days,
            "alpha": self.alpha,
            "ref_date": self.ref_date,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PoissonGLMLeagueModel:
        return cls(
            league_code=str(data["league_code"]),
            intercept=float(data["intercept"]),
            home_advantage=float(data["home_advantage"]),
            attack={str(k): float(v) for k, v in (data.get("attack") or {}).items()},
            defense={str(k): float(v) for k, v in (data.get("defense") or {}).items()},
            n_matches=int(data.get("n_matches", 0)),
            half_life_days=float(data.get("half_life_days", 365.0)),
            alpha=float(data.get("alpha", 0.03)),
            ref_date=str(data.get("ref_date", "")),
        )


def fit_poisson_glm_league_model(
    matches: Sequence[tuple[str | date | datetime, str, str, int, int]],
    league_code: str = "generic",
    ref_date: str | date | datetime | None = None,
    half_life_days: float = 365.0,
    alpha: float = 0.03,
) -> PoissonGLMLeagueModel | None:
    """
    Fit an L2-regularized Time-Decayed Poisson GLM using L-BFGS-B:
      log(lambda_H) = b + att[H] + dfn[A] + ha
      log(lambda_A) = b + att[A] + dfn[H]

    High `att` = stronger attack; high `dfn` = concedes more goals.
    Matches the exact objective of sklearn.linear_model.PoissonRegressor(alpha=alpha)
    with zero scikit-learn dependency.
    """
    if len(matches) < 20:
        return None

    parsed: list[tuple[date, str, str, float, float]] = []
    teams_set: set[str] = set()
    for m_date, h_raw, a_raw, gh, ga in matches:
        ht = canonicalize_team_name(h_raw)
        at = canonicalize_team_name(a_raw)
        if not ht or not at or ht == at:
            continue
        dt = _parse_iso_date(m_date)
        parsed.append((dt, ht, at, float(max(0, int(gh))), float(max(0, int(ga)))))
        teams_set.add(ht)
        teams_set.add(at)

    if len(parsed) < 20 or len(teams_set) < 4:
        return None

    teams = sorted(teams_set)
    idx_map = {t: i for i, t in enumerate(teams)}
    n_teams = len(teams)
    n_matches = len(parsed)

    ref_dt = _parse_iso_date(ref_date) if ref_date is not None else max(r[0] for r in parsed)
    hl = max(30.0, float(half_life_days))
    reg_alpha = max(1e-5, float(alpha))

    hi = np.array([idx_map[r[1]] for r in parsed], dtype=np.int64)
    ai = np.array([idx_map[r[2]] for r in parsed], dtype=np.int64)
    y_h = np.array([r[3] for r in parsed], dtype=np.float64)
    y_a = np.array([r[4] for r in parsed], dtype=np.float64)
    ages = np.array([max(0, (ref_dt - r[0]).days) for r in parsed], dtype=np.float64)
    w = np.power(0.5, ages / hl)
    w_sum_2 = float(2.0 * np.sum(w))
    if w_sum_2 <= 0.0:
        return None

    # Parameter vector theta = [att(n_teams), dfn(n_teams), ha, b]
    mean_goals = max(0.3, float(np.sum(w * (y_h + y_a)) / w_sum_2))
    theta0 = np.zeros(2 * n_teams + 2, dtype=np.float64)
    theta0[2 * n_teams] = 0.20  # home advantage init
    theta0[2 * n_teams + 1] = math.log(mean_goals)

    def _loss_and_grad(theta: np.ndarray) -> tuple[float, np.ndarray]:
        att = theta[:n_teams]
        dfn = theta[n_teams : 2 * n_teams]
        ha = theta[2 * n_teams]
        b = theta[2 * n_teams + 1]

        eta_h = np.clip(b + att[hi] + dfn[ai] + ha, -4.0, 4.0)
        eta_a = np.clip(b + att[ai] + dfn[hi], -4.0, 4.0)
        lam_h = np.exp(eta_h)
        lam_a = np.exp(eta_a)

        # Weighted Poisson negative log-likelihood / (2 * sum(w)) + 0.5 * alpha * ||coef||^2
        nll = float(np.sum(w * ((lam_h - y_h * eta_h) + (lam_a - y_a * eta_a))) / w_sum_2)
        reg = 0.5 * reg_alpha * float(np.dot(att, att) + np.dot(dfn, dfn) + ha * ha)
        loss = nll + reg

        dh = (w * (lam_h - y_h)) / w_sum_2
        da = (w * (lam_a - y_a)) / w_sum_2

        grad = np.zeros_like(theta)
        grad[:n_teams] = (
            np.bincount(hi, weights=dh, minlength=n_teams)
            + np.bincount(ai, weights=da, minlength=n_teams)
            + reg_alpha * att
        )
        grad[n_teams : 2 * n_teams] = (
            np.bincount(ai, weights=dh, minlength=n_teams)
            + np.bincount(hi, weights=da, minlength=n_teams)
            + reg_alpha * dfn
        )
        grad[2 * n_teams] = float(np.sum(dh)) + reg_alpha * ha
        grad[2 * n_teams + 1] = float(np.sum(dh) + np.sum(da))
        return loss, grad

    res = minimize(_loss_and_grad, theta0, method="L-BFGS-B", jac=True, options={"maxiter": 400})
    sol = res.x
    att_sol = sol[:n_teams]
    dfn_sol = sol[n_teams : 2 * n_teams]
    ha_sol = float(sol[2 * n_teams])
    b_sol = float(sol[2 * n_teams + 1])

    # Center att & dfn around 0 and fold mean offset into intercept for clean interpretability
    att_mean = float(np.mean(att_sol))
    dfn_mean = float(np.mean(dfn_sol))
    att_centered = att_sol - att_mean
    dfn_centered = dfn_sol - dfn_mean
    b_centered = b_sol + att_mean + dfn_mean

    return PoissonGLMLeagueModel(
        league_code=league_code,
        intercept=b_centered,
        home_advantage=ha_sol,
        attack={t: float(att_centered[i]) for i, t in enumerate(teams)},
        defense={t: float(dfn_centered[i]) for i, t in enumerate(teams)},
        n_matches=n_matches,
        half_life_days=hl,
        alpha=reg_alpha,
        ref_date=ref_dt.isoformat(),
    )


def predict_poisson_glm_lambdas(
    model: PoissonGLMLeagueModel,
    home_team: str,
    away_team: str,
    unknown_prior: tuple[float, float] = (0.0, 0.0),
) -> tuple[float, float] | None:
    """Predict strength-of-schedule calibrated (lambda_home, lambda_away) within a league model."""
    h_key = canonicalize_team_name(home_team, known_teams=model.attack.keys())
    a_key = canonicalize_team_name(away_team, known_teams=model.attack.keys())
    if h_key not in model.attack or a_key not in model.attack:
        return None
    att_h = model.attack.get(h_key, unknown_prior[0])
    dfn_h = model.defense.get(h_key, unknown_prior[1])
    att_a = model.attack.get(a_key, unknown_prior[0])
    dfn_a = model.defense.get(a_key, unknown_prior[1])

    lam_h = math.exp(model.intercept + att_h + dfn_a + model.home_advantage)
    lam_a = math.exp(model.intercept + att_a + dfn_h)
    return (
        round(max(0.25, min(4.20, lam_h)), 2),
        round(max(0.25, min(4.20, lam_a)), 2),
    )


def predict_cross_league_glm_lambdas(
    home_model: PoissonGLMLeagueModel,
    away_model: PoissonGLMLeagueModel,
    home_team: str,
    away_team: str,
) -> tuple[float, float] | None:
    """Predict calibrated (lambda_home, lambda_away) across two Big-5 leagues (e.g. UCL fixtures)."""
    h_key = canonicalize_team_name(home_team, known_teams=home_model.attack.keys())
    a_key = canonicalize_team_name(away_team, known_teams=away_model.attack.keys())
    if h_key not in home_model.attack or a_key not in away_model.attack:
        return None
    if home_model.league_code == away_model.league_code:
        return predict_poisson_glm_lambdas(home_model, h_key, a_key)

    b_avg = 0.5 * (home_model.intercept + away_model.intercept)
    ha_avg = 0.5 * (home_model.home_advantage + away_model.home_advantage)
    lam_h = math.exp(b_avg + home_model.attack[h_key] + away_model.defense[a_key] + ha_avg)
    lam_a = math.exp(b_avg + away_model.attack[a_key] + home_model.defense[h_key])
    return (
        round(max(0.25, min(4.20, lam_h)), 2),
        round(max(0.25, min(4.20, lam_a)), 2),
    )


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
