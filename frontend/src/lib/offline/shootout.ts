// Offline mirror of backend app/engine/penalty_shootout.py: the 5 best on-pitch takers per team (exact
// Poisson-binomial over the 5 rounds) plus sudden death; with no squads, the user's home skill.
import type { PenaltyShootoutDetail, PenaltyTakerEntry, PlayerProfile, TeamSide } from "@/types/match";
import CAL from "./calibrated_params.json";
import { pyRound } from "./pyformat";

/** Real shoot-out kickers in kick order, per side (backend ManagedMatch.shootout_takers). */
export type ShootoutTakers = Partial<Record<TeamSide, string[]>>;

const SO_CONV: number = CAL.shootout.conversion_rate;
const SO_SAVE: number = CAL.shootout.keeper_save_share;
const PEN_MEAN: number = CAL.shot_xg_logistic.penalty_conversion_rate;

function poissonBinomialPmf(probs: readonly number[]): number[] {
  let dp = Array<number>(probs.length + 1).fill(0);
  dp[0] = 1;
  for (const p of probs) {
    const next = Array<number>(dp.length).fill(0);
    for (let i = 0; i < dp.length - 1; i++) next[i] += dp[i] * (1 - p);
    for (let i = 0; i < dp.length - 1; i++) next[i + 1] += dp[i] * p;
    dp = next;
  }
  return dp;
}

/** backend _select_side_takers_and_gk: the on-pitch keeper, the top 5 takers and the sudden-death pool. */
function selectSide(
  roster: readonly PlayerProfile[],
  side: TeamSide,
  preferred: readonly string[] | undefined
): [PlayerProfile[], PlayerProfile | null, PlayerProfile[]] {
  let onPitch = roster.filter((p) => p.team === side && p.is_on_pitch);
  if (onPitch.length === 0) onPitch = roster.filter((p) => p.team === side && p.is_starter);
  const gk = onPitch.find((p) => p.position === "GK") ?? null;
  const outfieldOnly = onPitch.filter((p) => p.position !== "GK");
  const outfield = outfieldOnly.length > 0 ? outfieldOnly : onPitch;

  const ordered: PlayerProfile[] = [];
  const used = new Set<string>();
  if (preferred && preferred.length > 0) {
    // backend {p.name.lower(): p}: the last player of a name wins
    const byName = new Map<string, PlayerProfile>();
    for (const p of outfield) byName.set(p.name.toLowerCase(), p);
    for (const nm of preferred) {
      const cand = byName.get(nm.toLowerCase());
      if (cand && !used.has(cand.player_id)) {
        ordered.push(cand);
        used.add(cand.player_id);
        if (ordered.length === 5) break;
      }
    }
  }
  // sorted(..., key=(penalty_conversion, xg_per90), reverse=True): stable, ties keep the squad order
  const rest = outfield
    .filter((p) => !used.has(p.player_id))
    .map((p, i) => ({ p, i }))
    .sort((a, b) => b.p.penalty_conversion - a.p.penalty_conversion || b.p.xg_per90 - a.p.xg_per90 || a.i - b.i)
    .map(({ p }) => p);
  const takers5 = [...ordered, ...rest].slice(0, 5);
  const chosen = new Set(takers5.map((p) => p.player_id));
  const pool = outfield.filter((p) => !chosen.has(p.player_id));
  return [takers5, gk, pool.length > 0 ? pool : takers5];
}

