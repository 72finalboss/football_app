"""The data and ML process (`scripts/ml_process.py`): each check catches the fault it is for. No raw data is needed."""

from __future__ import annotations

import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import ml_process  # noqa: E402
from process import calibration, charts, checks, common, evaluate, features, refits, sources, vietnamese  # noqa: E402
from process.statsbomb_check import check_statsbomb_match  # noqa: E402

from app.engine.club_ratings import ClubResult, parse_football_data_csv, read_football_data_csv  # noqa: E402

HEADER = "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HTHG,HTAG,HS,AS,HST,AST,PSCH,PSCD,PSCA"
GOOD = [
    "E0,12/08/17,Arsenal,Leicester,4,3,H,2,2,27,6,10,3,1.53,4.55,6.85",
    "E0,19/08/17,Leicester,Arsenal,0,0,D,0,0,9,11,2,4,4.0,3.5,2.0",
]


def _found(*lines: str, header: str = HEADER, year: int | None = 2017) -> checks.Found:
    found = checks.Found()
    text = "\n".join([header, *lines]) + "\n"
    checks.check_results_file("1718-E0.csv", "E0", year, read_football_data_csv(text, "E0"), found)
    return found


def test_the_source_of_the_benchmark_odds_is_counted() -> None:
    header = "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR,PSCH,PSCD,PSCA,AvgCH,AvgCD,AvgCA"
    both, average_only = "E0,12/08/17,Arsenal,Leicester,1,0,H,2,4,4,4,4,2", "E0,19/08/17,Leicester,Arsenal,0,0,D,,,,2,4,4"
    found = _found(both, average_only, "E0,20/08/17,Burnley,Chelsea,1,0,H,,,,,,", header=header)
    assert found.odds_source == {2017: {"pinnacle": 1, "market_average": 1}}
    assert found.average_behind_pinnacle == [pytest.approx(np.log(0.5 / 0.25))]  # the home win: 50% against 25%


def test_a_correct_file_breaks_no_rule() -> None:
    assert not any(_found(*GOOD).broken.values())


@pytest.mark.parametrize(
    ("rule", "line"),
    [
        ("bad_date", "E0,31/02/18,Arsenal,Leicester,1,0,H,0,0,9,6,4,3,,,"),
        ("no_score", "E0,13/08/17,Burnley,Chelsea,,,,,,,,,,,,"),
        ("outside_season", "E0,12/08/19,Burnley,Chelsea,1,0,H,0,0,9,6,4,3,,,"),
        ("broken_text", "E0,13/08/17,Bur\ufffdley,Chelsea,1,0,H,0,0,9,6,4,3,,,"),
        ("impossible_score", "E0,13/08/17,Burnley,Chelsea,-1,0,A,,,9,6,4,3,,,"),
        ("impossible_score", "E0,13/08/17,Burnley,Chelsea,11,0,H,0,0,19,6,14,3,,,"),
        ("impossible_shots", "E0,13/08/17,Burnley,Chelsea,1,0,H,0,0,-9,6,4,3,,,"),
        ("impossible_shots", "E0,13/08/17,Burnley,Chelsea,1,0,H,0,0,x,6,4,3,,,"),
        ("impossible_shots", "E0,13/08/17,Burnley,Chelsea,1,0,H,0,0,99,6,4,3,,,"),
        ("on_target_over_shots", "E0,13/08/17,Burnley,Chelsea,1,0,H,0,0,6,14,9,4,,,"),
        ("half_time_over_full_time", "E0,13/08/17,Burnley,Chelsea,1,0,H,2,0,9,6,4,3,,,"),
        ("result_mismatch", "E0,13/08/17,Burnley,Chelsea,1,0,A,0,0,9,6,4,3,,,"),
        ("duplicate_match", GOOD[0]),
        ("team_twice_in_a_day", "E0,12/08/17,Arsenal,Chelsea,1,0,H,0,0,9,6,4,3,,,"),
        ("team_twice_in_a_day", "E0,13/08/17,Chelsea,Chelsea,1,0,H,0,0,9,6,4,3,,,"),
        ("odds_margin", "E0,13/08/17,Burnley,Chelsea,1,0,H,0,0,9,6,4,3,15.3,4.5,6.8"),
    ],
)
def test_each_rule_catches_its_fault(rule: str, line: str) -> None:
    broken = _found(*GOOD, line).broken
    assert len(broken[rule]) == 1
    assert {k for k, v in broken.items() if v} <= {rule, "season_incomplete"}  # a third team makes the season incomplete


