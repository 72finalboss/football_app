"""Canonical club-name mapping across ESPN, OpenFootball and StatsBomb spellings, and the cluster-robust paired
log-loss test (grouped by match) used by the backtests. (The team-strength models live in `club_ratings.py` and
`international_ratings.py`.)"""

from __future__ import annotations

import difflib
import math
import unicodedata
from collections.abc import Iterable, Sequence
from typing import Any

import numpy as np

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
