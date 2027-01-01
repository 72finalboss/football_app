[Tiếng Việt](PROCESS.vi.md) · **English**

# The data and ML process

How LiveProb gets from raw files to a tested model, step by step: what each step does, how to run it, why each choice was made, and
what is known to be wrong. It covers the **pre-match model comparison** in full, and the raw data (steps 1 to 3) of the **live model**.
The live model is fitted by `backend/scripts/fit_and_backtest.py`; its accuracy is in [`LIVE_MODEL.md`](LIVE_MODEL.md).

The app itself shows the forecasts of its own pre-match model ("the app's own model" in the reports: Elo and Poisson ratings). The other
algorithms are trained to compare with it; the best of them is only slightly better and is not in the app.

Results: [summary of the last run](../backend/reports/process/7_summary.md). A walk-through in Vietnamese with all charts:
[`prematch_process_vi.ipynb`](../backend/notebooks/prematch_process_vi.ipynb).

## Steps

```bash
cd backend
pip install -r requirements.txt -r requirements-research.txt   # or requirements-lock.txt for the exact versions of the last run
python scripts/ml_process.py                    # every step, in order; stops at the first problem
python scripts/ml_process.py checks eda         # only these steps
python scripts/ml_process.py sources --record   # after a deliberate change of the raw files: record them
```

| Step | What it does | Stops when | Report |
|---|---|---|---|
| 1 sources | Compares every raw file with its recorded checksum; lists addresses, terms and versions | a file is missing, new or changed | [1_sources](../backend/reports/process/1_sources.md) |
| 2 checks | Tests every raw row and counts where each unused row went | a problem is not in `known_issues.json`, or a row is unaccounted for | [2_checks](../backend/reports/process/2_checks.md) |
| 3 eda | Describes the raw matches and what follows for the design | | [3_eda](../backend/reports/process/3_eda.md) |
| 4 features | Builds the 39 features; rebuilds eight match days from the past alone | a value is out of range, or a row depends on a later result | [4_features](../backend/reports/process/4_features.md) |
| 5 train | Tunes, refits and forecasts with every algorithm; records the run | the split, features or settings differ from `protocol.json`, or the raw files from their record | [5_train](../backend/reports/process/5_train.md) |
| 6 evaluate | Scores, calibration, one-change-at-a-time tests of the preprocessing, sensitivity | the results come from different versions, or a refit does not reproduce the comparison | [6_evaluate](../backend/reports/process/6_evaluate.md) |
| 7 summary | Puts the six results on one page; writes all seven reports in Vietnamese | two reports disagree | [7_summary](../backend/reports/process/7_summary.md) |

The raw files are not in the repository (their terms are in step 1). `fit_and_backtest.py` downloads what is missing into
`backend/.statsbomb_cache/`. Features and trained models are kept between runs under a version made of everything they depend on
(raw files, name aliases, settings, code, library versions), so they are rebuilt exactly when one of these changes: about 10 minutes for
the features and 4 for the models. Without the raw files, the tests still run: `pytest tests/test_ml_process.py tests/test_ml_features.py`.

The notebook only reads the saved reports. After a new run, refresh it with `PYTHONUTF8=1 jupyter execute --inplace notebooks/prematch_process_vi.ipynb`
(in PowerShell, run `$env:PYTHONUTF8=1` first and leave out that prefix; without the setting, Windows cannot read the Vietnamese text).

## Decisions

"Validation" is 2014/15 and 2015/16; "test" is 2016/17 to 2025/26. Decisions marked *afterwards* were checked with the test seasons already
known, so that check supports the choice but could not have made it.

