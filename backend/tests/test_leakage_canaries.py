"""Leakage canaries: every pre-match prior must be a function of results dated BEFORE kick-off only.

Two complementary checks, run through each entry point the app uses (rating indexes, `PreMatchPrior.resolve` behind
the ESPN adapter, `PreMatchPrior.resolve_statsbomb`, in-season fallback):
  * truncation: an index holding ALL results must predict exactly what an index holding only earlier results does,
    with queries issued in shuffled order (later dates first) so any cache, Elo snapshot or refit grid that carried
    later information into an earlier query would show up;
  * poison: appending absurd results (9-0 every few days) on or after kick-off must not move the prediction at all.
If one of these fails, a code change has let future information into a prior.

The in-play replays get the same two checks: poisoning everything after minute t (goals, shots, per-minute counts,
substitutions, the match length and stoppage, the shoot-out takers) must not change anything shown at t, and the
ribbon up to t must read the same whether the replay stands at t or at full time.

Poison starts 2 days after kick-off: rows within ±1 day of kick-off are, by design, treated as the fixture itself
(feeds disagree on the date around midnight); the cutoff already excludes them and their only use is the venue.
"""

from __future__ import annotations

import asyncio
import math
import random
from datetime import date, timedelta
from typing import Any

import numpy as np
import pytest

from app.engine.club_ratings import (
    ClubPriorConfig,
    ClubRatingsIndex,
    ClubResult,
    season_walkforward_lambdas_series,
    team_id,
)
from app.engine.international_ratings import InternationalRatingsIndex, InternationalResult
from app.engine.match_timeline import effective_minute
from app.schemas.match_schema import MatchEvent
from app.services.live_feed.espn import parse_espn_summary_payload
from app.services.live_feed_ingestor import LiveMatchManager
from app.services.managed_match import ManagedMatch, managed_from_statsbomb_bundle
from app.services.prematch_prior import PreMatchPrior, fallback_lambdas
from app.services.statsbomb_ingestor import load_bundled_statsbomb_dicts

_CLUBS = {"Alpha": 0.5, "Beta": 0.2, "Gamma": 0.0, "Delta": -0.2, "Epsilon": -0.45}
_NATIONS = {"Spain": 0.65, "Turkey": 0.2, "Nigeria": 0.15, "Niger": -0.35, "San Marino": -1.1}
START = date(2019, 8, 3)


def _club_results(seasons: int = 4, seed: int = 11) -> list[ClubResult]:
    rng = np.random.default_rng(seed)
    shot_rng = np.random.default_rng(seed + 100)  # separate stream: the goals are the same with or without shots
    out: list[ClubResult] = []
    d = START
    for _ in range(seasons):
        for h in _CLUBS:
            for a in _CLUBS:
                if h != a:
                    lh = math.exp(0.3 + _CLUBS[h] - _CLUBS[a])
                    la = math.exp(0.05 + _CLUBS[a] - _CLUBS[h])
                    sh = int(shot_rng.poisson(4.5 * math.exp(_CLUBS[h] - _CLUBS[a])))
                    sa = int(shot_rng.poisson(3.6 * math.exp(_CLUBS[a] - _CLUBS[h])))
                    out.append(
                        ClubResult(
                            d, team_id("E0", h), team_id("E0", a), int(rng.poisson(lh)), int(rng.poisson(la)), "E0",
                            home_sot=sh, away_sot=sa,
                        )
                    )
                    d += timedelta(days=4)
    return out


_SHOTS_ON = {
    "shot_stat": "sot", "shot_l2_tau": 1.0, "shot_link": 0.9, "blend_with_shots": (0.3, 0.4, 0.3),
    # short-term adjustments ride on the same switch: form and promotion must also ignore later results
    "adjust_groups": ("form", "promotion"), "adjust_coefs": (0.08, 0.05, -0.2, 0.2),
}


