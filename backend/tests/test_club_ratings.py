"""Leak-free club priors: football-data parsing, strict pre-kickoff cutoffs, name resolution, fallbacks."""

from __future__ import annotations

import asyncio
import math
from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pytest

from app.engine.club_ratings import (
    ClubPriorConfig,
    ClubRatingsIndex,
    ClubResult,
    SeasonFallbackConfig,
    learn_aliases_from_fixtures,
    parse_football_data_csv,
    season_walkforward_lambdas,
    season_walkforward_lambdas_series,
    team_id,
)
from app.schemas.match_schema import TeamSeasonStatsInput
from app.services import club_ratings_service as crs
from app.services.external_feed_adapter import _resolve_team_lambdas, fallback_prior_lambdas
from app.services.statsbomb_ingestor import resolve_statsbomb_prematch_priors


def _league(start: date, seasons: int = 3, seed: int = 3) -> list[ClubResult]:
    """Double round-robin E0 seasons: 'Alpha' is far stronger than 'Delta'; plus an E1 season for 'Eta'."""
    rng = np.random.default_rng(seed)
    strength = {"Alpha": 0.55, "Beta": 0.15, "Gamma": -0.1, "Delta": -0.5}
    rows: list[ClubResult] = []
    d = start
    for _ in range(seasons):
        for h in strength:
            for a in strength:
                if h == a:
                    continue
                lh = np.exp(0.3 + strength[h] - strength[a])
                la = np.exp(0.05 + strength[a] - strength[h])
                rows.append(ClubResult(d, team_id("E0", h), team_id("E0", a), int(rng.poisson(lh)), int(rng.poisson(la)), "E0"))
                d += timedelta(days=7)
    for k in range(12):
        rows.append(ClubResult(start + timedelta(days=7 * k), team_id("E1", "Eta"), team_id("E1", "Theta"), 1, 1, "E1"))
    return rows


@pytest.fixture(scope="module")
def index() -> ClubRatingsIndex:
    return ClubRatingsIndex(_league(date(2020, 8, 1)), config=ClubPriorConfig(glm_l2_tau=1.0))


def test_parser_reads_both_football_data_formats_and_skips_unplayed() -> None:
    main = "﻿Div,Date,HomeTeam,AwayTeam,FTHG,FTAG\nE0,09/08/97,Barnsley,West Ham,1,2\nE0,10/08/97,Arsenal,Leeds,,\n"
    rows = parse_football_data_csv(main, "E0")
    assert rows == [ClubResult(date(1997, 8, 9), "ENG/Barnsley", "ENG/West Ham", 1, 2, "E0")]
    new = "Country,League,Season,Date,Time,Home,Away,HG,AG,Res\nUSA,MLS,2012,10/03/2012,23:00,Colorado Rapids,Columbus Crew,2,0,H\n"
    assert parse_football_data_csv(new, "USA")[0] == ClubResult(date(2012, 3, 10), "USA/Colorado Rapids", "USA/Columbus Crew", 2, 0, "USA")


def test_strength_ordering_and_home_advantage(index: ClubRatingsIndex) -> None:
    on = date(2023, 7, 1)
    strong_home = index.predict_lambdas("Alpha", "Delta", on)
    weak_home = index.predict_lambdas("Delta", "Alpha", on)
    assert strong_home is not None and weak_home is not None
    assert strong_home[0] > strong_home[1] and weak_home[1] > weak_home[0]
    neutral = index.predict_lambdas("Alpha", "Delta", on, neutral=True)
    assert neutral is not None and neutral[0] < strong_home[0]


def test_prior_uses_only_results_strictly_before_kickoff() -> None:
    base = _league(date(2020, 8, 1))
    cut = date(2022, 3, 5)
    poison = [
        ClubResult(cut + timedelta(days=k), team_id("E0", "Delta"), team_id("E0", "Alpha"), 9, 0, "E0") for k in range(0, 60, 7)
    ]
    clean = ClubRatingsIndex(base).predict_lambdas("Alpha", "Delta", cut)
    poisoned = ClubRatingsIndex(base + poison).predict_lambdas("Alpha", "Delta", cut)
    assert clean is not None and clean == poisoned