def test_missing_matches_and_unknown_team_columns_are_caught() -> None:
    assert _found(GOOD[0]).broken["season_incomplete"] == ["1718-E0.csv: 1 of 2"]
    assert _found(GOOD[0], year=None).broken["season_incomplete"] == []  # one file holds every season: nothing to compare with
    assert _found(*GOOD, header=HEADER.replace("HomeTeam,AwayTeam", "HT,AT")).broken["no_teams"] == []
    unknown = _found(*GOOD, header=HEADER.replace("HomeTeam,AwayTeam", "Team1,Team2"))
    assert unknown.broken["no_teams"] == ["1718-E0.csv: 2 lines"]


def test_late_2019_20_matches_are_allowed_only_that_season() -> None:
    late = "E0,26/07/20,Burnley,Chelsea,1,0,H,0,0,9,6,4,3,,,"
    assert _found(late, year=2019).broken["outside_season"] == []
    assert len(_found(late, year=2018).broken["outside_season"]) == 1


def test_every_line_is_a_match_or_has_a_reason() -> None:
    text = "\n".join([HEADER, *GOOD, ",,,,,,,,,,,,,,,", "E0,13/08/17,,,1,0,H,,,,,,,,,", "E0,13/08/17,Burnley,Chelsea,,,,,,,,,,,,"])
    rows = list(read_football_data_csv(text, "E0"))
    assert [r.dropped for r in rows] == [None, None, "blank", "no_teams", "no_score"]
    assert [r.line for r in rows] == [2, 3, 4, 5, 6]
    assert parse_football_data_csv(text, "E0") == [r.result for r in rows if r.result]


def test_model_rows_counts_what_is_left_out() -> None:
    start = date(2005, 8, 6)

    def match(day: int, home: str, away: str) -> ClubResult:
        return ClubResult(start + timedelta(days=day), home, away, 1, 0, "E0")

    results = [match(7 * i, "ENG/A", "ENG/B") for i in range(6)] + [match(5000, "ENG/A", "ENG/B")]
    # 5 matches build the history, the 6th is rated, and after 13 years nobody has a match in the 8-year window
    assert checks.model_rows(results, window_days=8 * 365, min_history=5) == ([results[5]], {"short_history": 5, "unrated": 1})
    # two matches on one date must not count each other
    same_day = [match(7 * i, "ENG/A", "ENG/B") for i in range(4)] + [match(28, "ENG/A", "ENG/B")] * 2
    assert checks.model_rows(same_day, window_days=8 * 365, min_history=5) == ([], {"short_history": 6})


def test_a_jump_in_recorded_shots_is_found_but_a_change_in_coverage_is_not() -> None:
    def season(shots: int | None, matches: int = 10) -> list[ClubResult]:
        return [ClubResult(date(2010, 9, 1), "ENG/A", "ENG/B", 1, 1, "E0", home_shots=shots, away_shots=shots) for _ in range(matches)]

    by_season = {("E0", 2010): season(10), ("E0", 2011): season(13), ("E0", 2012): season(13, 8) + season(None, 2), ("E0", 2013): season(20)}
    means = checks.shot_means(by_season)
    assert means["E0"][2012]["shots"] is None  # only 80% of the matches have shots
    changes = checks.shot_changes(means)
    assert [(c["season"], c["stat"], c["change"], c["goals_change"]) for c in changes] == [(2011, "shots", 0.3, 0.0)]


def test_only_unlisted_or_vanished_cases_stop_the_process() -> None:
    known = {"no_score": [{"decision": "", "reason": "", "cases": ["a", "b"]}]}
    assert checks.split_known({"no_score": ["b", "a"]}, known) == ({}, {})
    assert checks.split_known({"no_score": ["a", "b", "c"]}, known) == ({"no_score": ["c"]}, {})
    assert checks.split_known({"no_score": ["a"], "bad_date": ["d"]}, known) == ({"bad_date": ["d"]}, {"no_score": ["b"]})


