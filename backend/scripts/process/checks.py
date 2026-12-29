"""Step 2: is the raw data what the models assume it is, and where does every row that is not used go?

Two kinds of result:
- a *rule* that every row must pass. A row that breaks one stops the process, unless `known_issues.json` lists it
  together with what is done about it;
- *counts* of what is normal but has to be known: rows left out and why, missing shot counts, own goals.
"""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from statistics import fmean, stdev
from typing import Any

import compare_ml_algorithms as cm
import holdout_report as hr

from app.engine.club_ratings import EXTRA_LEAGUES, ClubPriorConfig, ClubResult, FootballDataRow
from app.engine.fitted_params import get_fitted_params
from process.common import BACKEND, StepFailed, table, write_report
from process.statsbomb_check import check_statsbomb_match

CACHE = BACKEND / ".statsbomb_cache"
KNOWN = Path(__file__).with_name("known_issues.json")
FIRST_SEASON, LAST_SEASON = cm.TRAIN_START.year, cm.TEST_END.year - 1  # start years of the seasons the comparison uses

PINNACLE, AVERAGE = ("PSCH", "PSCD", "PSCA"), ("AvgCH", "AvgCD", "AvgCA")  # closing odds of one bookmaker, and the average of many
JUMP = 0.2  # a season-to-season change of a division's average shot count this large is looked at

RULES: dict[str, str] = {
    "no_teams": "A dated line has no team names under the expected column names",
    "bad_date": "A line has team names but no valid date",
    "no_score": "A line has teams and a date but no final score",
    "outside_season": "A match is dated outside its season's file (July to June; to the end of August for 2019/20)",
    "broken_text": "A team name contains characters that could not be read",
    "impossible_score": "Final goals are negative, not whole, or more than 10",
    "impossible_shots": "A shot count is negative, not a whole number, or more than 60",
    "on_target_over_shots": "More shots on target than shots",
    "half_time_over_full_time": "More goals at half-time than at full-time",
    "result_mismatch": "The file's own result column disagrees with the score",
    "duplicate_match": "The same two teams are listed twice on one date",
    "team_twice_in_a_day": "A team plays two matches on one date",
    "odds_margin": "The closing odds imply probabilities that add up to less than 98% or more than 125%",
    "shot_count_jump": "A division's average shots or shots on target change by 20% or more from one season to the next",
    "season_incomplete": "A finished season has fewer matches than every team meeting every other home and away",
    "statsbomb_score": "The goals in a match's event file do not add up to its listed score",
    "statsbomb_team_names": "The event file spells a team differently from the match list",
    "statsbomb_line_ups": "An event file does not have two starting line-ups",
    "statsbomb_shot_location": "A shot has no pitch position",
}


@dataclass
class Found:
    """What the checks found: rule -> the cases that break it, plus counts of normal things."""

    broken: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    counts: Counter[str] = field(default_factory=Counter)
    odds_source: dict[int, Counter[str]] = field(default_factory=lambda: defaultdict(Counter))  # season -> where the benchmark odds come from
    average_behind_pinnacle: list[float] = field(default_factory=list)  # log-loss, one per match that has both closing odds


def _number(raw: Any) -> float | None:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _whole(raw: Any, top: int) -> bool:
    """A blank cell, or a whole number from 0 to `top`."""
    if not str(raw or "").strip():
        return True
    v = _number(raw)
    return v is not None and v == int(v) and 0 <= v <= top