export function markovShootout(
  roster: readonly PlayerProfile[] | null | undefined,
  fallbackHomeSkill = 0.5,
  takersOverride: ShootoutTakers | null = null
): PenaltyShootoutDetail {
  if (!roster || !roster.some((p) => p.team === "home") || !roster.some((p) => p.team === "away")) {
    const pmf = poissonBinomialPmf([SO_CONV, SO_CONV, SO_CONV, SO_CONV, SO_CONV]);
    const pH = pyRound(fallbackHomeSkill, 5);
    return {
      home_shootout_win_prob: pH,
      away_shootout_win_prob: pyRound(1 - pH, 5),
      sudden_death_prob: pyRound(
        pmf.reduce((acc, p) => acc + p * p, 0),
        5
      ),
      home_gk_name: "",
      away_gk_name: "",
      home_gk_save_pct: 0.18,
      away_gk_save_pct: 0.18,
      home_takers: [],
      away_takers: [],
      source: "prior_skill_fallback",
    };
  }

  const [hTakers, hGk, hSd] = selectSide(roster, "home", takersOverride?.home);
  const [aTakers, aGk, aSd] = selectSide(roster, "away", takersOverride?.away);
  const hGkSave = hGk ? hGk.gk_penalty_save_pct : SO_SAVE;
  const aGkSave = aGk ? aGk.gk_penalty_save_pct : SO_SAVE;

  // relative taker skill and relative keeper skill on the shoot-out base rate (a probability: at most 1)
  const effConv = (baseP: number, oppSave: number) =>
    Math.min(1, SO_CONV * (baseP / PEN_MEAN) * ((1 - oppSave) / (1 - SO_SAVE)));

  const entries = (takers: PlayerProfile[], oppSave: number): [PenaltyTakerEntry[], number[]] => {
    const out: PenaltyTakerEntry[] = [];
    const probs: number[] = [];
    takers.forEach((pl, i) => {
      const eff = effConv(pl.penalty_conversion, oppSave);
      probs.push(eff);
      out.push({
        order: i + 1,
        player: pl.name,
        position: pl.position,
        base_conversion: pyRound(pl.penalty_conversion, 3),
        effective_conversion: pyRound(eff, 3),
      });
    });
    return [out, probs];
  };
  const [hEntries, hProbs] = entries(hTakers, aGkSave);
  const [aEntries, aProbs] = entries(aTakers, hGkSave);
  // fewer than 5 outfield players listed: the missing kicks are average shoot-out kicks
  while (hProbs.length < 5) hProbs.push(SO_CONV);
  while (aProbs.length < 5) aProbs.push(SO_CONV);

  const pmfH = poissonBinomialPmf(hProbs.slice(0, 5));
  const pmfA = poissonBinomialPmf(aProbs.slice(0, 5));
  // numpy np.tril(k=-1).sum() / np.trace / np.triu(k=1).sum() sum row by row
  let pHome5 = 0;
  let pTie5 = 0;
  let pAway5 = 0;
  for (let i = 0; i < pmfH.length; i++) {
    for (let j = 0; j < pmfA.length; j++) {
      const v = pmfH[i] * pmfA[j];
      if (i > j) pHome5 += v;
      else if (i < j) pAway5 += v;
    }
  }
  for (let i = 0; i < pmfH.length; i++) pTie5 += pmfH[i] * pmfA[i];

  const mean = (xs: number[]) => xs.reduce((a, b) => a + b, 0) / xs.length;
  const sdH = hSd.length > 0 ? mean(hSd.map((p) => effConv(p.penalty_conversion, aGkSave))) : SO_CONV;
  const sdA = aSd.length > 0 ? mean(aSd.map((p) => effConv(p.penalty_conversion, hGkSave))) : SO_CONV;
  const hAdv = sdH * (1 - sdA);
  const aAdv = (1 - sdH) * sdA;
  const denom = hAdv + aAdv;
  const pHomeGivenSd = denom > 1e-12 ? hAdv / denom : 0.5;

  return {
    home_shootout_win_prob: pyRound(pHome5 + pTie5 * pHomeGivenSd, 5),
    away_shootout_win_prob: pyRound(pAway5 + pTie5 * (1 - pHomeGivenSd), 5),
    sudden_death_prob: pyRound(pTie5, 5),
    home_gk_name: hGk ? hGk.name : "Home GK",
    away_gk_name: aGk ? aGk.name : "Away GK",
    home_gk_save_pct: pyRound(hGkSave, 3),
    away_gk_save_pct: pyRound(aGkSave, 3),
    home_takers: hEntries,
    away_takers: aEntries,
    source: "markov_5taker",
  };
}