def test_feed_date_skew_cannot_leak_the_fixture_into_its_own_prior() -> None:
    base = _league(date(2020, 8, 1))
    # the dataset dates this fixture one day EARLIER than the requesting feed (midnight kick-off)
    match = ClubResult(date(2022, 3, 4), team_id("E0", "Delta"), team_id("E0", "Alpha"), 9, 0, "E0")
    without = ClubRatingsIndex(base).predict_lambdas("Delta", "Alpha", date(2022, 3, 4))
    with_match = ClubRatingsIndex(base + [match]).predict_lambdas("Delta", "Alpha", date(2022, 3, 5))
    assert without == with_match


def test_snapped_refits_never_use_data_after_the_cutoff(index: ClubRatingsIndex) -> None:
    weekly = index.with_config(replace(index.config, glm_refit_step_days=7))
    for d in (date(2022, 3, 1), date(2022, 3, 4), date(2022, 3, 7)):
        assert weekly.glm_before(d).fitted_through <= d.toordinal()


def test_name_resolution_aliases_affixes_and_country_filter() -> None:
    rows = _league(date(2020, 8, 1)) + [
        ClubResult(date(2021, 1, 1), team_id("P1", "Porto"), team_id("P1", "Benfica"), 1, 0, "P1"),
        ClubResult(date(2021, 1, 2), team_id("B1", "Club Brugge"), team_id("B1", "Gent"), 1, 0, "B1"),
        ClubResult(date(2021, 1, 3), team_id("SP2", "Gent"), team_id("SP2", "Porto B"), 0, 0, "SP2"),
    ]
    idx = ClubRatingsIndex(rows, aliases={"Alpha Football Club Supreme": "ENG/Alpha"})
    assert idx.resolve("FC Porto") == "POR/Porto"
    assert idx.resolve("Alpha Football Club Supreme") == "ENG/Alpha"
    assert idx.resolve("Gent") is None  # ambiguous across countries
    assert idx.resolve("Gent", country="BEL") == "BEL/Gent"
    assert idx.resolve("Unknown United") is None


def test_alias_learning_by_fixture_matching(index: ClubRatingsIndex) -> None:
    fixtures = []
    for r in index.results:
        if r.division != "E0":
            continue
        ext = {"ENG/Alpha": "Alpha Athletic FC", "ENG/Delta": "Delta Rovers"}
        fixtures.append(
            (r.match_date + timedelta(days=1), ext.get(r.home, r.home), ext.get(r.away, r.away), r.home_score, r.away_score, "E0")
        )
    learned = learn_aliases_from_fixtures(index, fixtures)
    assert learned["Alpha Athletic FC"] == "ENG/Alpha" and learned["Delta Rovers"] == "ENG/Delta"


def test_season_fallback_ignores_same_day_and_later_results() -> None:
    d0 = date(2023, 8, 1)
    history = [(d0, "A", "B", 3, 0), (d0 + timedelta(days=7), "A", "C", 4, 0)]
    cfg = SeasonFallbackConfig(global_home_goals=1.5, global_away_goals=1.1, k_team=4.0, k_base=20.0)
    before_any = season_walkforward_lambdas(history, "A", "D", d0, cfg)
    after_one = season_walkforward_lambdas(history, "A", "D", d0 + timedelta(days=7), cfg)
    after_poison = season_walkforward_lambdas(history + [(d0 + timedelta(days=7), "D", "A", 9, 0)], "A", "D", d0 + timedelta(days=7), cfg)
    assert before_any == pytest.approx((1.5, 1.1))
    assert after_one[0] > before_any[0]
    assert after_one == after_poison
    series = season_walkforward_lambdas_series([(d0, "A", "B", 3, 0), (d0, "A", "C", 9, 0)], 1.5, 1.1, 4.0, 20.0)
    assert series[0] == series[1]  # same-day results never inform each other