def check_results_file(name: str, division: str, start_year: int | None, rows: Iterable[FootballDataRow], found: Found) -> list[ClubResult]:
    """Every rule for one football-data.co.uk file (`start_year` None: a single file with all seasons)."""
    out: list[ClubResult] = []
    playing: dict[date, set[str]] = defaultdict(set)
    seen: set[tuple[date, str, str]] = set()
    without_teams = 0
    for row in rows:
        found.counts["lines"] += 1
        case = f"{name} {row.match_date} {row.home} - {row.away}"
        if row.dropped:
            found.counts[f"dropped_{row.dropped}"] += 1
            without_teams += row.dropped == "no_teams"
            if row.dropped in ("bad_date", "no_score"):
                found.broken[row.dropped].append(case)
            continue
        r, c = row.result, row.cells
        assert r is not None
        out.append(r)
        d = r.match_date
        if start_year is not None:
            last = date(2020, 8, 31) if start_year == 2019 else date(start_year + 1, 6, 30)
            if not date(start_year, 7, 1) <= d <= last:
                found.broken["outside_season"].append(case)
            found.counts["played_after_june_2020"] += start_year == 2019 and d > date(2020, 6, 30)
        if "\ufffd" in row.home + row.away:
            found.broken["broken_text"].append(case)
        if not all(_whole(c.get(k), 10) for k in ("FTHG", "FTAG", "HG", "AG")):
            found.broken["impossible_score"].append(f"{case} {r.home_score}-{r.away_score}")
        if not all(_whole(c.get(k), 60) for k in ("HS", "AS", "HST", "AST")):
            found.broken["impossible_shots"].append(case)
        if row.on_target_dropped:
            found.broken["on_target_over_shots"].append(case)
        ht = _number(c.get("HTHG")), _number(c.get("HTAG"))
        if None not in ht and (ht[0] > r.home_score or ht[1] > r.away_score):  # type: ignore[operator]
            found.broken["half_time_over_full_time"].append(case)
        result = (c.get("FTR") or c.get("Res") or "").strip()
        if result and result != ("H" if r.home_score > r.away_score else "A" if r.home_score < r.away_score else "D"):
            found.broken["result_mismatch"].append(case)
        if (d, r.home, r.away) in seen:
            found.broken["duplicate_match"].append(case)
        elif r.home == r.away or {r.home, r.away} & playing[d]:
            found.broken["team_twice_in_a_day"].append(case)
        seen.add((d, r.home, r.away))
        playing[d] |= {r.home, r.away}
        if start_year is not None:  # odds of the other leagues are never read
            for keys in cm.ODDS_COLUMNS:
                o = [_number(c.get(k)) or 0.0 for k in keys]
                if min(o) > 1.0:
                    if not 0.98 <= sum(1.0 / v for v in o) <= 1.25:
                        found.broken["odds_margin"].append(case)
                    found.odds_source[start_year]["pinnacle" if keys[0].startswith("PS") else "market_average"] += 1
                    break
            pinnacle, average = (cm.odds_probabilities({k: c.get(k, "") for k in keys}) for keys in (PINNACLE, AVERAGE))
            if pinnacle and average:
                y = 0 if r.home_score > r.away_score else 1 if r.home_score == r.away_score else 2
                found.average_behind_pinnacle.append(math.log(pinnacle[y] / average[y]))
        for goals, shots, on_target in ((r.home_score, r.home_shots, r.home_sot), (r.away_score, r.away_shots, r.away_sot)):
            found.counts["more_goals_than_shots_on_target"] += on_target is not None and goals > on_target
            found.counts["more_goals_than_shots"] += shots is not None and goals > shots
    if without_teams:
        found.broken["no_teams"].append(f"{name}: {without_teams} lines")
    teams = {t for r in out for t in (r.home, r.away)}
    if start_year is not None and start_year <= LAST_SEASON and len(out) < len(teams) * (len(teams) - 1):
        found.broken["season_incomplete"].append(f"{name}: {len(out)} of {len(teams) * (len(teams) - 1)}")
    return out


def results_files() -> list[tuple[str, int | None, Path]]:
    """(division, season's start year or None, path) of every football-data.co.uk file, the new matches included."""
    out: list[tuple[str, int | None, Path]] = []
    for folder in ("football_data", "new_matches_2026_27"):
        for path in sorted((CACHE / folder).glob("*.csv")):
            division = path.stem.split("-")[-1]
            year = None if division in EXTRA_LEAGUES else int(path.stem[:2])
            out.append((division, None if year is None else year + (1900 if year >= 90 else 2000), path))
    return out