def test_known_issues_are_complete() -> None:
    known = json.loads(checks.KNOWN.read_text(encoding="utf-8"))
    assert known.keys() <= checks.RULES.keys()
    assert all(e["decision"] and e["reason"] and e["cases"] for entries in known.values() for e in entries)


def _statsbomb(tmp_path: Path, **changes: Any) -> dict[str, Any]:
    home, away = {"id": 1, "name": changes.get("home_name", "Caen")}, {"id": 2, "name": "Lille"}
    shot = {"type": {"name": "Shot"}, "period": 1, "location": [100, 40], "shot": {"outcome": {"name": "Goal"}}}
    events = [
        {"type": {"name": "Starting XI"}, "period": 1, "team": home},
        {"type": {"name": "Starting XI"}, "period": 1, "team": away},
        {**shot, "team": home, "location": changes.get("location", [100, 40])},
        {"type": {"name": "Own Goal For"}, "period": 2, "team": away},
        {**shot, "team": away, "period": 5},  # a shoot-out kick is not a goal
    ]
    path = tmp_path / "7.json"
    path.write_text(json.dumps(events[changes.get("skip", 0) :]), encoding="utf-8")
    listed = {
        "match_id": 7, "home_score": changes.get("home_score", 1), "away_score": 1,
        "home_team": {"home_team_id": 1, "home_team_name": "Caen"}, "away_team": {"away_team_id": 2, "away_team_name": "Lille"},
    }  # fmt: skip
    return check_statsbomb_match((path, "Ligue 1", listed))


@pytest.mark.parametrize(
    ("rule", "changes"),
    [
        (None, {}),
        ("statsbomb_score", {"home_score": 2}),
        ("statsbomb_team_names", {"home_name": "Stade Malherbe Caen"}),
        ("statsbomb_line_ups", {"skip": 1}),
        ("statsbomb_shot_location", {"location": None}),
    ],
)
def test_statsbomb_rules(tmp_path: Path, rule: str | None, changes: dict[str, Any]) -> None:
    result = _statsbomb(tmp_path, **changes)
    assert [k for k, v in result.items() if v is True] == ([rule] if rule else [])


def test_changed_missing_and_extra_raw_files_are_told_apart(tmp_path: Path) -> None:
    folder = tmp_path / sources.CACHE / "football_data"
    folder.mkdir(parents=True)
    for name in ("a.csv", "b.csv", "c.csv"):
        (folder / name).write_text(name, encoding="utf-8")
    (folder / "d.missing").write_text("404", encoding="utf-8")
    before = sources.checksums(tmp_path)["football_data"]
    assert [Path(k).name for k in before] == ["a.csv", "b.csv", "c.csv"]
    (folder / "a.csv").write_text("changed", encoding="utf-8")
    (folder / "b.csv").unlink()
    (folder / "e.csv").write_text("new", encoding="utf-8")
    after = sources.checksums(tmp_path)["football_data"]
    diff = {k: [Path(p).name for p in v] for k, v in sources.differences(before, after).items()}
    assert diff == {"missing": ["b.csv"], "changed": ["a.csv"], "not in the record": ["e.csv"]}
    assert sources.fingerprint(before) != sources.fingerprint(after)


def test_the_record_of_the_raw_data_is_consistent() -> None:
    manifest = sources.load_manifest()["sources"]
    assert list(manifest) == [s.key for s in sources.SOURCES]
    lines = sources.CHECKSUMS.read_text(encoding="utf-8").splitlines()
    recorded = {path: digest for digest, path in (line.split("  ", 1) for line in lines)}
    assert len(recorded) == len(lines) == sum(e["files"] for e in manifest.values())
    for src in sources.SOURCES:
        entry = manifest[src.key]
        mine = {p: d for p, d in recorded.items() if any(p == f or p.startswith(f"{f}/") for f in src.folders)}
        assert sources.fingerprint(mine) == entry["sha256"], src.key
        assert entry["terms"] and entry["terms_url"]
        assert bool(src.github) == bool(entry.get("version")), src.key