| Date | Decision | Why | Decided on |
|---|---|---|---|
| 2026-12-12 | Split by time; refit before each test season | Football changes: home wins fall from 45.6% to 43.7% (step 3). A random split would train on matches played after the tested ones | Design |
| 2026-12-12 | Start in 2005/06, with ratings running since 1997/98 | The Elo ratings need several seasons to settle | Design |
| 2026-12-12 | A match needs 5 earlier league matches of both teams | The short form window is 5 matches | Design |
| 2026-12-12 | Bookmaker odds are never a feature | They already contain the answer of better-informed models; they are the benchmark | Design |
| 2026-12-12 | Judge by log-loss; show Brier, RPS and accuracy too | The app shows probabilities. Accuracy ignores how sure a forecast is and hides draws, which are almost never the likeliest result | Design |
| 2026-12-12 | Fill gaps with the training median and add a "was missing" flag | Nearly half of the training matches lack shot counts, so dropping them loses that much data. Dropping or removing the flags is worse (step 6) | Design; test, *afterwards* |
| 2026-12-12 | Standardise the features for linear, neighbour and neural models | Regularisation and distances need one scale. For the logistic regression it makes no measurable difference (step 6) | Design; test, *afterwards* |
| 2026-12-12 | Settings of each algorithm | Lowest log-loss (step 5) | Validation |
| 2026-12-28 | Treat impossible on-target counts as missing (6 matches in the training and test seasons) | More shots on target than shots cannot be right. No score changes | Rule of the data, not of the score |
| 2026-12-28 | Keep the shot counts although 14 league averages jump by 20% or more | Dividing by the league's average looked slightly better on validation (0.0004 ± 0.0002) but not on test (-0.00005 ± 0.00008); with ten changes tried, that is within chance (step 6) | Validation and test, *afterwards* |
| 2026-12-28 | Do not add the division as a feature | No gain on validation or test (step 6) | Validation and test, *afterwards* |
| 2026-12-28 | Read the team names of five old Greek files (2000/01 to 2004/05) from their `HT` and `AT` columns, and join four club names they spell differently | Their 1,142 matches had been skipped. All were played before the first training season, so they only change the ratings that the later matches start from | Rule of the data, not of the score |
| 2026-12-28 | Match StatsBomb teams by id, not by name (live model) | The event files spell three clubs differently from the match list. This gave 11 Indian Super League matches a wrong score in a report, and left the away shots, goals and red cards of 20 Ligue 1 training matches out of two small parts of the fit | Rule of the data, not of the score |
| 2026-12-28 | Count "Saved to Post" as a save in shoot-outs, and refit the live model | The code looked for another spelling ("Saved To Post"), so the keeper's share of shoot-out kicks was too low | Rule of the data, not of the score |
| 2026-12-29 | Keep gaps of more than 200 days between two matches of a team (356 matches) as they are | The team did play, but in a division the data does not have. Limiting the gap to 30 days changes the test log-loss of the logistic regression by 0.00002 ± 0.00002 (checked once, by hand; not part of the steps) | Test, *afterwards* |
| 2026-12-28 | Do not add a curved Elo effect | It helps slightly on validation (0.0004 ± 0.0003), but it was found after the test seasons had been examined. It should be confirmed on new matches first | Open |

## Known limits

- **The test seasons have been looked at.** Settings were chosen on validation, but the design and these checks grew while test results were
  visible. The cleanest evidence is the last section of step 6: matches played after the data ends.
- **554 matches of 2019/20 count as 2020/21**, because they were played after June 2020 (COVID-19).
- **The number of awarded matches before 2016/17 is unknown.** Awarded results are recognised by their missing odds, which the source has
  only for later seasons.
- **The benchmark odds of 2025/26 are not quite those of earlier seasons.** For 3,671 of its 6,182 matches the source has no Pinnacle odds, so the
  market average is used. That average is slightly worse (0.0007 in log-loss), which moves the benchmark of all test seasons by about
  0.00004 (step 2). Comparing the odds of 2025/26 alone with another season needs this in mind.
- **Rest days are wrong for teams back from a division that is not in the data.** 356 matches show a gap of more than 200 days, at most 2,655
  (step 4).
- **football-data.co.uk may correct old files.** The record shows which version was used, but the source keeps no old versions.

## Rule for future changes

1. Write down the question and what would count as a yes.
2. Look at the training seasons only (steps 3 and 4).
3. Choose on validation. Do not look at the test seasons to choose.
4. Confirm once on matches played after the last choice (`scripts/predict_new_matches.py`).
5. Change `protocol.json` or `known_issues.json` where it applies, add a row to the decisions above (in both languages), and rerun `scripts/ml_process.py`.