# ------------------------------------------------------------------------------------------ from rows to model rows


def missing_shots(by_season: dict[tuple[str, int], list[ClubResult]]) -> dict[str, dict[int, float]]:
    """division -> season -> share of matches without a full set of shot counts."""
    out: dict[str, dict[int, float]] = defaultdict(dict)
    for (division, year), results in sorted(by_season.items()):
        if FIRST_SEASON <= year <= LAST_SEASON and results:
            gone = sum(r.shot_pair("shots") is None or r.shot_pair("sot") is None for r in results)
            out[division][year] = round(gone / len(results), 4)
    return dict(out)


def model_rows(
    results: Sequence[ClubResult], window_days: int, min_history: int = cm.MIN_HISTORY
) -> tuple[list[ClubResult], Counter[str]]:
    """The matches of the comparison's seasons that become model rows, and how many do not and why (`build_features`)."""
    rows: list[ClubResult] = []
    first, end = cm.TRAIN_START.toordinal(), cm.TEST_END.toordinal()
    played: dict[str, list[int]] = defaultdict(list)
    by_day: dict[int, list[ClubResult]] = defaultdict(list)
    for r in results:
        by_day[r.match_date.toordinal()].append(r)
    n: Counter[str] = Counter()
    for day in sorted(by_day):
        if first <= day < end:
            refit = day - day % 7  # the app's goals model is refitted weekly
            for r in by_day[day]:
                history = played[r.home], played[r.away]
                if min(map(len, history)) < min_history:
                    n["short_history"] += 1
                elif any(not any(refit - window_days <= d < refit for d in h) for h in history):
                    n["unrated"] += 1
                else:
                    rows.append(r)
        for r in by_day[day]:  # after the whole day: a match never counts matches of its own date
            played[r.home].append(day)
            played[r.away].append(day)
    return rows, n


def shot_means(by_season: dict[tuple[str, int], list[ClubResult]]) -> dict[str, dict[int, dict[str, float | None]]]:
    """division -> season -> goals per match, shots and shots on target per team (None unless 90% of matches have them)."""
    out: dict[str, dict[int, dict[str, float | None]]] = defaultdict(dict)
    for (division, year), results in sorted(by_season.items()):
        if not (FIRST_SEASON <= year <= LAST_SEASON and results):
            continue
        means: dict[str, float | None] = {"goals": round(fmean(r.home_score + r.away_score for r in results), 3)}
        for stat in ("shots", "sot"):
            per_team = [sum(pair) / 2 for r in results if (pair := r.shot_pair(stat))]
            means[stat] = round(fmean(per_team), 3) if len(per_team) > 0.9 * len(results) else None
        out[division][year] = means
    return dict(out)


def shot_changes(means: dict[str, dict[int, dict[str, float | None]]]) -> list[dict[str, Any]]:
    """Every season-to-season change of a division's average shots and shots on target, largest first."""
    out = []
    for division, seasons in means.items():
        for year, now in seasons.items():
            for stat in ("shots", "sot"):
                before = seasons.get(year - 1, {}).get(stat)
                after = now[stat]
                if before and after:
                    goals = now["goals"] / seasons[year - 1]["goals"] - 1  # type: ignore[operator]
                    out.append({"division": division, "season": year, "stat": stat, "before": before, "after": after,
                                "change": round(after / before - 1, 4), "goals_change": round(goals, 4)})  # fmt: skip
    return sorted(out, key=lambda c: -abs(c["change"]))


# ------------------------------------------------------------------------------------------ live-model data


def statsbomb_jobs() -> list[tuple[Path, str, dict[str, Any]]]:
    """(event file, competition and season, entry in the match list) of every StatsBomb match on disk."""
    listed = {}
    for path in (CACHE / "matches").rglob("*.json"):
        for m in json.loads(path.read_bytes()):
            listed[int(m["match_id"])] = (f"{m['competition']['competition_name']} {m['season']['season_name']}", m)
    return [(p, *listed[int(p.stem)]) for p in sorted((CACHE / "events").glob("*.json"))]