def test_openfootball_files_map_to_their_season_folder() -> None:
    assert sources._season_folder("2010-11-en.1.json") == "2010-11/en.1.json"
    assert sources._season_folder("2025-mls.json") == "2025/mls.json"


def test_the_process_stops_at_the_first_failing_step(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    ran: list[str] = []

    def fail() -> None:
        raise common.StepFailed("a file is missing")

    monkeypatch.setattr(sources, "run", fail)
    monkeypatch.setattr(checks, "run", lambda: ran.append("checks"))
    assert ml_process.main([]) == 1
    assert ran == [] and "a file is missing" in capsys.readouterr().err
    assert ml_process.main(["checks"]) == 0
    assert ran == ["checks"]


# ------------------------------------------------------------------------------------------- step 6: evaluation


def test_results_of_different_feature_versions_stop_the_evaluation() -> None:
    assert evaluate.check_versions({"features": "abc", "forecasts": "abc"}) == "abc"
    with pytest.raises(common.StepFailed, match="different feature versions"):
        evaluate.check_versions({"features": "abc", "forecasts": "abd"})


def test_a_refit_or_score_that_does_not_reproduce_the_comparison_stops_the_evaluation() -> None:
    p = np.array([[0.5, 0.3, 0.2]])
    evaluate.check_reproduced("model", p, p + 1e-9)
    with pytest.raises(common.StepFailed, match="differs from the comparison"):
        evaluate.check_reproduced("model", p, p + 1e-3)
    with pytest.raises(common.StepFailed, match="do not give the reported scores"):
        evaluate.check_scores("model", {"log_loss": 1.0}, {"log_loss": 1.1})


def test_recalibration_finds_a_forecast_that_is_too_bold() -> None:
    rng = np.random.default_rng(1)
    logit = rng.normal(0, 1, 40_000)
    hit = (rng.random(len(logit)) < 1 / (1 + np.exp(-logit))).astype(float)
    honest = calibration.recalibration(1 / (1 + np.exp(-logit)), hit)
    bold = calibration.recalibration(1 / (1 + np.exp(-2 * logit)), hit)
    assert honest is not None and bold is not None
    assert honest["slope"] == pytest.approx(1, abs=0.05) and bold["slope"] == pytest.approx(0.5, abs=0.03)
    assert calibration.recalibration(np.full(10, 0.3), np.zeros(10)) is None


def test_the_brier_parts_add_up_and_groups_are_equal() -> None:
    rng = np.random.default_rng(2)
    levels = np.array([[0.6, 0.25, 0.15], [0.2, 0.3, 0.5]])
    p = np.repeat(levels, 500, axis=0)  # two groups of identical forecasts, so nothing varies inside a group
    y = np.array([rng.choice(3, p=row) for row in p])
    result = calibration.profile(p, y)
    parts = result["brier_parts"]
    assert parts["uncertainty"] - parts["resolution"] + parts["reliability"] == pytest.approx(result["scores"]["brier"], abs=1e-3)
    assert {g["n"] for g in result["by_result"]["home"]["groups"]} == {100}


def test_hard_metrics_by_hand() -> None:
    y = np.array([0, 0, 1, 2])
    called = np.array([0, 2, 0, 2])  # one home win missed, one draw called a home win
    m = calibration.hard_metrics(y, np.eye(3)[called])
    assert m["accuracy"] == 0.5 and m["confusion"] == [[1, 0, 1], [1, 0, 0], [0, 0, 1]]
    assert m["by_result"]["home"] == {"precision": 0.5, "recall": 0.5, "false_positive_rate": 0.5, "f1": 0.5, "f2": 0.5}
    assert m["by_result"]["draw"] == {"precision": 0.0, "recall": 0.0, "false_positive_rate": 0.0, "f1": 0.0, "f2": 0.0}
    assert m["by_result"]["away"]["f2"] == pytest.approx(5 * 0.5 / (4 * 0.5 + 1), abs=1e-4)


def test_an_alert_is_scored_against_the_average_rate() -> None:
    p, hit = np.array([0.4, 0.35, 0.3, 0.2]), np.array([True, False, True, False])
    assert calibration.alerts(p, hit, p >= 0.4) == {"alerts": 1, "rate": 0.25, "precision": 1.0, "lift": 2.0, "recall": 0.5, "f2": 0.5556}
    assert calibration.alerts(p, hit, p >= 0.9)["f2"] == 0.0


def test_division_medians_come_from_training_rows_only() -> None:
    nan = np.nan
    train, later = np.array([[1.0, 5.0], [3.0, nan], [10.0, 7.0]]), np.array([[nan, 100.0], [nan, 100.0]])
    division, division_later = np.array(["A", "A", "B"]), np.array(["A", "C"])
    a, b = refits.fill_by_division(train, later, division, division_later)
    assert a.tolist() == [[1, 5, 0], [3, 5, 1], [10, 7, 0]]  # the column that has gaps in training gets a flag
    assert b.tolist() == [[2, 100, 0], [3, 100, 0]]  # division A's median 2; C has none, so the overall median 3


def test_recalibration_copes_with_extreme_forecasts() -> None:
    p = np.array([1e-9, 1 - 1e-9] * 500 + [0.3, 0.7] * 50)
    hit = np.array([0.0, 1.0, 1.0, 0.0] * 275)  # right half of the time
    fit = calibration.recalibration(p, hit)
    assert fit is not None and abs(fit["slope"]) < 0.05


def test_a_histogram_counts_every_known_value_once() -> None:
    values = np.array([0.5, 1.5, 1.5, 99.0, -99.0, np.nan, 0.5, 0.5])
    train = np.array([True] * 6 + [False] * 2)
    h = features.histogram(values, {"train": train, "test": ~train}, 0, 3, 1)
    assert h["edges"] == [0, 1, 2, 3]
    assert h["train"]["share"] == [0.4, 0.4, 0.2]  # the end bins hold what lies beyond them, the gap is left out
    assert h["test"] == {"mean": 0.5, "share": [1, 0, 0]}


def test_the_heatmap_shows_every_feature_and_the_histograms_have_bins() -> None:
    assert sorted(features.HEATMAP_ORDER) == sorted(features.N)
    assert list(features.BINS) == list(charts.HISTOGRAMS)


# ------------------------------------------------------------------------------------- the reports in Vietnamese


def _report(file: str) -> str:
    return (common.REPORTS / file).read_text(encoding="utf-8")


def _numbers(text: str) -> list[str]:
    """Every decimal, percentage and number with a thousands separator, outside link targets."""
    return sorted(re.findall(r"[-+]?\d+\.\d+%?|[-+]?\d+%|\d{1,3}(?:,\d{3})+", re.sub(r"\]\([^)]*\)", "]", text)))


@pytest.mark.parametrize("name", vietnamese.PAGES)
def test_the_vietnamese_report_is_current_and_has_the_same_numbers(name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    results = {page.split("_")[1]: common.read_report(page) for page in vietnamese.PAGES if page != "7_summary"}
    english, saved = _report(f"{name}.md"), _report(f"{name}.vi.md")
    monkeypatch.setattr(common, "REPORTS", tmp_path)
    common.write_markdown(name, vietnamese.PAGES[name](results), vi=True)
    assert _report(f"{name}.vi.md") == saved, "out of date: run `python scripts/ml_process.py summary`"
    assert _numbers(saved) == _numbers(english)
    assert [line.count("|") for line in saved.splitlines() if line.startswith("|")] == [line.count("|") for line in english.splitlines() if line.startswith("|")]


def test_the_vietnamese_reports_draw_every_chart_they_show() -> None:
    shown = [img for name in vietnamese.PAGES for img in re.findall(r"\]\(img/(.+?)\.png\)", _report(f"{name}.vi.md"))]
    assert sorted(shown) == sorted(vietnamese.CHARTS) and all((common.REPORTS / "img" / f"{img}.png").exists() for img in shown)


def test_a_text_without_a_translation_stops_the_step() -> None:
    with pytest.raises(common.StepFailed, match="no Vietnamese text"):
        vietnamese.translated(vietnamese.DECISIONS, "Kept: a new reason.")