def _intl_results(rounds: int = 10, seed: int = 5) -> list[InternationalResult]:
    rng = np.random.default_rng(seed)
    out: list[InternationalResult] = []
    d = START
    teams = list(_NATIONS)
    for rnd in range(rounds):
        for i, h in enumerate(teams):
            for a in teams[i + 1 :]:
                home, away = (h, a) if (rnd + i) % 2 == 0 else (a, h)
                neutral = rnd % 3 == 2
                lh = math.exp(0.15 + _NATIONS[home] - 0.6 * _NATIONS[away] + (0.0 if neutral else 0.25))
                la = math.exp(0.15 + _NATIONS[away] - 0.6 * _NATIONS[home])
                tour = "Friendly" if rnd % 4 == 0 else "FIFA World Cup qualification"
                out.append(InternationalResult(d, home, away, int(rng.poisson(lh)), int(rng.poisson(la)), tour, neutral))
                d += timedelta(days=5)
    return out


def _club_poison(after: date) -> list[ClubResult]:
    return [
        ClubResult(after + timedelta(days=k), team_id("E0", "Epsilon"), team_id("E0", "Alpha"), 9, 0, "E0", home_sot=25, away_sot=0)
        for k in range(2, 80, 5)
    ]


def _intl_poison(after: date) -> list[InternationalResult]:
    return [
        InternationalResult(after + timedelta(days=k), "San Marino", "Spain", 9, 0, "FIFA World Cup qualification", False)
        for k in range(2, 80, 5)
    ]


def _quiet_day(results: list[Any], home: str, away: str, frac: float) -> date:
    """A date around `frac` of the history on which this pair has no fixture within ±1 day (so none is 'the match')."""
    names = {home, away}
    played = {r.match_date for r in results if {str(r.home).split("/")[-1], str(r.away).split("/")[-1]} == names}
    d = results[int(len(results) * frac)].match_date
    while any(abs((d - p).days) <= 1 for p in played):
        d += timedelta(days=1)
    return d