# ------------------------------------------------------------------------------------------ the step


def split_known(broken: dict[str, list[str]], known: dict[str, list[dict[str, Any]]]) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """(cases nobody has looked at yet, listed cases that no longer occur), by rule."""
    listed = {rule: {c for entry in entries for c in entry["cases"]} for rule, entries in known.items()}
    new = {rule: sorted(set(cases) - listed.get(rule, set())) for rule, cases in broken.items()}
    gone = {rule: sorted(cases - set(broken.get(rule, []))) for rule, cases in listed.items()}
    return {k: v for k, v in new.items() if v}, {k: v for k, v in gone.items() if v}


def read_results(found: Found) -> tuple[dict[tuple[str, int], list[ClubResult]], Counter[str]]:
    """Every season file through every rule: (division, season) -> matches, and the counts of the comparison's seasons."""
    by_season: dict[tuple[str, int], list[ClubResult]] = {}
    window: Counter[str] = Counter()
    for division, year, path in results_files():
        before = found.counts.copy()
        results = check_results_file(path.name, division, year, cm.read_season_file(division, path), found)
        if year is not None and year <= LAST_SEASON:
            by_season[division, year] = results
            if year >= FIRST_SEASON:
                window += found.counts - before
    found.broken["shot_count_jump"] = [
        f"{c['division']} {c['season']}/{(c['season'] + 1) % 100:02d}, {'shots on target' if c['stat'] == 'sot' else 'shots'}: {c['change']:+.0%}"
        for c in shot_changes(shot_means(by_season))
        if abs(c["change"]) >= JUMP
    ]
    return by_season, window


def goals_model_window() -> int:
    """Days of results the app's goals model looks back on."""
    return ClubPriorConfig.from_fitted(get_fitted_params().club_prior).glm_window_days


