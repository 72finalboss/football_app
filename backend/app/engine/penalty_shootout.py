"""Exact 5-Taker Poisson-Binomial + GK Save% + Sudden-Death Markov Penalty Shootout Solver."""

from __future__ import annotations

import numpy as np

from app.engine.calibration_loader import get_calibrated_params
from app.schemas.analytics_schema import PenaltyShootoutDetail, PenaltyTakerEntry
from app.schemas.match_schema import PlayerProfile, TeamSide


def shootout_rates() -> tuple[float, float, float]:
    """(shoot-out kick conversion, keeper save share in shoot-outs, in-game penalty conversion), all fitted on the
    StatsBomb training matches."""
    cal = get_calibrated_params()
    so = cal["shootout"]
    return (
        float(so["conversion_rate"]),
        float(so["keeper_save_share"]),
        float(cal["shot_xg_logistic"]["penalty_conversion_rate"]),
    )


def _poisson_binomial_pmf(probs: list[float]) -> np.ndarray:
    """Exact dynamic programming PMF of sum of K independent non-identical Bernoulli kicks."""
    dp = np.zeros(len(probs) + 1, dtype=np.float64)
    dp[0] = 1.0
    for p in probs:
        pc = float(p)
        next_dp = np.zeros_like(dp)
        next_dp[:-1] += dp[:-1] * (1.0 - pc)
        next_dp[1:] += dp[:-1] * pc
        dp = next_dp
    return dp


def _select_side_takers_and_gk(
    roster: list[PlayerProfile],
    side: TeamSide,
    preferred_order: list[str] | None = None,
) -> tuple[list[PlayerProfile], PlayerProfile | None, list[PlayerProfile]]:
    """Select active on-pitch GK, top 5 penalty takers, and remaining sudden-death takers."""
    side_on_pitch = [p for p in roster if p.team == side and p.is_on_pitch]
    if not side_on_pitch:
        side_on_pitch = [p for p in roster if p.team == side and p.is_starter]

    gks = [p for p in side_on_pitch if p.position == "GK"]
    gk = gks[0] if gks else None
    outfield = [p for p in side_on_pitch if p.position != "GK"] or side_on_pitch

    ordered: list[PlayerProfile] = []
    used_ids: set[str] = set()
    if preferred_order:
        by_name = {p.name.lower(): p for p in outfield}
        for nm in preferred_order:
            cand = by_name.get(nm.lower())
            if cand and cand.player_id not in used_ids:
                ordered.append(cand)
                used_ids.add(cand.player_id)
                if len(ordered) == 5:
                    break

    remaining_sorted = sorted(
        [p for p in outfield if p.player_id not in used_ids],
        key=lambda p: (p.penalty_conversion, p.xg_per90),
        reverse=True,
    )
    takers_5 = (ordered + remaining_sorted)[:5]
    chosen_ids = {p.player_id for p in takers_5}
    sudden_death_pool = [p for p in outfield if p.player_id not in chosen_ids] or takers_5
    return takers_5, gk, sudden_death_pool