def test_finished_espn_matches_never_use_standings(index: ClubRatingsIndex) -> None:
    standings = {
        "1": TeamSeasonStatsInput(matches_played=10, goals_for=30, goals_against=5),
        "2": TeamSeasonStatsInput(matches_played=10, goals_for=5, goals_against=30),
    }
    crs.set_club_ratings_index(None)
    try:
        upcoming = _resolve_team_lambdas(standings, "1", "Strong", "2", "Weak", league_slug="ksa.1")
        finished = _resolve_team_lambdas(standings, "1", "Strong", "2", "Weak", league_slug="ksa.1", completed=True)
        assert upcoming[0] > upcoming[1]
        assert finished == fallback_prior_lambdas("ksa.1")

        crs.set_club_ratings_index(index)
        club = _resolve_team_lambdas(
            standings, "1", "Delta", "2", "Alpha", league_slug="eng.1", match_date="2023-07-01", completed=True
        )
        assert club[1] > club[0]  # club ratings, not the (contradicting) standings or the flat fallback
    finally:
        crs.set_club_ratings_index(None)


def test_statsbomb_fallback_uses_only_earlier_fixtures_of_the_competition() -> None:
    def _m(mid: int, d: str, h: str, a: str, hs: int, as_: int) -> dict:
        return {
            "match_id": mid,
            "match_date": d,
            "home_team": {"home_team_name": h},
            "away_team": {"away_team_name": a},
            "home_score": hs,
            "away_score": as_,
        }

    earlier = [_m(1, "2019-01-05", "Reds", "Blues", 3, 0), _m(2, "2019-01-12", "Reds", "Greens", 2, 0)]
    later = [_m(9, "2019-02-02", "Blues", "Reds", 7, 0)]
    target = _m(5, "2019-01-19", "Reds", "Blues", 0, 6)
    # competition 37 (FA WSL) has no rating coverage -> walk-forward fallback
    a = asyncio.run(resolve_statsbomb_prematch_priors(5, 37, earlier + [target], "Reds", "Blues", "2019-01-19"))
    b = asyncio.run(resolve_statsbomb_prematch_priors(5, 37, earlier + [target] + later, "Reds", "Blues", "2019-01-19"))
    assert a == b and a[0] > a[1]


# ----------------------------------------------------------------------------------------------- European cups

_CUP_TXT = """= UEFA Europa League 2023/24

▪ Group A
  Thu Sep 21 2023
    21:00  Olympiakos Piraeus (GRE) v SC Freiburg (GER)        2-3 (1-2)
  Thu Dec 14
    18:45  SC Freiburg (GER)       v Olympiakos Piraeus (GRE)  5-0
▪ Group B
  Thu Sep 21
    18:45  Ajax Amsterdam (NED)    v Olympique de Marseille (FRA)  3-3 (1-2)
▪ Round of 16
  Thu Mar 7
    21:00  Arsenal FC (ENG)        v FC Porto (POR)           4-2 pen. 1-0 a.e.t. (1-0, 1-0)
           Atalanta BC (ITA)       v Sporting CP (POR)        2-1 a.e.t. (1-1)
           PSV (NED)               v Sevilla FC (ESP)         0-0 a.e.t. (0-0)
           Club Brugge KV (BEL)    v FK Bodø/Glimt (NOR)      3-0    [awarded]
▪ Final
  Wed May 22
    21:00  Atalanta BC (ITA)       v Bayer 04 Leverkusen (GER)  3-0 (2-0)
"""