def _query_dates(results: list[Any], n: int, seed: int) -> list[date]:
    lo, hi = results[len(results) // 3].match_date, results[-1].match_date
    rng = random.Random(seed)
    return [lo + timedelta(days=rng.randrange((hi - lo).days)) for _ in range(n)]


@pytest.mark.parametrize("shots", [False, True])
@pytest.mark.parametrize("refit_step", [1, 7])
def test_club_index_truncation_and_query_order(refit_step: int, shots: bool) -> None:
    rows = _club_results()
    cfg = ClubPriorConfig(glm_l2_tau=1.0, glm_refit_step_days=refit_step, **(_SHOTS_ON if shots else {}))
    full = ClubRatingsIndex(rows, config=cfg)
    dates = sorted(_query_dates(rows, 8, seed=refit_step), reverse=True)  # latest first: caches hold later states
    pairs = [("Alpha", "Epsilon"), ("Delta", "Beta"), ("Gamma", "Alpha")]
    for d in dates:
        past_only = ClubRatingsIndex([r for r in rows if r.match_date < d], config=cfg)
        for h, a in pairs:
            assert full.predict_lambdas(h, a, d) == past_only.predict_lambdas(h, a, d), (d, h, a)


@pytest.mark.parametrize("shots", [False, True])
def test_club_index_ignores_poisoned_future_results(shots: bool) -> None:
    rows = _club_results()
    cfg = ClubPriorConfig(glm_l2_tau=1.0, **(_SHOTS_ON if shots else {}))
    for d in _query_dates(rows, 5, seed=3):
        clean = ClubRatingsIndex(rows, config=cfg)
        poisoned = ClubRatingsIndex(rows + _club_poison(d), config=cfg)
        poisoned.predict_lambdas("Alpha", "Epsilon", d + timedelta(days=60))  # warm caches with the poison first
        assert clean.predict_lambdas("Alpha", "Epsilon", d) == poisoned.predict_lambdas("Alpha", "Epsilon", d)


def test_international_index_truncation_and_poison() -> None:
    rows = _intl_results()
    full_poisoned_by: dict[date, InternationalRatingsIndex] = {}
    full = InternationalRatingsIndex(rows)
    for d in sorted(_query_dates(rows, 6, seed=9), reverse=True):
        past_only = InternationalRatingsIndex([r for r in rows if r.match_date < d])
        full_poisoned_by[d] = InternationalRatingsIndex(rows + _intl_poison(d))
        for h, a in (("Spain", "San Marino"), ("Niger", "Turkey")):
            ref = past_only.predict_lambdas(h, a, d, host="home")
            assert full.predict_lambdas(h, a, d, host="home") == ref
            assert full_poisoned_by[d].predict_lambdas(h, a, d, host="home") == ref


def test_in_season_fallback_series_is_causal() -> None:
    rng = random.Random(2)
    fixtures = []
    d = START
    for k in range(60):
        h, a = rng.sample(list(_CLUBS), 2)
        fixtures.append((d, h, a, rng.randrange(4), rng.randrange(3)))
        if k % 3 == 2:
            d += timedelta(days=7)
    full = season_walkforward_lambdas_series(fixtures, 1.5, 1.1, 8.0, 80.0)
    for cut in (10, 25, 47):
        prefix = season_walkforward_lambdas_series(fixtures[:cut], 1.5, 1.1, 8.0, 80.0)
        assert full[:cut] == prefix  # later fixtures never change earlier priors


def _espn_summary(slug: str, home: str, away: str, kickoff: str, state: str, score: tuple[int, int]) -> dict[str, Any]:
    return {
        "header": {
            "league": {"slug": slug, "name": slug},
            "competitions": [
                {
                    "date": kickoff,
                    "neutralSite": False,
                    "status": {"displayClock": "90'" if state == "post" else "0'", "type": {"state": state}},
                    "competitors": [
                        {"id": "11", "homeAway": "home", "score": str(score[0]), "team": {"id": "11", "displayName": home, "abbreviation": home[:3].upper()}},
                        {"id": "22", "homeAway": "away", "score": str(score[1]), "team": {"id": "22", "displayName": away, "abbreviation": away[:3].upper()}},
                    ],
                }
            ],
        }
    }


def test_espn_entry_point_is_blind_to_the_future() -> None:
    clubs, nations = _club_results(), _intl_results()
    d = _quiet_day(clubs, "Alpha", "Epsilon", 2 / 3)
    di = _quiet_day(nations, "Spain", "San Marino", 2 / 3)
    cfg = ClubPriorConfig(glm_l2_tau=1.0)
    cases = [
        ("eng.1", "Alpha", "Epsilon", d, clubs, _club_poison(d)),
        ("fifa.worldq.uefa", "Spain", "San Marino", di, nations, _intl_poison(di)),
    ]
    for slug, home, away, day, rows, poison in cases:
        seen: set[tuple[float, float]] = set()
        for state in ("pre", "post"):
            for data in ([r for r in rows if r.match_date < day], rows + poison):
                if slug == "eng.1":
                    prior = PreMatchPrior.with_indexes(club=ClubRatingsIndex(data, config=cfg))
                else:
                    prior = PreMatchPrior.with_indexes(intl=InternationalRatingsIndex(data))
                summary = _espn_summary(slug, home, away, f"{day.isoformat()}T19:00Z", state, (0, 9))
                ext = asyncio.run(parse_espn_summary_payload("1", summary, {}, prior))
                assert ext is not None
                seen.add((ext.lambda_home_pre, ext.lambda_away_pre))
        assert len(seen) == 1, (slug, seen)
        assert seen != {fallback_lambdas(slug)}  # the ratings were really used


def test_finished_match_without_a_date_never_reads_ratings() -> None:
    rows = _club_results()
    prior = PreMatchPrior.with_indexes(club=ClubRatingsIndex(rows, config=ClubPriorConfig(glm_l2_tau=1.0)))
    # undated + finished: the indexes would rate it as of TODAY, after the match -> calibrated fallback instead
    undated = asyncio.run(prior.resolve("eng.1", "Alpha", "Epsilon", completed=True))
    assert undated.source == "fallback" and undated.lambdas == fallback_lambdas("eng.1")
    day = _quiet_day(rows, "Alpha", "Epsilon", 2 / 3).isoformat()
    dated = asyncio.run(prior.resolve("eng.1", "Alpha", "Epsilon", day, completed=True))
    assert dated.source == "club_elo_glm"


def test_statsbomb_entry_point_is_blind_to_the_future() -> None:
    nations = _intl_results()
    day = _quiet_day(nations, "Spain", "San Marino", 2 / 3)
    seen = set()
    for data in ([r for r in nations if r.match_date < day], nations + _intl_poison(day)):
        prior = PreMatchPrior.with_indexes(intl=InternationalRatingsIndex(data))
        seen.add(asyncio.run(prior.resolve_statsbomb(900001, 43, [], "Spain", "San Marino", day.isoformat())))
    assert len(seen) == 1 and next(iter(seen)).source == "intl_elo_glm"


def _linked_world(seed: int = 21) -> list[ClubResult]:
    """England (E0) + Austria (AUT) leagues plus UCL matches between them."""
    rng = np.random.default_rng(seed)
    aut = {"Salzburg": 0.3, "Rapid": 0.0, "Sturm": -0.2, "Ried": -0.5}
    rows = _club_results()
    d = START
    for _ in range(4):
        for h in aut:
            for a in aut:
                if h != a:
                    lh, la = math.exp(0.25 + aut[h] - aut[a]), math.exp(0.05 + aut[a] - aut[h])
                    for _rep in range(2):
                        rows.append(ClubResult(d, team_id("AUT", h), team_id("AUT", a), int(rng.poisson(lh)), int(rng.poisson(la)), "AUT"))
                        d += timedelta(days=5)
    c = START + timedelta(days=40)
    for k in range(90):
        e, a = team_id("E0", list(_CLUBS)[k % 5]), team_id("AUT", list(aut)[k % 4])
        h_side, a_side = (e, a) if k % 2 == 0 else (a, e)
        g = 0.6 if h_side == e else -0.6
        rows.append(ClubResult(c, h_side, a_side, int(rng.poisson(math.exp(0.3 + g))), int(rng.poisson(math.exp(0.05 - g))), "UCL", k % 15 == 14))
        c += timedelta(days=9)
    return rows


_LINKED = ClubPriorConfig(glm_l2_tau=1.0, elo_cup_k=30.0, glm_country_tau=0.5)


def test_cup_linked_index_truncation_and_query_order() -> None:
    rows = _linked_world()
    full = ClubRatingsIndex(rows, config=_LINKED)
    cup_days = sorted({r.match_date for r in rows if r.division == "UCL"})
    days = sorted(random.Random(4).sample(cup_days[len(cup_days) // 3 :], 6), reverse=True)  # latest first
    for d in days:
        past_only = ClubRatingsIndex([r for r in rows if r.match_date < d], config=_LINKED)
        for hid, aid in ((team_id("E0", "Alpha"), team_id("AUT", "Salzburg")), (team_id("AUT", "Ried"), team_id("E0", "Epsilon"))):
            assert full.predict_ids(hid, aid, d, division="UCL") == past_only.predict_ids(hid, aid, d, division="UCL"), d


def test_cup_linked_index_ignores_poisoned_future_cup_results() -> None:
    rows = _linked_world()
    d = sorted({r.match_date for r in rows if r.division == "UCL"})[50]
    poison = [
        ClubResult(d + timedelta(days=k), team_id("AUT", "Ried"), team_id("E0", "Alpha"), 9, 0, "UCL") for k in range(2, 120, 7)
    ]
    clean = ClubRatingsIndex(rows, config=_LINKED)
    poisoned = ClubRatingsIndex(rows + poison, config=_LINKED)
    hid, aid = team_id("E0", "Alpha"), team_id("AUT", "Ried")
    poisoned.predict_ids(hid, aid, d + timedelta(days=100), division="UCL")  # warm caches with the poison first
    assert clean.predict_ids(hid, aid, d, division="UCL") == poisoned.predict_ids(hid, aid, d, division="UCL")
    assert clean.predict_ids(hid, aid, d + timedelta(days=100), division="UCL") != poisoned.predict_ids(
        hid, aid, d + timedelta(days=100), division="UCL"
    )  # ...and the poison really is visible once it is in the past


def _cup_only_rows(seed: int = 23) -> list[ClubResult]:
    """European matches of two clubs from a country without league data (rated from these alone)."""
    rng = np.random.default_rng(seed)
    czech = {"CZE/slavia praha": 0.2, "CZE/zlin": -0.6}
    rivals = [team_id("E0", c) for c in _CLUBS] + [team_id("AUT", c) for c in ("Salzburg", "Rapid", "Sturm", "Ried")]
    rows: list[ClubResult] = []
    c = START + timedelta(days=45)
    for k in range(80):
        u, o = list(czech)[k % 2], rivals[(k // 2) % len(rivals)]
        h, a = (u, o) if k % 4 < 2 else (o, u)
        g = czech[u] if h == u else -czech[u]
        rows.append(ClubResult(c, h, a, int(rng.poisson(math.exp(0.3 + g))), int(rng.poisson(math.exp(0.05 - g))), "UCL"))
        c += timedelta(days=11)
    return rows


_CUP_ONLY = ClubPriorConfig(glm_l2_tau=1.0, elo_cup_k=30.0, glm_country_tau=0.5, cup_only_clubs=True)


def test_cup_only_ratings_truncation_and_query_order() -> None:
    rows = _linked_world() + _cup_only_rows()
    full = ClubRatingsIndex(rows, config=_CUP_ONLY)
    days = sorted({r.match_date for r in _cup_only_rows()})
    for d in sorted(random.Random(5).sample(days[len(days) // 3 :], 6), reverse=True):  # latest first
        past_only = ClubRatingsIndex([r for r in rows if r.match_date < d], config=_CUP_ONLY)
        for hid, aid in (("CZE/zlin", team_id("E0", "Alpha")), (team_id("AUT", "Ried"), "CZE/slavia praha")):
            got = full.predict_ids(hid, aid, d, division="UCL")
            assert got is not None and got == past_only.predict_ids(hid, aid, d, division="UCL"), d


def test_cup_only_ratings_ignore_poisoned_future_cup_results() -> None:
    rows = _linked_world() + _cup_only_rows()
    d = sorted({r.match_date for r in _cup_only_rows()})[40]
    poison = [
        ClubResult(d + timedelta(days=k), "CZE/zlin", team_id("E0", "Alpha"), 9, 0, "UCL") for k in range(2, 120, 7)
    ]
    clean = ClubRatingsIndex(rows, config=_CUP_ONLY)
    poisoned = ClubRatingsIndex(rows + poison, config=_CUP_ONLY)
    hid, aid = team_id("E0", "Alpha"), "CZE/zlin"
    poisoned.predict_ids(hid, aid, d + timedelta(days=100), division="UCL")  # warm caches with the poison first
    assert clean.predict_ids(hid, aid, d, division="UCL") == poisoned.predict_ids(hid, aid, d, division="UCL")
    assert clean.predict_ids(hid, aid, d + timedelta(days=100), division="UCL") != poisoned.predict_ids(
        hid, aid, d + timedelta(days=100), division="UCL"
    )


# --- In-play replays: what is shown at minute t is a function of the match up to t only ---------------------------

_REPLAYS = load_bundled_statsbomb_dicts()
_REPLAY_IDS = [b["match_id"] for b in _REPLAYS]


def _replay_at(bundle: dict[str, Any], minute: float | None = None) -> ManagedMatch:
    mm = managed_from_statsbomb_bundle(bundle)
    mm.current_minute = float(mm.total_minutes + mm.added_time) if minute is None else minute
    return mm


def _shown_at(mm: ManagedMatch) -> dict[str, Any]:
    """Everything the app shows for the match at its current minute, scrubbed queries up to it, and queries past it
    (the API takes any minute: they must not know more than the current minute does)."""
    mgr = LiveMatchManager()
    mgr.matches.add(mm)
    t = mm.current_minute
    minutes = (0.0, round(t / 2, 1), t, 95.0, 100.0, 118.0)
    scrubs = [asyncio.run(mgr.query_match_minute(mm.match_id, m)) for m in minutes]
    return {
        "full": mm.to_full_state().model_dump(mode="json"),
        "analytics": mm.to_analytics().model_dump(mode="json"),
        "coach": mm.to_coach_lab("home").model_dump(mode="json"),
        "scrubs": [q.model_dump(mode="json") for q in scrubs if q is not None],
    }


def _poison_future(mm: ManagedMatch) -> None:
    """Rewrite everything after the current minute (the minute must be before 90', so that flipping the match length
    moves no event that has already happened)."""
    t = mm.current_minute
    assert t < 90.0
    nxt = float(math.floor(t) + 1)
    past = [e for e in mm.all_scripted_events if effective_minute(e.minute, e.added_minute, mm.total_minutes) <= t]
    mm.all_scripted_events = past + [
        *(MatchEvent(id=f"poison-g{i}", minute=nxt + i, type="goal", team="away", player="Poison") for i in range(4)),
        MatchEvent(id="poison-r", minute=nxt + 5, type="red_card", team="home", player="Poison"),
    ]
    template = mm.all_scripted_shots[0]
    mm.all_scripted_shots = [s for s in mm.all_scripted_shots if s.minute <= t] + [
        template.model_copy(update={"id": f"poison-s{i}", "minute": nxt + 0.5 * i, "team": "away", "xg": 0.9})
        for i in range(12)
    ]
    poison_counts = {"h_passes": 0, "a_passes": 60, "h_f3": 0, "a_f3": 25, "h_cor": 0, "a_cor": 4}
    mm.minute_telemetry = {k: v for k, v in mm.minute_telemetry.items() if int(k) <= math.floor(t)} | {
        str(k): dict(poison_counts) for k in range(math.floor(t) + 1, 131)
    }
    starters = [p for p in mm.base_roster if p.team == "home" and p.is_starter]
    bench = [p for p in mm.base_roster if p.team == "home" and not p.is_starter]
    if starters and bench:
        mm.substitutions = [s for s in mm.substitutions if float(s["minute"]) <= t] + [
            {"minute": nxt, "team": "home", "player_out": starters[0].name, "player_in": bench[0].name}
        ]
    mm.total_minutes = 90 if mm.total_minutes > 90 else 120
    mm.added_time += 6
    names = [p.name for p in mm.base_roster]
    mm.shootout_takers = {"home": names[:5][::-1], "away": names[-5:]}
    mm.shootout_winner = "away"


@pytest.mark.parametrize("minute", [30.0, 75.0, 89.5])
@pytest.mark.parametrize("bundle", _REPLAYS, ids=_REPLAY_IDS)
def test_replay_at_a_minute_ignores_the_poisoned_future(bundle: dict[str, Any], minute: float) -> None:
    clean = _replay_at(bundle, minute)
    poisoned = _replay_at(bundle, minute)
    _poison_future(poisoned)
    assert _shown_at(poisoned) == _shown_at(clean)


_STOPPAGE_REPLAYS = [b for b in _REPLAYS if int(b["total_minutes"]) == 90 and int(b["added_time"]) >= 3]


@pytest.mark.parametrize("bundle", _STOPPAGE_REPLAYS, ids=[b["match_id"] for b in _STOPPAGE_REPLAYS])
def test_replay_in_stoppage_time_ignores_how_long_the_stoppage_really_ran(bundle: dict[str, Any]) -> None:
    """Midway through the second half's stoppage the model expects more to come (`expected_stoppage`), never the
    stoppage actually played nor what happens in it: the result is not settled before the real final whistle."""
    t = 92.5
    clean = _replay_at(bundle, t)
    poisoned = _replay_at(bundle, t)
    poisoned.added_time += 6
    poisoned.all_scripted_events = [
        *(e for e in poisoned.all_scripted_events if effective_minute(e.minute, e.added_minute, 90) <= t),
        MatchEvent(id="poison-late", minute=90.0, added_minute=4, type="goal", team="away", player="Poison"),
    ]
    assert _shown_at(poisoned) == _shown_at(clean)
    assert clean.snapshot().query.phi_time > 0


@pytest.mark.parametrize("bundle", _REPLAYS, ids=_REPLAY_IDS)
def test_replay_ribbon_is_never_rewritten_later(bundle: dict[str, Any]) -> None:
    then, final = _replay_at(bundle, 60.0), _replay_at(bundle)
    ribbon_then, markers_then = then.snapshot().ribbon_and_markers
    ribbon_final, markers_final = final.snapshot().ribbon_and_markers
    assert [p for p in ribbon_final if p.minute <= 60.0] == ribbon_then
    assert markers_final[: len(markers_then)] == markers_then
    # the match's real length and stoppage stay out of the summary until they are known
    summary = then.to_summary()
    assert (summary.total_minutes, summary.added_time) == then.clock_at(0.0)
