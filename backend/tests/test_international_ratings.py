"""Leak-free national-team priors: Elo x neutral-aware time-decayed Poisson GLM + ESPN/StatsBomb integration."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import numpy as np
import pytest

from app.engine.competitions import is_major_finals_competition, is_national_team_competition
from app.engine.international_ratings import (
    InternationalPriorConfig,
    InternationalRatingsIndex,
    InternationalResult,
    elo_k_factor,
    fit_elo_lambda_coefs,
    parse_international_results_csv,
)
from app.schemas.match_schema import TeamSeasonStatsInput
from app.services.live_feed.espn import parse_espn_summary_payload
from app.services.prematch_prior import PreMatchPrior, TeamRef

# Latent attack strengths of a synthetic federation (log-goal scale)
_STRENGTH = {
    "Spain": 0.65,
    "Ivory Coast": 0.35,
    "Turkey": 0.20,
    "South Korea": 0.10,
    "Cape Verde": -0.05,
    "Nigeria": 0.15,
    "Niger": -0.35,
    "San Marino": -1.10,
}


def _synthetic_results(seed: int = 7, start: date = date(2019, 1, 5), rounds: int = 14) -> list[InternationalResult]:
    rng = np.random.default_rng(seed)
    teams = list(_STRENGTH)
    out: list[InternationalResult] = []
    d = start
    for rnd in range(rounds):
        for i, h in enumerate(teams):
            for a in teams[i + 1 :]:
                home, away = (h, a) if (rnd + i) % 2 == 0 else (a, h)
                neutral = (rnd % 3) == 2
                hm = 0.0 if neutral else 0.25
                lam_h = math.exp(0.15 + _STRENGTH[home] - 0.6 * _STRENGTH[away] + hm)
                lam_a = math.exp(0.15 + _STRENGTH[away] - 0.6 * _STRENGTH[home] - 0.1 * (not neutral))
                tour = "Friendly" if rnd % 4 == 0 else "FIFA World Cup qualification"
                out.append(
                    InternationalResult(d, home, away, int(rng.poisson(lam_h)), int(rng.poisson(lam_a)), tour, neutral)
                )
                d += timedelta(days=3)
    return out


@pytest.fixture(scope="module")
def index() -> InternationalRatingsIndex:
    return InternationalRatingsIndex(_synthetic_results())


def test_csv_parser_skips_unplayed_and_reads_neutral_flag() -> None:
    text = (
        "date,home_team,away_team,home_score,away_score,tournament,city,country,neutral\n"
        "2024-06-14,Germany,Scotland,5,1,UEFA Euro,Munich,Germany,FALSE\n"
        "2024-06-15,Spain,Croatia,3,0,UEFA Euro,Berlin,Germany,TRUE\n"
        "2030-06-01,Spain,Brazil,NA,NA,FIFA World Cup,Madrid,Spain,FALSE\n"
    )
    rows = parse_international_results_csv(text)
    assert len(rows) == 2
    assert rows[0].home == "Germany" and rows[0].home_score == 5 and rows[0].neutral is False
    assert rows[1].neutral is True and rows[1].tournament == "UEFA Euro"
    assert elo_k_factor("FIFA World Cup") == 60.0 and elo_k_factor("UEFA Euro") == 50.0
    assert elo_k_factor("UEFA Nations League") == 40.0 and elo_k_factor("Friendly") == 20.0


def test_alias_resolution_is_exact_not_fuzzy(index: InternationalRatingsIndex) -> None:
    assert index.resolve("Côte d'Ivoire") == "Ivory Coast"
    assert index.resolve("Cote D’Ivoire") == "Ivory Coast"
    assert index.resolve("Türkiye") == "Turkey"
    assert index.resolve("Cape Verde Islands") == "Cape Verde"
    assert index.resolve("Korea Republic") == "South Korea"
    assert index.resolve("spain") == "Spain"
    assert index.resolve("Niger") == "Niger"  # never confused with Nigeria
    assert index.resolve("Nigeria") == "Nigeria"
    assert index.resolve("Real Madrid") is None


def test_strength_ordering_and_neutral_venue_symmetry(index: InternationalRatingsIndex) -> None:
    as_of = date(2022, 6, 1)
    strong = index.predict_lambdas("Spain", "San Marino", as_of, host=None)
    assert strong is not None
    assert strong[0] > 2.0 * strong[1]

    fwd = index.predict_lambdas("Turkey", "Nigeria", as_of, host=None)
    rev = index.predict_lambdas("Nigeria", "Turkey", as_of, host=None)
    assert fwd is not None and rev is not None
    assert fwd[0] == pytest.approx(rev[1], rel=1e-9) and fwd[1] == pytest.approx(rev[0], rel=1e-9)

    home = index.predict_lambdas("Turkey", "Nigeria", as_of, host="home")
    away_host = index.predict_lambdas("Turkey", "Nigeria", as_of, host="away")
    assert home is not None and away_host is not None
    assert home[0] > fwd[0]  # home advantage only when actually at home
    assert away_host[1] > fwd[1]  # listed away side hosting gets the boost
    assert index.predict_lambdas("Spain", "Atlantis FC", as_of) is None


def test_ratings_use_only_results_strictly_before_cutoff() -> None:
    base = _synthetic_results()
    as_of = date(2021, 3, 1)
    before = InternationalRatingsIndex(base).predict_lambdas("Spain", "Turkey", as_of, host=None)
    # Append a freak 0-9 Spain loss ON the cutoff date and later: must not move the as-of prediction
    poisoned = base + [
        InternationalResult(as_of, "Spain", "Turkey", 0, 9, "FIFA World Cup", True),
        InternationalResult(as_of + timedelta(days=5), "Spain", "Turkey", 0, 9, "FIFA World Cup", True),
    ]
    after = InternationalRatingsIndex(poisoned).predict_lambdas("Spain", "Turkey", as_of, host=None)
    assert before is not None and after is not None
    assert before == pytest.approx(after, rel=1e-6)
    later = InternationalRatingsIndex(poisoned).predict_lambdas("Spain", "Turkey", as_of + timedelta(days=10), host=None)
    assert later is not None and later[1] > after[1]


def test_fixture_context_cutoff_guards_against_feed_date_skew(index: InternationalRatingsIndex) -> None:
    row = next(r for r in index.results if not r.neutral and r.match_date > date(2021, 1, 1))
    # A feed dating the same fixture one day LATER (UTC vs local) must still exclude the fixture itself
    cutoff, venue = index.fixture_context(row.home, row.away, row.match_date + timedelta(days=1))
    assert cutoff == row.match_date
    assert venue == "home"
    cutoff_r, venue_r = index.fixture_context(row.away, row.home, row.match_date)
    assert cutoff_r == row.match_date and venue_r == "away"
    _, unknown = index.fixture_context("Spain", "San Marino", date(2035, 1, 1))
    assert unknown == "unknown"


def test_elo_link_fit_and_calibrated_config_roundtrip(
    index: InternationalRatingsIndex, fitted_block: Callable[..., Any]
) -> None:
    coefs = fit_elo_lambda_coefs(index, "2019-01-01", "2023-01-01")
    assert len(coefs) == 6
    assert coefs[1] > 0.2  # higher Elo gap -> more home goals, fewer away goals
    cfg = InternationalPriorConfig.from_fitted(
        fitted_block("international_prior", {"glm": {"half_life_days": 700}, "elo": {"lambda_coefs": list(coefs)}, "blend_w_glm": 0.4})
    )
    assert cfg.glm_half_life_days == 700.0 and cfg.blend_w_glm == 0.4 and cfg.elo_lambda_coefs == coefs
    unset = {"elo": {"k_base": None, "k_importance_power": None, "margin_power": None}, "min_matches": None}
    old_fit = InternationalPriorConfig.from_fitted(fitted_block("international_prior", unset))
    base = InternationalPriorConfig()
    assert (old_fit.elo_k_base, old_fit.elo_k_importance_power, old_fit.elo_margin_power, old_fit.min_matches) == (
        base.elo_k_base, base.elo_k_importance_power, base.elo_margin_power, base.min_matches
    )


def test_espn_slug_gate_excludes_clubs_women_and_youth() -> None:
    for slug in ("uefa.nations", "fifa.worldq.uefa", "fifa.friendly", "fifa.world", "uefa.euro", "conmebol.america"):
        assert is_national_team_competition(slug), slug
    for slug in ("eng.1", "uefa.champions", "uefa.europa", "uefa.europa.conf", "fifa.cwc", "fifa.wwc", "uefa.weuro",
                 "uefa.euro.u21", "", None):
        assert not is_national_team_competition(slug), slug  # the Europa League shares the "uefa.euro" prefix
    assert is_national_team_competition("uefa.euroq")  # Euro qualifiers
    assert is_major_finals_competition("uefa.euro") and not is_major_finals_competition("uefa.nations")


def test_prior_prefers_national_ratings_only_when_loaded(index: InternationalRatingsIndex) -> None:
    standings = {
        "1": TeamSeasonStatsInput(matches_played=2, goals_for=2, goals_against=2),
        "2": TeamSeasonStatsInput(matches_played=2, goals_for=2, goals_against=2),
    }
    spain, san_marino = TeamRef("Spain", feed_id="1"), TeamRef("San Marino", feed_id="2")
    without = asyncio.run(PreMatchPrior.offline().resolve("uefa.nations", spain, san_marino, standings=standings))
    assert without.source == "standings" and without.lambda_home < 2.0  # the table cannot see the gulf in quality

    prior = PreMatchPrior.with_indexes(intl=index)
    with_intl = asyncio.run(
        prior.resolve("uefa.nations", spain, san_marino, "2022-06-01", neutral=False, standings=standings)
    )
    assert with_intl.source == "intl_elo_glm" and with_intl.lambda_home > 2.0 * with_intl.lambda_away
    assert with_intl.results_through == index.results_through("2022-06-01") and with_intl.cup_results_through is None
    assert with_intl.results_through is not None and with_intl.results_through < date(2022, 6, 1)
    # club competitions never consult national-team ratings
    club = asyncio.run(prior.resolve("eng.1", spain, san_marino, standings=standings))
    assert club == without

    summary = {
        "header": {
            "league": {"slug": "uefa.nations", "name": "UEFA Nations League"},
            "competitions": [
                {
                    "date": "2022-06-01T18:45Z",
                    "neutralSite": False,
                    "status": {"displayClock": "0'", "type": {"state": "pre"}},
                    "competitors": [
                        {"id": "164", "homeAway": "home", "score": "0", "team": {"id": "164", "displayName": "Spain", "abbreviation": "ESP"}},
                        {"id": "999", "homeAway": "away", "score": "0", "team": {"id": "999", "displayName": "San Marino", "abbreviation": "SMR"}},
                    ],
                }
            ],
        }
    }
    ext = asyncio.run(parse_espn_summary_payload("901", summary, {}, prior))
    assert ext is not None
    assert (ext.lambda_home_pre, ext.lambda_away_pre) == with_intl.lambdas
