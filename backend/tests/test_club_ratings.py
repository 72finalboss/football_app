"""Leak-free club priors: football-data parsing, strict pre-kickoff cutoffs, name resolution, fallbacks."""

from __future__ import annotations

import asyncio
import math
import random
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from app.engine.club_ratings import (
    ADJUST_GROUPS,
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
from app.engine.competitions import club_division, is_club_rating_competition
from app.schemas.match_schema import TeamSeasonStatsInput
from app.services.prematch_prior import PreMatchPrior, TeamRef, fallback_lambdas

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from compare_ml_algorithms import load_extra_columns  # noqa: E402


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


def test_parser_reads_the_old_greek_files_as_the_same_clubs() -> None:
    old = "Div,Date,HT,AT,FTHG,FTAG\nG1,24/08/02,Kalithea,AEK,1,1\nG1,16/09/00,Yiannina,Eth Asteras,2,0\n"
    assert parse_football_data_csv(old, "G1") == [
        ClubResult(date(2002, 8, 24), "GRE/Kallithea", "GRE/AEK", 1, 1, "G1"),
        ClubResult(date(2000, 9, 16), "GRE/Giannina", "GRE/Ethnikos Asteras", 2, 0, "G1"),
    ]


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



def test_alias_learning_counts_fixtures_on_a_busy_matchday_and_keeps_every_spelling() -> None:
    # plan 07, item 12: every match of every round ends 1-0, so each fixture matches ten results; the club still
    # appears in all of its fixtures, under two spellings (one each round in turn)
    clubs = [f"Club{i}" for i in range(20)]
    rng = random.Random(7)
    rows, fixtures = [], []
    for rnd in range(16):
        d0 = date(2022, 8, 6) + timedelta(days=7 * rnd)
        order = rng.sample(clubs, len(clubs))
        ext = {"Club0": "Club Zero Wanderers" if rnd % 2 else "Club Zero W."}
        for j in range(10):
            h, a = order[2 * j], order[2 * j + 1]
            rows.append(ClubResult(d0, team_id("E1", h), team_id("E1", a), 1, 0, "E1"))
            fixtures.append((d0, ext.get(h, h), ext.get(a, a), 1, 0, "E1"))
    learned = learn_aliases_from_fixtures(ClubRatingsIndex(rows), fixtures)
    assert learned["Club Zero Wanderers"] == "ENG/Club0"
    assert learned["Club Zero W."] == "ENG/Club0"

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
    strong, weak = TeamRef("Strong", feed_id="1"), TeamRef("Weak", feed_id="2")
    no_ratings = PreMatchPrior.offline()
    upcoming = asyncio.run(no_ratings.resolve("ksa.1", strong, weak, standings=standings))
    finished = asyncio.run(no_ratings.resolve("ksa.1", strong, weak, completed=True, standings=standings))
    assert upcoming.source == "standings" and upcoming.lambda_home > upcoming.lambda_away
    assert finished.source == "fallback" and finished.lambdas == fallback_lambdas("ksa.1")

    club = asyncio.run(
        PreMatchPrior.with_indexes(club=index).resolve(
            "eng.1", TeamRef("Delta", feed_id="1"), TeamRef("Alpha", feed_id="2"), "2023-07-01",
            completed=True, standings=standings,
        )
    )
    # club ratings, not the (contradicting) standings or the flat fallback
    assert club.source == "club_elo_glm" and club.lambda_away > club.lambda_home


def test_each_team_may_resolve_by_a_different_spelling(index: ClubRatingsIndex) -> None:
    """A feed names a team twice (short / full); one team may resolve only by its short name and the other only by
    its full one (ESPN: "Jagiellonia" / "Jagiellonia Bialystok" v "C Palace" / "Crystal Palace")."""
    home = TeamRef("Delta", alt_name="Delta Unknown Spelling", feed_id="1")
    away = TeamRef("A Unknown", alt_name="Alpha", feed_id="2")
    got = asyncio.run(PreMatchPrior.with_indexes(club=index).resolve("eng.1", home, away, "2023-07-01", completed=True))
    assert got.source == "club_elo_glm"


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
    prior = PreMatchPrior.offline()
    a = asyncio.run(prior.resolve_statsbomb(5, 37, earlier + [target], "Reds", "Blues", "2019-01-19"))
    b = asyncio.run(prior.resolve_statsbomb(5, 37, earlier + [target] + later, "Reds", "Blues", "2019-01-19"))
    assert a == b and a.source == "season_history" and a.lambda_home > a.lambda_away
    assert a.results_through == date(2019, 1, 12)  # the latest earlier fixture of the competition-season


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


def test_cup_slugs_map_to_cup_competitions(fitted_block: Callable[..., Any]) -> None:
    from app.engine.club_ratings import ClubPriorConfig as Cfg

    assert club_division("uefa.champions") == "UCL" and is_club_rating_competition("uefa.europa.conf")
    dom, cups = _two_country_world()
    prior = PreMatchPrior.with_indexes(
        club=ClubRatingsIndex(dom + cups, config=Cfg(glm_l2_tau=1.0, elo_cup_k=30.0, glm_country_tau=0.5))
    )
    est = asyncio.run(prior.resolve("uefa.champions", "B", "B", "2022-03-01", neutral=True))
    assert est.source == "fallback"  # 'B' exists in both countries: ambiguous without a country -> no guess
    est = asyncio.run(prior.resolve("uefa.champions", "ENG/B", "AUT/B", "2022-03-01"))
    assert est.lambda_home > 0  # ids are not display names; never raises for cup slugs
    cfg = Cfg.from_fitted(fitted_block("club_prior", {"elo": {"cup_k": 40}, "glm": {"country_tau": None}}))
    assert cfg.elo_cup_k == 40.0 and math.isinf(cfg.glm_country_tau) and cfg.uses_cups


@pytest.mark.parametrize("slug", ["eng.1", "club.friendly"])
def test_one_unknown_club_sends_the_whole_fixture_to_the_fallback(index: ClubRatingsIndex, slug: str) -> None:
    # Deliberate: a club with no results in the window is not rated, not even at its division mean. The fit tried
    # that (min_matches = 0) and it lost on validation, so the known side's rating is not half-used either
    prior = PreMatchPrior.with_indexes(club=index)
    both = asyncio.run(prior.resolve(slug, "Alpha", "Delta", "2023-07-01", completed=True))
    assert both.source == "club_elo_glm"  # the competition itself is rateable
    est = asyncio.run(prior.resolve(slug, "Alpha", "Torreense", "2023-07-01", completed=True))
    assert est.source == "fallback"
    assert est.lambdas == fallback_lambdas(slug)


# ------------------------------------------------------------------ shot-based form


def _round_robin_with_sot(strength: dict[str, float], start: date, legs: int, seed: int) -> list[ClubResult]:
    """Goals AND shots on target driven by the same true strengths (shots are the far less noisy signal)."""
    rng = np.random.default_rng(seed)
    rows: list[ClubResult] = []
    d = start
    for _ in range(legs):
        for h in strength:
            for a in strength:
                if h == a:
                    continue
                gap = strength[h] - strength[a]
                rows.append(
                    ClubResult(
                        d, team_id("E0", h), team_id("E0", a),
                        int(rng.poisson(math.exp(0.3 + gap))), int(rng.poisson(math.exp(0.05 - gap))), "E0",
                        home_sot=int(rng.poisson(4.5 * math.exp(gap))), away_sot=int(rng.poisson(3.6 * math.exp(-gap))),
                    )
                )
                d += timedelta(days=3)
    return rows


def test_parser_reads_shot_counts_and_drops_inconsistent_on_target() -> None:
    text = (
        "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,HS,AS,HST,AST\n"
        "E0,12/08/17,Arsenal,Leicester,4,3,27,6,10,3\n"
        "E0,13/08/17,Brighton,Man City,0,2,6,14,9,4\n"
        "E0,14/08/17,Burnley,Chelsea,3,2,,,,\n"
    )
    a, b, c = parse_football_data_csv(text, "E0")
    assert (a.home_shots, a.away_shots, a.home_sot, a.away_sot) == (27, 6, 10, 3)
    assert a.shot_pair("sot") == (10, 3) and a.shot_pair("shots") == (27, 6)
    assert b.shot_pair("sot") is None and b.shot_pair("shots") == (6, 14)  # 9 on target from 6 shots: dropped
    assert c.shot_pair("sot") is None and c.shot_pair("shots") is None


def test_ml_comparison_reads_the_same_shot_counts_as_the_app(tmp_path: Path) -> None:
    text = (
        "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,HS,AS,HST,AST\n"
        "E0,12/08/17,Arsenal,Leicester,4,3,27,6,10,3\n"
        "E0,13/08/17,Brighton,Man City,0,2,6,14,9,4\n"
        "E0,14/08/17,Burnley,Chelsea,3,2,,,,\n"
    )
    path = tmp_path / "1718-E0.csv"
    path.write_text(text, encoding="utf-8")
    extra = load_extra_columns([("E0", path)])
    for r in parse_football_data_csv(text, "E0"):
        got = [None if math.isnan(v) else v for v in extra[(r.match_date.toordinal(), r.home, r.away)][:4]]
        assert got == [r.home_shots, r.away_shots, r.home_sot, r.away_sot]


def test_shot_config_round_trips_from_fitted_params(fitted_block: Callable[..., Any]) -> None:
    shots = {"stat": "sot", "half_life_days": 180, "l2_tau": 8, "link": 0.83, "blend": [0.2, 0.5, 0.3]}
    cfg = ClubPriorConfig.from_fitted(fitted_block("club_prior", {"shots": shots}))
    assert cfg.uses_shots and cfg.shot_stat == "sot"
    assert (cfg.shot_half_life_days, cfg.shot_l2_tau, cfg.shot_link) == (180.0, 8.0, 0.83)
    assert cfg.blend_with_shots == (0.2, 0.5, 0.3)
    off = ClubPriorConfig.from_fitted(fitted_block("club_prior", {"shots": {"stat": None}}))
    assert not off.uses_shots and off.blend_with_shots == ClubPriorConfig().blend_with_shots


def test_clubs_without_shot_counts_keep_the_goals_only_prior() -> None:
    rows = _league(date(2020, 8, 1))  # no shot counts recorded
    base = ClubPriorConfig(glm_l2_tau=1.0)
    goals_only = ClubRatingsIndex(rows, config=base)
    shots_cfg = ClubRatingsIndex(rows, config=replace(base, shot_stat="sot", blend_with_shots=(0.2, 0.6, 0.2)))
    for h, a in (("Alpha", "Delta"), ("Gamma", "Beta")):
        assert goals_only.predict_lambdas(h, a, date(2023, 7, 1)) == shots_cfg.predict_lambdas(h, a, date(2023, 7, 1))


def test_zero_shot_weight_reproduces_the_goals_only_blend() -> None:
    rows = _round_robin_with_sot({"Alpha": 0.4, "Beta": 0.1, "Gamma": -0.1, "Delta": -0.4}, date(2020, 8, 1), 4, seed=2)
    base = ClubPriorConfig(glm_l2_tau=1.0, blend_w_glm=0.6)
    goals_only = ClubRatingsIndex(rows, config=base)
    zero = ClubRatingsIndex(rows, config=replace(base, shot_stat="sot", shot_link=0.8, blend_with_shots=(0.6, 0.0, 0.4)))
    on = rows[-1].match_date + timedelta(days=10)
    for h, a in (("Alpha", "Delta"), ("Gamma", "Beta")):
        assert zero.predict_lambdas(h, a, on) == pytest.approx(goals_only.predict_lambdas(h, a, on), rel=1e-12)


def test_cross_country_fixtures_keep_the_goals_only_blend() -> None:
    """Shot ratings only compare a club with its own league, so a cup tie between countries ignores them."""
    eng = _round_robin_with_sot({"Alpha": 0.4, "Beta": 0.1, "Gamma": -0.1, "Delta": -0.4}, date(2020, 8, 1), 3, seed=4)
    aut = [
        replace(r, home=r.home.replace("ENG/", "AUT/"), away=r.away.replace("ENG/", "AUT/"), division="AUT")
        for r in _round_robin_with_sot({"Rapid": 0.3, "Sturm": 0.0, "Ried": -0.3}, date(2020, 8, 2), 3, seed=5)
    ]
    rows = eng + aut
    base = ClubPriorConfig(glm_l2_tau=1.0)
    goals_only = ClubRatingsIndex(rows, config=base)
    shots = ClubRatingsIndex(rows, config=replace(base, shot_stat="sot", shot_link=1.5, blend_with_shots=(0.2, 0.5, 0.3)))
    on = max(r.match_date for r in rows) + timedelta(days=7)
    cross = ("ENG/Alpha", "AUT/Rapid")
    assert shots.predict_ids(*cross, on, division="UCL") == goals_only.predict_ids(*cross, on, division="UCL")
    adjusted = ClubRatingsIndex(rows, config=replace(base, adjust_groups=ADJUST_GROUPS, adjust_coefs=(0.3, 0.3, 0.5, 0.5)))
    assert adjusted.predict_ids(*cross, on, division="UCL") == goals_only.predict_ids(*cross, on, division="UCL")
    domestic = ("ENG/Alpha", "ENG/Delta")
    assert shots.predict_ids(*domestic, on) != goals_only.predict_ids(*domestic, on)  # same league: shots are used


def test_shot_ratings_recover_strength_faster_than_goals() -> None:
    """One round of matches: shot-on-target ratings pin down how strong each club is better than goals do."""
    strength = {"A": 0.45, "B": 0.25, "C": 0.05, "D": -0.1, "E": -0.25, "F": -0.4}
    base = ClubPriorConfig(glm_l2_tau=1.0, elo_k=0.0)  # Elo off: compare the two GLM signals directly
    err_goals, err_shots = [], []
    for seed in range(6):
        rows = _round_robin_with_sot(strength, date(2021, 8, 1), 1, seed=seed)
        on = rows[-1].match_date + timedelta(days=7)
        goals = ClubRatingsIndex(rows, config=replace(base, blend_w_glm=1.0))
        shots = ClubRatingsIndex(
            rows, config=replace(base, shot_stat="sot", shot_l2_tau=1.0, shot_link=1.0, blend_with_shots=(0.0, 1.0, 0.0))
        )
        for h in strength:
            for a in strength:
                if h != a:
                    gap = strength[h] - strength[a]
                    lg, ls = goals.predict_lambdas(h, a, on), shots.predict_lambdas(h, a, on)
                    assert lg is not None and ls is not None
                    err_goals.append((math.log(lg[0]) - 0.3 - gap) ** 2 + (math.log(lg[1]) - 0.05 + gap) ** 2)
                    err_shots.append((math.log(ls[0]) - 0.3 - gap) ** 2 + (math.log(ls[1]) - 0.05 + gap) ** 2)
    assert np.mean(err_shots) < 0.6 * np.mean(err_goals)


# ------------------------------------------------------------------ short-term adjustments


def _promotion_world() -> list[ClubResult]:
    """'Up' plays a 2020/21 E1 season (always 2-1), then E0 from August 2021 against two E0 regulars."""
    rows: list[ClubResult] = []
    d = date(2020, 8, 8)
    for k in range(20):
        opp = "Low1" if k % 2 else "Low2"
        rows.append(ClubResult(d, team_id("E1", "Up"), team_id("E1", opp), 2, 1, "E1"))
        rows.append(ClubResult(d, team_id("E1", "Low1" if opp == "Low2" else "Low2"), team_id("E1", "Low3"), 1, 1, "E1"))
        rows.append(ClubResult(d, team_id("E0", "Top1"), team_id("E0", "Top2"), 1, 1, "E0"))
        rows.append(ClubResult(d + timedelta(days=1), team_id("E0", "Top2"), team_id("E0", "Top3"), 2, 0, "E0"))
        d += timedelta(days=7)
    d = date(2021, 8, 14)
    for k in range(6):
        rows.append(ClubResult(d, team_id("E0", "Up"), team_id("E0", "Top1" if k % 2 else "Top3"), 0, 2, "E0"))
        rows.append(ClubResult(d, team_id("E0", "Top2"), team_id("E0", "Top3" if k % 2 else "Top1"), 1, 0, "E0"))
        d += timedelta(days=7)
    return rows


def test_adjustment_config_round_trips_from_fitted_params(fitted_block: Callable[..., Any]) -> None:
    adjustments = {"coefs": {"promotion": [-0.03, 0.04], "form": [0.05, 0.01]}, "form_matches": 4}
    cfg = ClubPriorConfig.from_fitted(fitted_block("club_prior", {"adjustments": adjustments}))
    assert cfg.adjust_groups == ("form", "promotion")  # always stored in ADJUST_GROUPS order
    assert cfg.adjust_coefs == (0.05, 0.01, -0.03, 0.04) and cfg.form_matches == 4
    assert not ClubPriorConfig.from_fitted(fitted_block("club_prior", {"adjustments": {"coefs": {}}})).uses_adjustments


def test_club_inputs_measure_form_and_promotion_exactly() -> None:
    idx = ClubRatingsIndex(_promotion_world(), config=ClubPriorConfig(glm_l2_tau=1.0))
    up, e0 = idx.tidx["ENG/Up"], idx.didx["E0"]
    first_e0 = date(2021, 8, 14)
    before = idx.club_inputs(up, first_e0.toordinal(), e0, idx.glm_before(first_e0))
    assert before.tier_gap == pytest.approx(1.0)  # every window match was one tier lower
    assert before.gf_dev - before.ga_dev == pytest.approx(1.0)  # last five: 2-1 each (division mean cancels)
    later = date(2021, 9, 18)  # after five E0 matches (all 0-2)
    after = idx.club_inputs(up, later.toordinal(), e0, idx.glm_before(later))
    assert 0.0 < after.tier_gap < before.tier_gap  # the lower-tier share fades as E0 matches accumulate
    assert after.gf_dev - after.ga_dev == pytest.approx(-2.0)
    assert idx.club_inputs(idx.tidx["ENG/Top1"], later.toordinal(), e0, idx.glm_before(later)).tier_gap == 0.0


def test_zero_adjustment_coefficients_change_nothing_and_promotion_term_is_exact() -> None:
    rows = _promotion_world()
    base = ClubPriorConfig(glm_l2_tau=1.0)
    plain = ClubRatingsIndex(rows, config=base)
    zero = ClubRatingsIndex(rows, config=replace(base, adjust_groups=ADJUST_GROUPS, adjust_coefs=(0.0,) * 4))
    on = date(2021, 9, 20)
    assert zero.predict_lambdas("Up", "Top2", on) == plain.predict_lambdas("Up", "Top2", on)
    promo = ClubRatingsIndex(rows, config=replace(base, adjust_groups=("promotion",), adjust_coefs=(-0.3, 0.2)))
    p, q = plain.predict_lambdas("Up", "Top2", on), promo.predict_lambdas("Up", "Top2", on)
    assert p is not None and q is not None
    gap = promo.club_inputs(promo.tidx["ENG/Up"], on.toordinal(), promo.didx["E0"], promo.glm_before(on)).tier_gap
    assert gap > 0.0  # Top2 has only ever played E0, so only Up's tier gap enters
    assert q[0] == pytest.approx(p[0] * math.exp(-0.3 * gap)) and q[1] == pytest.approx(p[1] * math.exp(0.2 * gap))


# ------------------------------------------------------------------ cup-only clubs (countries without league data)

_CUP_ONLY = ClubPriorConfig(glm_l2_tau=1.0, elo_cup_k=30.0, glm_country_tau=0.5, cup_only_clubs=True)


def _cup_only_world(seed: int = 5) -> tuple[list[ClubResult], list[ClubResult]]:
    """`_two_country_world` plus European matches of two Czech clubs that have no league data: 'Slavia' as strong as
    the average English club, 'Zlin' weaker than any Austrian one."""
    dom, cups = _two_country_world()
    rng = np.random.default_rng(seed)
    level = {"ENG": 0.35, "AUT": -0.35}
    within = {"A": 0.3, "B": 0.0, "C": -0.3}
    czech = {"CZE/slavia praha": 0.35, "CZE/zlin": -0.9}
    rows: list[ClubResult] = []
    c = date(2019, 9, 19)
    for k in range(160):
        u = list(czech)[k % 2]
        o = team_id(("E0", "AUT")[(k // 2) % 2], "ABC"[(k // 4) % 3])
        s_o = level[o[:3]] + within[o[4:]]
        h, a = (u, o) if k % 4 < 2 else (o, u)
        g = czech[u] - s_o if h == u else s_o - czech[u]
        rows.append(ClubResult(c, h, a, int(rng.poisson(math.exp(0.3 + g))), int(rng.poisson(math.exp(0.05 - g))), "UCL"))
        c += timedelta(days=4)
    return dom + cups, rows


def test_cup_only_clubs_are_rated_from_cup_results_on_an_unchanged_league_fit() -> None:
    league, czech = _cup_only_world()
    on = date(2021, 6, 1)
    off = ClubRatingsIndex(league + czech, config=replace(_CUP_ONLY, cup_only_clubs=False))
    idx = ClubRatingsIndex(league + czech, config=_CUP_ONLY)
    assert "CZE/zlin" not in off.tidx and off.predict_ids("ENG/B", "CZE/zlin", on, division="UEL") is None
    assert idx.cup_only_teams == ["CZE/slavia praha", "CZE/zlin"]
    # every league club's prediction is the league fit's: the cup-only step sits on top of it
    for h, a, div in (("ENG/B", "AUT/B", "UCL"), ("ENG/A", "ENG/C", None), ("AUT/A", "ENG/C", "UCL")):
        assert idx.predict_ids(h, a, on, division=div) == pytest.approx(off.predict_ids(h, a, on, division=div), rel=1e-9)
    slavia = idx.predict_ids("ENG/B", "CZE/slavia praha", on, division="UCL")
    zlin = idx.predict_ids("ENG/B", "CZE/zlin", on, division="UCL")
    assert slavia is not None and zlin is not None
    # true log-goal gap between the two Czech clubs: 1.25 each way, so 2.5 on log(λ_H / λ_A)
    assert math.log(zlin[0] / zlin[1]) - math.log(slavia[0] / slavia[1]) > 1.5
    assert abs(math.log(slavia[0] / slavia[1]) - (0.3 - 0.05)) < 0.6  # level with an average English club
    # only a European cup fixture can rate them: no league, no Elo, no guess
    assert idx.predict_ids("CZE/zlin", "ENG/B", on) is None
    assert idx.predict_ids("CZE/zlin", "ENG/B", on, division="E0") is None
    # ...whose scoring bases the league fit has estimated (no league club has played a UEL match here)
    assert idx.predict_ids("CZE/zlin", "ENG/B", on, division="UEL") is None


def test_cup_only_ratings_need_earlier_cup_matches_and_pool_by_country() -> None:
    league, czech = _cup_only_world()
    idx = ClubRatingsIndex(league + czech, config=_CUP_ONLY)
    first = min(r.match_date for r in czech if "CZE/zlin" in (r.home, r.away))
    assert idx.predict_ids("ENG/B", "CZE/zlin", first, division="UCL") is None  # no cup match before its first
    fit = idx.cup_only_before(date(2021, 6, 1))
    played = sum(r.match_date < date(2021, 6, 1) for r in czech) // 2
    assert fit is not None and fit.n_in_window.tolist() == [played, played]
    assert fit.strength[0] == fit.strength[1] == pytest.approx(fit.mean + fit.country_eps[0])  # one country offset
    tight = ClubRatingsIndex(league + czech, config=replace(_CUP_ONLY, cup_only_l2_tau=1e6))
    t = tight.cup_only_before(date(2021, 6, 1))
    assert t is not None and np.abs(t.att).max() < 1e-3  # clubs shrunk onto their country: both rated alike
    s1 = tight.predict_ids("ENG/B", "CZE/slavia praha", date(2021, 6, 1), division="UCL")
    s2 = tight.predict_ids("ENG/B", "CZE/zlin", date(2021, 6, 1), division="UCL")
    assert s1 == pytest.approx(s2, rel=1e-3)


def test_cup_fixtures_use_host_leagues_and_cup_only_ids() -> None:
    from app.engine.club_ratings import CupFixture, resolve_cup_fixtures

    rows = [
        ClubResult(date(2022, 9, 1), team_id("F1", "Monaco"), team_id("F1", "Lyon"), 1, 0, "F1"),
        ClubResult(date(2022, 9, 2), team_id("E0", "Swansea"), team_id("E0", "Arsenal"), 1, 0, "E0"),
    ]
    idx = ClubRatingsIndex(rows)
    cups = [
        CupFixture(date(2022, 10, 5), "AS Monaco FC", "MCO", "SK Slavia Praha", "CZE", 1, 1, "UCL", False),
        CupFixture(date(2022, 10, 6), "The New Saints FC", "WAL", "Ferencvárosi TC", "HUN", 0, 2, "UECL", False),
        CupFixture(date(2022, 10, 7), "Swansea City", "WAL", "Arsenal FC", "ENG", 2, 2, "UEL", False),
    ]
    res, stats = resolve_cup_fixtures(idx, cups)
    assert [(r.home, r.away) for r in res] == [("ENG/Swansea", "ENG/Arsenal")]  # Welsh club in the English league
    assert stats["uncovered_country"] == 2 and stats["host_league"] == 1 and stats["cup_only"] == 0
    res, stats = resolve_cup_fixtures(idx, cups, cup_only_clubs=True)
    assert [(r.home, r.away) for r in res] == [
        ("FRA/Monaco", "CZE/slavia praha"),
        ("WAL/the new saints", "HUN/ferencvaros"),  # not in the English league data: a cup-only Welsh club
        ("ENG/Swansea", "ENG/Arsenal"),
    ]
    assert stats["cup_only"] == 2 and stats["resolved"] == 1 and stats["host_league"] == 2


def test_cup_only_clubs_resolve_from_feed_spellings() -> None:
    def cup(d: date, h: str, a: str) -> ClubResult:
        return ClubResult(d, h, a, 1, 1, "UCL")

    d = date(2022, 9, 1)
    rows = [
        ClubResult(d, team_id("E0", "Arsenal"), team_id("E0", "Chelsea"), 1, 0, "E0"),
        ClubResult(d, team_id("AUT", "Rapid"), team_id("E0", "Chelsea"), 0, 1, "UCL"),
        ClubResult(d, team_id("N1", "Sparta"), team_id("N1", "Ajax"), 0, 3, "N1"),
    ] + [
        cup(d + timedelta(days=k + 1), u, team_id("E0", "Arsenal"))
        for k, u in enumerate(
            ("CZE/slavia praha", "ISR/hapoel beer sheva", "ISR/maccabi haifa", "ISR/maccabi tel aviv", "CZE/sparta praha")
        )
    ]
    idx = ClubRatingsIndex(rows, config=replace(_CUP_ONLY, min_matches=1))
    assert idx.resolve("Slavia Prague") == idx.resolve("SK Slavia Praha") == "CZE/slavia praha"
    assert idx.resolve("Hapoel Be'er") == "ISR/hapoel beer sheva"  # a feed's shortened name: the one club it starts
    assert idx.resolve("Maccabi") is None  # starts two clubs: no guess
    assert idx.resolve("Slavia Prague", "ENG") is None  # a domestic fixture of a covered country never matches them
    assert idx.resolve("Arsenal") == "ENG/Arsenal"
    prior = PreMatchPrior.with_indexes(club=idx)
    est = asyncio.run(prior.resolve("uefa.champions", "Slavia Prague", "Arsenal", "2022-10-01"))
    assert est.source == "club_cup_only"
    # ESPN: "Sparta" (short) / "Sparta Prague": the short name is Sparta Rotterdam's, the longer one is tried first
    assert idx.resolve("Sparta") == "NED/Sparta"
    est = asyncio.run(prior.resolve("uefa.champions", TeamRef("Sparta", alt_name="Sparta Prague"), "Arsenal", "2022-10-01"))
    want = idx.predict_ids("CZE/sparta praha", "ENG/Arsenal", "2022-10-01", division="UCL")
    assert want is not None and est.lambdas == (round(want[0], 2), round(want[1], 2))
    # how recent the data is: the latest league result and (European cups only) the latest cup result before kick-off
    assert (est.results_through, est.cup_results_through) == (d, d + timedelta(days=5))
    est = asyncio.run(prior.resolve("uefa.champions", "Slavia Prague", "Arsenal", d + timedelta(days=3)))
    assert est.cup_results_through == d + timedelta(days=2)  # the kick-off day's own results are not "before"
    assert est.info().model_dump() == {
        "source": "club_cup_only", "results_through": d, "cup_results_through": d + timedelta(days=2)
    }
    assert idx.results_through(d) is None and idx.results_through(d, cups=True) is None


def test_cup_only_config_round_trips_from_fitted_params(fitted_block: Callable[..., Any]) -> None:
    block = {
        "adopted": True, "l2_tau": 16.0, "country_tau": 32.0, "formula": "", "coverage": {}, "selection": {},
        "fresh_test": {}, "country_offsets": {},
    }
    cfg = ClubPriorConfig.from_fitted(fitted_block("club_prior", {"cup_only": block}))
    assert cfg.cup_only_clubs and (cfg.cup_only_l2_tau, cfg.cup_only_country_tau) == (16.0, 32.0)
    assert cfg.uses_cup_only == cfg.uses_cups
    off = ClubPriorConfig.from_fitted(fitted_block("club_prior", {"cup_only": {**block, "adopted": False}}))
    assert not off.cup_only_clubs and not off.uses_cup_only