def run() -> None:
    found = Found()
    with ProcessPoolExecutor(4) as pool:
        matches = pool.map(check_statsbomb_match, statsbomb_jobs(), chunksize=16)  # runs while the result files are read here
        by_season, window = read_results(found)
        for match in matches:
            found.counts["statsbomb_matches"] += 1
            for rule, bad in match.items():
                if bad is True:
                    found.broken[rule].append(match["case"])
    window_days = goals_model_window()
    rows, left_out = model_rows([r for results in by_season.values() for r in results], window_days)
    replay, skipped = hr.load_replay_fixtures()

    known = json.loads(KNOWN.read_text(encoding="utf-8"))
    new, gone = split_known(found.broken, known)
    if new or gone:
        lines = [f"{rule}: {len(cases)} new, first: {cases[0]}" for rule, cases in new.items()]
        lines += [f"{rule}: {len(cases)} listed but no longer found, first: {cases[0]}" for rule, cases in gone.items()]
        raise StepFailed("the raw data breaks a rule in a way known_issues.json does not explain:\n    " + "\n    ".join(lines))

    funnel = [
        ("Lines in the season files 2005/06 to 2025/26", window["lines"], None),
        ("Empty lines", None, window["dropped_blank"]),
        ("No final score", None, window["dropped_no_score"]),
        (f"A team has fewer than {cm.MIN_HISTORY} earlier league matches", None, left_out["short_history"]),
        (f"A team has no league match in the {window_days / 365:.0f} years the app's goals model looks back on", None, left_out["unrated"]),
        ("Matches the models are trained and tested on", len(rows), None),
    ]
    left = window["lines"] - sum(d or 0 for _, _, d in funnel)
    if left != len(rows):
        raise StepFailed(f"{left - len(rows)} rows are unaccounted for between the files and the model")

    test_odds = {y: found.odds_source[y] for y in range(cm.TEST_START.year, LAST_SEASON + 1)}
    last_odds, behind = test_odds[LAST_SEASON], found.average_behind_pinnacle
    odds = {
        "source_by_season": {y: dict(n) for y, n in test_odds.items()},
        "average_behind_pinnacle": {"matches": len(behind), "log_loss": round(fmean(behind), 5), "se": round(stdev(behind) / math.sqrt(len(behind)), 5)},
    }
    average_before = sum(n["market_average"] for y, n in test_odds.items() if y < LAST_SEASON)
    share_average = (average_before + last_odds["market_average"]) / sum(n.total() for n in test_odds.values())

    shots = missing_shots(by_season)
    data = {
        "counts": dict(found.counts),
        "funnel": [{"step": s, "matches": n, "left_out": d} for s, n, d in funnel],
        "glm_window_days": window_days,
        "rules": {rule: {"description": text, "cases": len(found.broken.get(rule, []))} for rule, text in RULES.items()},
        "missing_shot_counts": shots,
        "benchmark_odds": odds,
        "espn": {"used": len(replay), "left_out": dict(skipped)},
    }
    md = f"""# Step 2: data checks

Generated by `scripts/ml_process.py`. Rules: `scripts/process/checks.py`. Every row that breaks a rule is listed, with
what is done about it, in `scripts/process/known_issues.json`; a row that is not listed there stops the process.

## From raw lines to model rows

{table(["Step", "Left out", "Matches"], [[s, d if d is not None else "", n if n is not None else ""] for s, n, d in funnel])}

Every line is accounted for: {window["lines"]:,} lines less those left out are exactly the {len(rows):,} model rows.

## Rules

Checked on {found.counts["lines"]:,} lines of match results (1997/98 to today) and {found.counts["statsbomb_matches"]:,} StatsBomb matches.

{table(["Rule", "Cases", "What is done"], [
    [text, len(found.broken.get(rule, [])), " ".join(dict.fromkeys(e["decision"] for e in known.get(rule, []))) or "Nothing to do"]
    for rule, text in RULES.items()])}

## Normal, but good to know

- **More goals than shots on target:** {found.counts["more_goals_than_shots_on_target"]} teams in one match, {found.counts["more_goals_than_shots"]} of them with more goals than shots at all. An own goal counts as a goal but not as a shot.
- **Matches played in July and August 2020:** {found.counts["played_after_june_2020"]}. The 2019/20 season ended late because of COVID-19. The
  comparison starts a season on 1 July, so it counts these matches in 2020/21.
- **ESPN feed:** {len(replay):,} finished matches are used. {skipped["details_do_not_give_the_score"]} are left out because their listed goals do not add up to the score,
  and {skipped["not_finished_or_no_90_score"]} because they have no final 90-minute score.
- **The benchmark odds change source in {LAST_SEASON}/{(LAST_SEASON + 1) % 100}:** {last_odds["market_average"]:,} of that season's {last_odds.total():,} matches with odds have none from Pinnacle, so the average
  of many bookmakers is used instead. In the other nine test seasons together that happens {average_before:,} times. On the {len(behind):,} matches with both
  closing odds, the average's log-loss is {fmean(behind):.5f} ± {odds["average_behind_pinnacle"]["se"]:.5f} higher, so the switch makes the benchmark of all test seasons about {fmean(behind) * share_average:.5f} worse.
  Odds are never a model input.

## Share of matches without shot counts

{table(["Division", *(f"{y % 100:02d}/{(y + 1) % 100:02d}" for y in range(FIRST_SEASON, LAST_SEASON + 1))], [
    [d, *(f"{v:.0%}" if (v := by.get(y)) is not None else "" for y in range(FIRST_SEASON, LAST_SEASON + 1))] for d, by in shots.items()])}

Shot counts are missing by league and period, not at random: ten divisions have almost none before 2017/18. The models
get a "was missing" flag for each affected feature, so they can tell a filled-in value from a recorded one.
"""
    write_report("2_checks", data, md)
    cases = sum(map(len, found.broken.values()))
    print(f"  {found.counts['lines']:,} lines and {found.counts['statsbomb_matches']:,} StatsBomb matches checked: {cases} known issues, 0 new")
    print(f"  {window['lines']:,} lines -> {len(rows):,} model rows, all accounted for")