def test_cup_txt_parser_dates_scores_and_neutral_finals() -> None:
    from app.engine.club_ratings import parse_openfootball_cup_txt

    fx = parse_openfootball_cup_txt(_CUP_TXT, "UEL", 2023)
    by_pair = {(f.home_name, f.away_name): f for f in fx}
    assert by_pair[("Olympiakos Piraeus", "SC Freiburg")].match_date == date(2023, 9, 21)
    assert by_pair[("SC Freiburg", "Olympiakos Piraeus")].match_date == date(2023, 12, 14)
    # Group B restarts in September: same season year, not the next one
    assert by_pair[("Ajax Amsterdam", "Olympique de Marseille")].match_date == date(2023, 9, 21)
    assert by_pair[("Arsenal FC", "FC Porto")].match_date == date(2024, 3, 7)
    # 90' scores: '(FT, HT)' after a.e.t.; a single bracket only when it equals the a.e.t. score
    assert (by_pair[("Arsenal FC", "FC Porto")].home_score, by_pair[("Arsenal FC", "FC Porto")].away_score) == (1, 0)
    assert ("Atalanta BC", "Sporting CP") not in by_pair  # '2-1 a.e.t. (1-1)': bracket may be half-time
    assert (by_pair[("PSV", "Sevilla FC")].home_score, by_pair[("PSV", "Sevilla FC")].away_score) == (0, 0)
    assert ("Club Brugge KV", "FK Bodø/Glimt") not in by_pair  # awarded results are not football
    final = by_pair[("Atalanta BC", "Bayer 04 Leverkusen")]
    assert final.neutral and final.match_date == date(2024, 5, 22) and not by_pair[("PSV", "Sevilla FC")].neutral
    assert {f.home_country for f in fx} >= {"GRE", "GER", "ENG", "ITA"}


def test_club_name_words_and_unique_top_flight_match() -> None:
    from app.engine.club_ratings import CupFixture, club_name_tokens, resolve_cup_fixtures

    assert club_name_tokens("FC Basel 1893") == {"basel"}
    assert club_name_tokens("Djurgårdens IF") == club_name_tokens("Djurgarden")
    assert club_name_tokens("FK Bodø/Glimt") == club_name_tokens("Bodo/Glimt")
    rows = [
        ClubResult(date(2022, 9, 1), team_id("I1", "Lazio"), team_id("I1", "Roma"), 1, 0, "I1"),
        ClubResult(date(2022, 9, 8), team_id("SWZ", "Basel"), team_id("SWZ", "Young Boys"), 1, 0, "SWZ"),
        ClubResult(date(2022, 9, 9), team_id("I2", "Lazio Primavera"), team_id("I2", "Bari"), 1, 0, "I2"),
    ]
    idx = ClubRatingsIndex(rows)
    cups = [
        CupFixture(date(2022, 10, 5), "FC Basel 1893", "SUI", "Lazio Roma", "ITA", 1, 1, "UECL", False),
        CupFixture(date(2022, 10, 12), "BSC Young Boys", "SUI", "AS Roma", "ITA", 0, 2, "UEL", False),
        CupFixture(date(2022, 10, 12), "Shakhtar Donetsk", "UKR", "AS Roma", "ITA", 0, 2, "UEL", False),
    ]
    res, stats = resolve_cup_fixtures(idx, cups)
    # 'Lazio Roma' fits both Lazio and Roma -> refused; country without league data -> dropped
    assert [(r.home, r.away) for r in res] == [("SUI/Young Boys", "ITA/Roma")]
    assert stats["unresolved_name"] == 1 and stats["uncovered_country"] == 1


