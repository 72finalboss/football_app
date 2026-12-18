"""Exploratory data report (plan 07, item 12): what the data behind the fit and the holdouts look like.

Writes `backend/reports/eda.md` from the caches the fit and the holdout report fill (run those first):
- the StatsBomb matches (training, holdout, club holdout): results, goals, stoppage, goal timing, shots, by competition;
- the training vs holdout mix: club / international, draw share, the priors used;
- the ESPN scoreboards of the feed replay (2024/25, 2025/26): goals, stoppage and goal timing by competition;
- missing values: shots without a location (StatsBomb), shot counts (football-data.co.uk), feed team names the ratings
  data don't resolve.

    python scripts/eda_report.py [--workers 6]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "scripts"))

import espn_scoreboards as es  # noqa: E402
import fit_and_backtest as fb  # noqa: E402
import holdout_report as hr  # noqa: E402

from app.engine.club_ratings import ALL_DIVISIONS  # noqa: E402
from app.engine.competitions import (  # noqa: E402
    by_slug,
    club_division,
    is_club_rating_competition,
    is_national_team_competition,
)
from app.engine.fitted_params import reload_fitted_params  # noqa: E402
from app.services.prospective_ledger import parse_espn_kickoff  # noqa: E402

OUT = BACKEND / "reports" / "eda.md"
SEASON_SPLIT = date(2025, 8, 1)  # ESPN: 2024/25 before, 2025/26 from


def _match_facts(meta: dict[str, Any]) -> dict[str, Any]:
    """What the report needs from one StatsBomb match (`fit_and_backtest.extract_compact_match`)."""
    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        res = fb.extract_compact_match(client, meta)
    sn = res["snapshot"]
    return {
        "label": meta["_comp_label"],
        "split": meta["_split"],
        "national": int(meta["_comp_id"]) in fb.NATIONAL_TEAM_CIDS,
        "ft": (int(sn["ft_h"]), int(sn["ft_a"])),
        "p1_extra": float(res["p1_extra"]),
        "p2_extra": float(res["p2_extra"]),
        "bins_5m": res["bins_5m"].tolist(),
        "stop_1h": float(res["stop_1h_goals"]),
        "stop_2h": float(res["stop_2h_goals"]),
        "shots": len(res["shot_rows"]) + res["pen_attempts"] + res["shots_without_location"],
        "shots_without_location": res["shots_without_location"],
        "extra_time": bool(res["has_et"]),
    }


def statsbomb_facts(workers: int) -> list[dict[str, Any]]:
    seasons = [*fb.CORPUS_SEASONS, *((c, s, lab, hr.CLUB_HOLDOUT_SPLIT) for c, s, lab in hr.CLUB_HOLDOUT)]
    metas: list[dict[str, Any]] = []
    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        for cid, sid, label, split in seasons:
            for m in fb.read_cached_json(client, f"matches/{cid}/{sid}.json"):
                m["_comp_id"], m["_season_id"], m["_comp_label"], m["_split"] = cid, sid, label, split
                metas.append(m)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_match_facts, metas, chunksize=4))


def _pct(num: float, den: float, nd: int = 1) -> str:
    return f"{100.0 * num / den:.{nd}f}%" if den else "—"


def _timing(bins: np.ndarray, stop_1h: float, stop_2h: float) -> tuple[str, str, str]:
    """(40'-45' incl. first-half stoppage, 75'-90' incl. second-half stoppage, second-half stoppage) as shares of all
    regulation goals."""
    total = float(bins.sum() + stop_1h + stop_2h)
    return (
        _pct(bins[8] + stop_1h, total),
        _pct(bins[15:].sum() + stop_2h, total),
        _pct(stop_2h, total),
    )


def _results_cells(fts: Sequence[tuple[int, int]]) -> list[str]:
    n = len(fts)
    goals = sum(h + a for h, a in fts)
    return [
        str(n),
        f"{goals / n:.2f}" if n else "—",
        _pct(sum(h > a for h, a in fts), n, 0),
        _pct(sum(h == a for h, a in fts), n, 0),
        _pct(sum(h < a for h, a in fts), n, 0),
    ]


def statsbomb_section(facts: list[dict[str, Any]]) -> list[str]:
    out = [
        "## StatsBomb matches by competition",
        "",
        "Goals and results are at 90' (stoppage included). Stoppage is the time played after 45' and 90' (StatsBomb "
        "event clock). Goal timing is a share of all regulation goals.",
        "",
        "| Competition | Split | Matches | Goals / match | Home | Draw | Away | 1st-half stoppage | 2nd-half stoppage "
        "| Goals 40'–45'+ | Goals 75'–90'+ | Goals in 90'+ | Shots / match | Shots without location | Extra time |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    by_label: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for f in facts:
        by_label[f["label"]].append(f)
    for label, fs in by_label.items():
        bins = np.sum([f["bins_5m"] for f in fs], axis=0)
        t = _timing(bins, sum(f["stop_1h"] for f in fs), sum(f["stop_2h"] for f in fs))
        out.append(
            "| "
            + " | ".join(
                [
                    label,
                    fs[0]["split"],
                    *_results_cells([f["ft"] for f in fs]),
                    f"{np.mean([f['p1_extra'] for f in fs]):.1f}'",
                    f"{np.mean([f['p2_extra'] for f in fs]):.1f}'",
                    *t,
                    f"{np.mean([f['shots'] for f in fs]):.1f}",
                    str(sum(f["shots_without_location"] for f in fs)),
                    str(sum(f["extra_time"] for f in fs)),
                ]
            )
            + " |"
        )
    return out


def mix_section(facts: list[dict[str, Any]]) -> list[str]:
    fp = reload_fitted_params()
    sources: dict[str, Counter[str]] = defaultdict(Counter)
    for key, n in fp.prior_sources.items():
        src, _, split = key.rpartition(":")
        sources[split][src] += int(n)
    out = [
        "## Training vs holdout mix",
        "",
        "Priors: the pre-match prior each match got in the fit (`prior_sources` in `calibrated_params.json`; the club "
        "holdout's come from the holdout report).",
        "",
        "| Split | Matches | National teams | Goals / match | Draws | Extra time | Priors |",
        "|---|---|---|---|---|---|---|",
    ]
    for split in dict.fromkeys(f["split"] for f in facts):
        fs = [f for f in facts if f["split"] == split]
        n = len(fs)
        pri = ", ".join(f"{k} {v}" for k, v in sources.get(split, Counter()).most_common()) or "—"
        out.append(
            f"| {split} | {n} | {_pct(sum(f['national'] for f in fs), n, 0)} | "
            f"{sum(sum(f['ft']) for f in fs) / n:.2f} | {_pct(sum(f['ft'][0] == f['ft'][1] for f in fs), n, 0)} | "
            f"{sum(f['extra_time'] for f in fs)} | {pri} |"
        )
    return out


def _season(d: date) -> str:
    return "2024/25" if d < SEASON_SPLIT else "2025/26"


def espn_section() -> tuple[list[str], list[tuple[str, dict[str, Any]]]]:
    """The feed replay's ESPN matches by competition and season, and every kept (slug, event)."""
    kept: dict[str, tuple[str, dict[str, Any], es.RegulationMatch]] = {}
    skipped: Counter[tuple[str, str, str]] = Counter()  # (slug, season, reason)
    seen: set[str] = set()
    for path in es.scoreboard_files(es.months(es.REPLAY_FIRST_MONTH, es.REPLAY_LAST_MONTH)):
        slug = path.parent.name
        for event in json.loads(path.read_text(encoding="utf-8")).get("events") or []:
            eid = str(event.get("id"))
            if eid in seen:
                continue
            seen.add(eid)
            match = es.regulation_match(slug, event)
            if isinstance(match, str):
                kickoff = parse_espn_kickoff(event.get("date"))
                skipped[(slug, _season(kickoff.date()) if kickoff else "?", match)] += 1
            else:
                kept[eid] = (slug, event, match)
    rows: dict[tuple[str, str], list[tuple[dict[str, Any], es.RegulationMatch]]] = defaultdict(list)
    for slug, event, match in kept.values():
        season = _season(match.fixture.kickoff_utc.date())
        rows[(slug, season)].append((event, match))
        rows[("all", season)].append((event, match))
    out = [
        "## ESPN scoreboards (feed replay) by competition",
        "",
        "Finished matches whose listed goals give their 90' score. Second-half stoppage: from the final clock (\"90'+k'\" "
        "= k − 0.5 minutes), where recorded. A goal at \"45'+k'\" is first-half stoppage, \"90'+k'\" second-half.",
        "",
        "| Competition | Season | Matches | Goals / match | Home | Draw | Away | 2nd-half stoppage (recorded) "
        "| Goals 40'–45'+ | Goals 75'–90'+ | Goals in 90'+ | Left out: goals don't give the score |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for (slug, season), ms in sorted(rows.items(), key=lambda kv: (kv[0][0] == "all", kv[0][0], kv[0][1])):
        bins = np.zeros(18)
        stop_1h = stop_2h = 0.0
        for _ev, m in ms:
            for e in m.events:
                if e.type != "goal":
                    continue
                band = es.goal_band(e)
                if band == "stoppage_1h":
                    stop_1h += 1
                elif band == "stoppage_2h":
                    stop_2h += 1
                else:
                    bins[int(band)] += 1
        stoppage = [s for ev, _m in ms if (s := es.final_stoppage(ev)) is not None]
        left = sum(
            v
            for (sl, se, why), v in skipped.items()
            if why == "details_do_not_give_the_score" and se == season and slug in ("all", sl)
        )
        out.append(
            "| "
            + " | ".join(
                [
                    "**all**" if slug == "all" else slug,
                    season,
                    *_results_cells([m.result for _ev, m in ms]),
                    f"{np.mean(stoppage):.1f}' ({len(stoppage)})" if stoppage else "—",
                    *_timing(bins, stop_1h, stop_2h),
                    str(left),
                ]
            )
            + " |"
        )
    return out, [(slug, event) for slug, event, _m in kept.values()]


def football_data_section() -> list[str]:
    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        results = fb.ensure_cached_football_data(client)
    by_div: dict[str, list[Any]] = defaultdict(list)
    for r in results:
        by_div[r.division].append(r)
    out = [
        "## football-data.co.uk results: missing shot counts",
        "",
        "The club ratings' shot form uses all shots (HS / AS); shots on target (HST / AST) are reported as well.",
        "",
        "| Division | Country | Matches | From | To | Without shots | Without shots on target |",
        "|---|---|---|---|---|---|---|",
    ]
    for div in sorted(by_div):
        rs = by_div[div]
        out.append(
            f"| {div} | {ALL_DIVISIONS.get(div, ('?',))[0]} | {len(rs)} | {min(r.match_date for r in rs)} | "
            f"{max(r.match_date for r in rs)} | {_pct(sum(r.shot_pair('shots') is None for r in rs), len(rs))} | "
            f"{_pct(sum(r.shot_pair('sot') is None for r in rs), len(rs))} |"
        )
    return out


def unresolved_section(events: list[tuple[str, dict[str, Any]]]) -> list[str]:
    """Feed matches of rated competitions that get the league-average fallback: which team names the ratings data
    don't resolve, and which resolve but have too few matches to be rated."""
    fixtures, _ = hr.load_replay_fixtures()
    prior = hr.served_prior()
    matches = asyncio.run(hr.replay_matches(fixtures, prior))
    club, intl = prior.club.current, prior.intl.current
    unresolved: dict[str, Counter[str]] = defaultdict(Counter)
    resolved_unrated: Counter[str] = Counter()
    fallback_by_comp: Counter[str] = Counter()
    total_by_comp: Counter[str] = Counter()
    for f, m in zip(fixtures, matches, strict=True):
        rated = is_club_rating_competition(f.slug) or is_national_team_competition(f.slug)
        if not rated:
            continue
        total_by_comp[f.slug] += 1
        if m.prior_source != "fallback":
            continue
        fallback_by_comp[f.slug] += 1
        division = club_division(f.slug)
        country = ALL_DIVISIONS[division][0] if division in ALL_DIVISIONS else None
        ok: dict[str, bool] = {}
        for team in (f.home, f.away):
            spellings = [n for n in (team.name, team.alt_name) if n]
            if is_national_team_competition(f.slug):
                ok[team.name] = intl is not None and any(intl.resolve(n) for n in spellings)
            else:
                ok[team.name] = club is not None and any(club.resolve(n, country) for n in spellings)
        for name, resolved in ok.items():
            if not resolved:
                unresolved[f.slug][name] += 1
            elif all(ok.values()):
                resolved_unrated[name] += 1  # both resolve, yet the match is not rated
    out = [
        "## Feed team names the ratings data don't resolve",
        "",
        "ESPN replay matches of competitions the ratings cover (club leagues and cups with football-data.co.uk or "
        "European cup data, national teams) that got the league-average fallback. Competitions the club ratings don't "
        "cover (the Saudi and Australian leagues, the Libertadores, Sudamericana, AFC and CONCACAF cups) are left out: "
        "there the fallback is expected.",
        "",
        "| Competition | Matches | Fallback | Unresolved names (matches) |",
        "|---|---|---|---|",
    ]
    for slug in sorted(total_by_comp, key=lambda s: -fallback_by_comp[s]):
        if not fallback_by_comp[slug]:
            continue
        names = ", ".join(f"{n} ({c})" for n, c in unresolved[slug].most_common(8)) or "—"
        hit = by_slug(slug)
        label = f"{slug} ({hit.label_en})" if hit and hit.label_en else slug
        out.append(f"| {label} | {total_by_comp[slug]} | {fallback_by_comp[slug]} | {names} |")
    if resolved_unrated:
        out += [
            "",
            "Both names resolve, yet the match got the fallback (for example a club with no rated result before "
            "kick-off): " + ", ".join(f"{n} ({c})" for n, c in resolved_unrated.most_common(12)) + ".",
        ]
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    print("StatsBomb matches...", flush=True)
    facts = statsbomb_facts(args.workers)
    print("ESPN scoreboards...", flush=True)
    espn, events = espn_section()
    print("football-data.co.uk...", flush=True)
    fd = football_data_section()
    print("Feed team names (builds the ratings indexes)...", flush=True)
    names = unresolved_section(events)
    lines = [
        "# Data report",
        "",
        "Generated by `scripts/eda_report.py` from the local caches of the fit and the holdout report (plan 07, item "
        "12). Nothing here chose a setting.",
        "",
        *statsbomb_section(facts),
        "",
        *mix_section(facts),
        "",
        *espn,
        "",
        *fd,
        "",
        *names,
        "",
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