def compute_markov_penalty_shootout(
    roster: list[PlayerProfile] | None,
    fallback_home_skill: float = 0.5,
    shootout_takers_override: dict[str, list[str]] | None = None,
) -> PenaltyShootoutDetail:
    """
    Shoot-out win probabilities from the 5 best on-pitch takers per team (exact Poisson-binomial over the 5 rounds)
    plus sudden death. A taker's kick = fitted shoot-out conversion x (his penalty conversion / mean in-game
    conversion) x (opposing keeper's non-save rate / mean non-save rate); with no roster every kick is the fitted
    shoot-out rate, so the teams are level and `fallback_home_skill` (a user input, 0.5 by default) is used.
    """
    so_conv, so_save, pen_mean = shootout_rates()

    if not roster or not any(p.team == "home" for p in roster) or not any(p.team == "away" for p in roster):
        pmf = _poisson_binomial_pmf([so_conv] * 5)
        p_h = round(float(fallback_home_skill), 5)
        return PenaltyShootoutDetail(
            home_shootout_win_prob=p_h,
            away_shootout_win_prob=round(1.0 - p_h, 5),
            sudden_death_prob=round(float(np.sum(pmf * pmf)), 5),
            source="prior_skill_fallback",
        )

    pref_h = (shootout_takers_override or {}).get("home")
    pref_a = (shootout_takers_override or {}).get("away")
    h_takers, h_gk, h_sd = _select_side_takers_and_gk(roster, "home", pref_h)
    a_takers, a_gk, a_sd = _select_side_takers_and_gk(roster, "away", pref_a)

    h_gk_save = h_gk.gk_penalty_save_pct if h_gk else so_save
    a_gk_save = a_gk.gk_penalty_save_pct if a_gk else so_save

    def _eff_conv(base_p: float, opp_gk_save: float) -> float:
        # relative taker skill and relative keeper skill on the shoot-out base rate (a probability: at most 1)
        return min(1.0, so_conv * (base_p / pen_mean) * ((1.0 - opp_gk_save) / (1.0 - so_save)))

    def _entries(takers: list[PlayerProfile], opp_save: float) -> tuple[list[PenaltyTakerEntry], list[float]]:
        entries: list[PenaltyTakerEntry] = []
        probs: list[float] = []
        for idx, pl in enumerate(takers, 1):
            eff = _eff_conv(pl.penalty_conversion, opp_save)
            probs.append(eff)
            entries.append(
                PenaltyTakerEntry(
                    order=idx,
                    player=pl.name,
                    position=pl.position,
                    base_conversion=round(pl.penalty_conversion, 3),
                    effective_conversion=round(eff, 3),
                )
            )
        return entries, probs

    h_entries, h_probs = _entries(h_takers, a_gk_save)
    a_entries, a_probs = _entries(a_takers, h_gk_save)

    # Fewer than 5 outfield players listed: the missing kicks are average shoot-out kicks
    h_probs += [so_conv] * (5 - len(h_probs))
    a_probs += [so_conv] * (5 - len(a_probs))

    pmf_h = _poisson_binomial_pmf(h_probs[:5])
    pmf_a = _poisson_binomial_pmf(a_probs[:5])
    joint_5 = np.outer(pmf_h, pmf_a)

    p_home_5 = float(np.tril(joint_5, k=-1).sum())
    p_tie_5 = float(np.trace(joint_5))
    p_away_5 = float(np.triu(joint_5, k=1).sum())

    # Sudden death: each round is decided when exactly one side scores
    sd_h = float(np.mean([_eff_conv(p.penalty_conversion, a_gk_save) for p in h_sd])) if h_sd else so_conv
    sd_a = float(np.mean([_eff_conv(p.penalty_conversion, h_gk_save) for p in a_sd])) if a_sd else so_conv
    h_adv_step = sd_h * (1.0 - sd_a)
    a_adv_step = (1.0 - sd_h) * sd_a
    denom = h_adv_step + a_adv_step
    p_home_given_sd = (h_adv_step / denom) if denom > 1e-12 else 0.5

    p_home_total = p_home_5 + p_tie_5 * p_home_given_sd
    p_away_total = p_away_5 + p_tie_5 * (1.0 - p_home_given_sd)

    return PenaltyShootoutDetail(
        home_shootout_win_prob=round(p_home_total, 5),
        away_shootout_win_prob=round(p_away_total, 5),
        sudden_death_prob=round(p_tie_5, 5),
        home_gk_name=h_gk.name if h_gk else "Home GK",
        away_gk_name=a_gk.name if a_gk else "Away GK",
        home_gk_save_pct=round(h_gk_save, 3),
        away_gk_save_pct=round(a_gk_save, 3),
        home_takers=h_entries,
        away_takers=a_entries,
        source="markov_5taker",
    )