def _two_country_world(seed: int = 4) -> tuple[list[ClubResult], list[ClubResult]]:
    """England (strong) and Austria (weak) with identical internal structure; cup games reveal the gap."""
    rng = np.random.default_rng(seed)
    within = {"A": 0.3, "B": 0.0, "C": -0.3}
    league_gap = {"E0": 0.35, "AUT": -0.35}
    dom: list[ClubResult] = []
    d = date(2019, 8, 3)
    for _season in range(3):
        for div in ("E0", "AUT"):
            for h in within:
                for a in within:
                    if h != a:
                        lh, la = math.exp(0.3 + within[h] - within[a]), math.exp(0.05 + within[a] - within[h])
                        for _rep in range(3):
                            dom.append(ClubResult(d, team_id(div, h), team_id(div, a), int(rng.poisson(lh)), int(rng.poisson(la)), div))
                            d += timedelta(days=2)
    cups: list[ClubResult] = []
    c = date(2019, 9, 18)
    for k in range(120):
        e, a = team_id("E0", "ABC"[k % 3]), team_id("AUT", "ABC"[(k // 3) % 3])
        h_side, a_side = (e, a) if k % 2 == 0 else (a, e)
        gap = league_gap["E0"] - league_gap["AUT"]
        g = gap if h_side == e else -gap
        cups.append(ClubResult(c, h_side, a_side, int(rng.poisson(math.exp(0.3 + g))), int(rng.poisson(math.exp(0.05 - g))), "UCL"))
        c += timedelta(days=7)
    return dom, cups


def test_cup_results_link_league_strength_and_default_ignores_them() -> None:
    dom, cups = _two_country_world()
    on = date(2022, 3, 1)
    equal = ClubRatingsIndex(dom + cups, config=ClubPriorConfig(glm_l2_tau=1.0))
    assert not equal.cup_row.any()  # default config: cups dropped, leagues equally strong
    eq = equal.predict_ids("ENG/B", "AUT/B", on, neutral=True, division="UCL")
    linked = ClubRatingsIndex(dom + cups, config=ClubPriorConfig(glm_l2_tau=1.0, elo_cup_k=30.0, glm_country_tau=0.5))
    lk = linked.predict_ids("ENG/B", "AUT/B", on, neutral=True, division="UCL")
    assert eq is not None and lk is not None
    # true league gap: 0.7 on the log-goal scale each way; equal strength only sees sampling noise between the clubs
    assert abs(math.log(eq[0] / eq[1])) < 0.25
    assert math.log(lk[0] / lk[1]) > math.log(eq[0] / eq[1]) + 0.4  # the average English club is clearly stronger
    # domestic matches: the country offset cancels, only cup-informed team ratings may move them slightly
    d_eq, d_lk = equal.predict_ids("ENG/A", "ENG/C", on), linked.predict_ids("ENG/A", "ENG/C", on)
    assert d_eq is not None and d_lk is not None and abs(math.log(d_eq[0] / d_lk[0])) < 0.15


def test_cup_slugs_map_to_cup_competitions() -> None:
    from app.engine.club_ratings import ESPN_SLUG_TO_CUP
    from app.engine.club_ratings import ClubPriorConfig as Cfg

    assert ESPN_SLUG_TO_CUP["uefa.champions"] == "UCL" and crs.is_club_rating_competition("uefa.europa.conf")
    dom, cups = _two_country_world()
    crs.set_club_ratings_index(ClubRatingsIndex(dom + cups, config=Cfg(glm_l2_tau=1.0, elo_cup_k=30.0, glm_country_tau=0.5)))
    try:
        pair = crs.get_cached_club_priors_sync("B", "B", match_date="2022-03-01", league_slug="uefa.champions", neutral_site=True)
        assert pair is None  # 'B' exists in both countries: ambiguous without a country -> no guess
        pair = crs.get_cached_club_priors_sync("ENG/B", "AUT/B", match_date="2022-03-01", league_slug="uefa.champions")
        assert pair is None or pair[0] > 0  # ids are not display names; never raises for cup slugs
    finally:
        crs.set_club_ratings_index(None)
    cfg = Cfg.from_calibrated_params({"club_prior": {"elo": {"cup_k": 40}, "glm": {"country_tau": None}}})
    assert cfg.elo_cup_k == 40.0 and math.isinf(cfg.glm_country_tau) and cfg.uses_cups
