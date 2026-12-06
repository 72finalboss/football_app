"""Exact 5-Taker Poisson-Binomial + GK Save% + Sudden-Death Markov Penalty Shootout Solver."""

from __future__ import annotations

import numpy as np

from app.schemas.analytics_schema import PenaltyShootoutDetail, PenaltyTakerEntry
from app.schemas.match_schema import PlayerProfile, TeamSide

BASELINE_GK_PENALTY_SAVE_PCT: float = 0.18


def _poisson_binomial_pmf(probs: list[float]) -> np.ndarray:
    """Exact dynamic programming PMF of sum of K independent non-identical Bernoulli kicks."""
    dp = np.zeros(len(probs) + 1, dtype=np.float64)
    dp[0] = 1.0
    for p in probs:
        pc = max(0.01, min(0.99, float(p)))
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
    fallback_home_skill: float = 0.515,
    shootout_takers_override: dict[str, list[str]] | None = None,
) -> PenaltyShootoutDetail:
    """
    Compute exact shootout win probabilities from the 5 best on-pitch takers per team,
    adjusted for opposing Goalkeeper penalty-save percentage, plus exact sudden-death Markov chain.
    """
    if not roster or not any(p.team == "home" for p in roster) or not any(p.team == "away" for p in roster):
        p_h = round(max(0.20, min(0.80, float(fallback_home_skill))), 5)
        return PenaltyShootoutDetail(
            home_shootout_win_prob=p_h,
            away_shootout_win_prob=round(1.0 - p_h, 5),
            sudden_death_prob=0.22,
            source="prior_skill_fallback",
        )

    pref_h = (shootout_takers_override or {}).get("home")
    pref_a = (shootout_takers_override or {}).get("away")
    h_takers, h_gk, h_sd = _select_side_takers_and_gk(roster, "home", pref_h)
    a_takers, a_gk, a_sd = _select_side_takers_and_gk(roster, "away", pref_a)

    h_gk_save = h_gk.gk_penalty_save_pct if h_gk else BASELINE_GK_PENALTY_SAVE_PCT
    a_gk_save = a_gk.gk_penalty_save_pct if a_gk else BASELINE_GK_PENALTY_SAVE_PCT

    def _eff_conv(base_p: float, opp_gk_save: float) -> float:
        adj = base_p * ((1.0 - opp_gk_save) / (1.0 - BASELINE_GK_PENALTY_SAVE_PCT))
        return max(0.38, min(0.95, adj))

    h_entries: list[PenaltyTakerEntry] = []
    h_probs: list[float] = []
    for idx, pl in enumerate(h_takers, 1):
        eff = _eff_conv(pl.penalty_conversion, a_gk_save)
        h_probs.append(eff)
        h_entries.append(
            PenaltyTakerEntry(
                order=idx,
                player=pl.name,
                position=pl.position,
                base_conversion=round(pl.penalty_conversion, 3),
                effective_conversion=round(eff, 3),
            )
        )

    a_entries: list[PenaltyTakerEntry] = []
    a_probs: list[float] = []
    for idx, pl in enumerate(a_takers, 1):
        eff = _eff_conv(pl.penalty_conversion, h_gk_save)
        a_probs.append(eff)
        a_entries.append(
            PenaltyTakerEntry(
                order=idx,
                player=pl.name,
                position=pl.position,
                base_conversion=round(pl.penalty_conversion, 3),
                effective_conversion=round(eff, 3),
            )
        )

    # Pad to 5 kicks if short squad
    while len(h_probs) < 5:
        h_probs.append(0.74)
    while len(a_probs) < 5:
        a_probs.append(0.74)

    pmf_h = _poisson_binomial_pmf(h_probs[:5])
    pmf_a = _poisson_binomial_pmf(a_probs[:5])
    joint_5 = np.outer(pmf_h, pmf_a)

    p_home_5 = float(np.tril(joint_5, k=-1).sum())
    p_tie_5 = float(np.trace(joint_5))
    p_away_5 = float(np.triu(joint_5, k=1).sum())

    # Sudden-death Markov stationary win probability from kick 6 onward
    sd_h = float(np.mean([_eff_conv(p.penalty_conversion, a_gk_save) for p in h_sd])) if h_sd else 0.72
    sd_a = float(np.mean([_eff_conv(p.penalty_conversion, h_gk_save) for p in a_sd])) if a_sd else 0.72
    h_adv_step = sd_h * (1.0 - sd_a)
    a_adv_step = (1.0 - sd_h) * sd_a
    denom = h_adv_step + a_adv_step
    p_home_given_sd = (h_adv_step / denom) if denom > 1e-9 else 0.5

    p_home_total = max(0.05, min(0.95, p_home_5 + p_tie_5 * p_home_given_sd))
    p_away_total = max(0.05, min(0.95, p_away_5 + p_tie_5 * (1.0 - p_home_given_sd)))
    norm = p_home_total + p_away_total
    p_home_total /= norm
    p_away_total /= norm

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
