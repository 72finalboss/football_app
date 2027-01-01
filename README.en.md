[![Tiếng Việt](https://img.shields.io/badge/Ti%E1%BA%BFng_Vi%E1%BB%87t-9CA3AF?style=for-the-badge)](README.md)
[![English (current)](https://img.shields.io/badge/English-137A4B?style=for-the-badge)](README.en.md)

# Calibrated win-probability and score forecasting for football

NT120 course project · Group 13

| Member | Student ID |
|---|---|
| Đỗ Tuấn Anh | 25520045 |
| Nguyễn Lê Quốc Đạt | 24520279 |

**Summary.** The system forecasts the win/draw/loss probabilities and the score of a football match, before kick-off and continuously during play.
The pre-match model learns from 131,064 matches in 18 European divisions (2005–2026), with the data split by time and tested on 62,144 matches.
The best model reaches a log-loss of 1.0031. That is 84% of the way from always guessing the average rates (1.0760) to the bookmakers' closing
odds (0.9892), and its probabilities stay close to what really happens. The result runs on the web and on Android with live data from ESPN.

**Contents:** [Problem](#1-problem) · [Data](#2-data-sources) · [EDA](#3-exploratory-data-analysis-eda) · [Preprocessing](#4-preprocessing) ·
[Features](#5-features) · [Models](#6-models-and-evaluation) · [Results](#7-results) · [Limitations](#8-limitations) ·
[Architecture](#9-system-architecture) · [Setup](#10-setup-and-running) · [Documents](#11-detailed-documents)

## 1. Problem

| | Before the match | During the match |
|---|---|---|
| Input | 39 features known before kick-off | Pre-match forecast, score, clock, red cards, shots |
| Output | Probabilities of a home win / draw / away win; expected goals of each team | The same probabilities and an 11 × 11 matrix of final scores |
| Type of problem | Three-class probabilistic classification and count regression | Updating scoring rates over time |

The users are match analysts and commentators. They need **probabilities they can trust (calibration)**: when the system says 60%, the event
should happen about 60% of the time. That is why the main metric is log-loss, not the share of correct guesses.

## 2. Data sources

| Source | Content | Size | Used for |
|---|---|---|---|
| [football-data.co.uk](https://www.football-data.co.uk/data.php) | One CSV per season: date, teams, score (`FTHG`, `FTAG`), shots (`HS`, `AS`), shots on target (`HST`, `AST`), betting odds | 533 files, 55 MB, from 1997; plus 29 files of 2026/27 to test on new matches | Training the pre-match model. Odds only for comparison |
| [StatsBomb Open Data](https://github.com/hudl/open-data) | JSON of every event: position and minute of shots, goals, cards, substitutions | 2,357 files, 6.9 GB; 2,291 matches | Training and testing the in-play model and the xG model |
| ESPN scoreboard | Scores, goal minutes, red cards, stoppage time; live data | 740 files; 15,256 usable matches | Goal timing, stoppage time, replays for validation, running live |
| [martj42/international_results](https://github.com/martj42/international_results) | Results of national-team matches | 50,093 matches | Strength of national teams |
| [openfootball](https://github.com/openfootball) | Goal minutes of league matches; European cup results | 207 files | Goal minutes; comparing the strength of leagues |

- **No model learns from betting data.** Odds are not in the features, the training, the choice of hyper-parameters or the app. The files of
  football-data.co.uk come with these columns; we read them only when checking the data and as a benchmark in the evaluation ([section 7](#7-results)).
- **Pre-match dataset:** 18 divisions in 11 countries (England 3; Germany, Italy, Spain, France and Scotland 2 each; the Netherlands, Belgium, Portugal,
  Turkey and Greece 1 each), 21 seasons from 2005/06 to 2025/26. Each row is one match; the label is the result after 90 minutes.
- **Label distribution:** home win 44.6%, draw 26.7%, away win 28.7%; 2.63 goals per match on average.
- **Versions:** all 3,868 raw files have a SHA-256 checksum in [`data_manifest.sha256`](backend/data_manifest.sha256). The process stops if a file changes.
- **Terms:** the raw data is not in the repository, except for 5 StatsBomb matches converted for the app and one test file. The terms of
  each source: [step 1 report](backend/reports/process/1_sources.md).

## 3. Exploratory data analysis (EDA)

The numbers used to judge the design are computed on the 56,265 training matches. The EDA was done after the first version of the model, so it
**re-checks** the design and is not where the design came from.

| Finding | Numbers | Consequence |
|---|---|---|
| Goals are close to a Poisson distribution | The variance is only 4% (home) and 7% (away) above the mean | Use a Poisson model for goals |
| Home advantage is shrinking | Home wins 45.6% (training) → 43.7% (test), lowest at 41.0% in the COVID season 2020/21 | Split by time, refit before every season |
| Shot counts are missing by division and by period, not at random | 10/18 divisions have almost none before 2017/18; 47–48% missing in training, 5% in test | Fill the values **and** add a flag column |
| Shot counts jump suddenly between two seasons | 14/479 changes are 20% or more (usually only 3–4%); in 12 of them goals changed by less than 10% | The source may have changed how it counts; scaling by league was tried and was no better |
| Draw rates differ between leagues | From 23.0% (Netherlands) to 31.8% (French second division); Cramér's V = 0.05 | The league's draw rate in the previous season is a feature |
| The Elo gap separates wins from losses, but not draws | Home wins 22% in the lowest Elo group, 74% in the highest; for draws, every feature has \|r\| ≤ 0.06 | Evaluate the probabilities, not a single answer |
| Some features nearly duplicate each other | 6 pairs with \|r\| > 0.8 | Use L2; removing columns does not change the result |

**Results by season:** home advantage is shrinking.

![Share of home wins, draws and away wins by season](backend/reports/process/img/3_seasons.png)

**Share of missing values by feature** (training, validation and test sets):

![Share of missing values by feature](backend/reports/process/img/4_missing.png)

All the charts (histograms, correlation matrix, goal timing, stoppage time): [step 3](backend/reports/process/3_eda.md) and [step 4](backend/reports/process/4_features.md).

## 4. Preprocessing

1. **Check:** 19 rules over 287,499 result rows and 2,291 StatsBomb matches (impossible scores, duplicate matches, wrong season, wrong team name...). They found 102 errors,
   each with its decision recorded in [`known_issues.json`](backend/scripts/process/known_issues.json). On a new error, the process stops.
2. **Repair:** 16 matches have more shots on target than shots: the match is kept and its shots on target count as missing. Team names are made the same across sources;
   StatsBomb teams are joined by id.
3. **Filter:** every dropped row has a reason.

   | 132,276 raw rows | Dropped |
   |---|---|
   | Empty rows | 107 |
   | No score | 3 |
   | A team has fewer than 5 earlier matches to compute its form | 1,013 |
   | A team has no match in the 8 years the goals model looks back on | 89 |
   | **Left for training and testing** | **131,064** |

4. **Missing values:** filled with the median, plus 10 "was missing" columns (0/1), so that the model can tell filled values from real ones.
5. **Standardisation** (subtract the mean, divide by the standard deviation) for the linear models, k-NN and the neural network.
6. **No leakage:** medians, means and standard deviations come from the training part only. Features use only days before the match. To
   verify this, we deleted the whole future of 8 match days (760 matches) and computed them again: all 39 features came out identical.

**Are these steps needed?** Each one was changed in turn and the logistic regression refitted (test log-loss; positive is worse):

| Change | Log-loss |
|---|---|
| Drop the 8 shot features | +0.0033 ± 0.0003 |
| Learn only from matches with complete data | +0.0004 ± 0.0002 |
| Drop the missing-value flags | +0.0003 ± 0.0001 |
| Fill with the mean instead of the median; no standardisation; add a division column; scale shots by league | No clear difference |

## 5. Features

39 features: 17 per team and 5 shared by the match. Betting odds are **never** an input.

| Group | Columns | Content |
|---|---|---|
| Form | 12 | Average goals scored, goals conceded and points over the last 5 and 20 matches |
| Shots | 8 | Shots and shots on target, by the team and by its opponents, over the last 20 matches |
| Home / away | 6 | Goals scored, goals conceded and points over the last 10 matches at the same kind of venue |
| Schedule | 8 | Rest days, matches played this season, matches in the data, promoted or relegated |
| Strength | 2 | The Elo gap and the average Elo of the two teams |
| League | 3 | Home goals, away goals and draw rate of the league in the previous season |

## 6. Models and evaluation

**The app's pre-match model (the "app prior").** It blends three estimates of the log expected goals $\lambda$ of each team: Elo (weight 0.6), a Poisson regression
on shots (0.3) and one on goals (0.1); without shot counts, only Elo (0.6) and goals (0.4) remain. Older matches count less (half-life of 90 days for shots, 270 days for
goals). The result is then adjusted for recent form and promotion. The Dixon–Coles distribution ($\rho = -0.0498$) turns $\lambda$ into the probability of every score.

**The models compared**, all on the same 39 features: multinomial logistic regression, ordered logit, Poisson regression, Naive Bayes, k-NN, random forest, XGBoost, a neural network
(64–32). Two **stacked** models (logistic and XGBoost) also get the $\log\lambda$ of the app prior.

**The data is split by time**, not at random, so that no model learns from matches played after the one it has to predict:

| Set | Seasons | Matches | Used for |
|---|---|---|---|
| Training | 2005/06 – 2013/14 | 56,265 | Learning |
| Validation | 2014/15 – 2015/16 | 12,655 | Choosing hyper-parameters by log-loss |
| Test | 2016/17 – 2025/26 | 62,144 | Evaluation; before each season, refitted on all earlier seasons |

**Metrics:** log-loss is the main one; Brier, calibration error (ECE) and accuracy are secondary. Two benchmarks: always guessing the average rates, and the closing odds.

**In-play model.** The remaining goals of each team follow a Poisson distribution, with rate = pre-match $\lambda$ × share of time left × effect of red cards ×
effect of the score × a Bayesian update from the xG of the match. Dixon–Coles and the current score give the 11 × 11 score matrix, and every other probability comes from it.
The matrix is calibrated with temperature scaling per phase of the match (temperatures 0.97–0.99, close to 1, so the correction is very small).
The parameters are maximum-likelihood estimates on the final scores of 1,730 StatsBomb matches, with 5-fold cross-validation split by match.

## 7. Results

### Before the match (62,144 matches, 2016/17 – 2025/26)

| Model | Log-loss | Brier | Accuracy | ECE |
|---|---|---|---|---|
| *Closing odds (the 62,091 matches with odds)* | *0.9892* | *0.5905* | *51.3%* | *0.0098* |
| **Logistic + app prior** | **1.0031** | **0.5999** | **50.2%** | **0.0072** |
| XGBoost + app prior | 1.0040 | 0.6005 | 50.2% | 0.0054 |
| App prior (the one running in the app) | 1.0044 | 0.6007 | 50.2% | 0.0120 |
| Poisson regression | 1.0048 | 0.6010 | 50.2% | 0.0079 |
| Ordered logit | 1.0048 | 0.6010 | 50.1% | 0.0067 |
| Multinomial logistic | 1.0050 | 0.6011 | 50.1% | 0.0086 |
| Neural network | 1.0054 | 0.6015 | 50.0% | 0.0053 |
| XGBoost | 1.0059 | 0.6018 | 50.0% | 0.0069 |
| Random forest | 1.0068 | 0.6024 | 49.9% | 0.0092 |
| k-NN | 1.0140 | 0.6071 | 49.4% | 0.0182 |
| *Average rates* | *1.0760* | *0.6510* | *43.7%* | *0.0181* |
| Naive Bayes | 1.9287 | 0.7802 | 46.8% | 0.2049 |

**Log-loss behind the best model** (95% confidence interval; further right is worse):

![Log-loss behind the best model](backend/reports/process/img/6_models.png)

**Calibration:** forecast probability (horizontal axis) against the real frequency (vertical axis); the diagonal is perfect.

![Forecast probability against real frequency](backend/reports/process/img/6_calibration.png)

- **Good calibration:** the calibration slopes of the best model are 0.98 / 1.05 / 0.99 for win / draw / loss (1 is perfect).
- **Simple models win:** football results are very noisy, so linear models do as well as trees and neural networks, or better. Naive Bayes is right 46.8%
  of the time but far too confident, so its log-loss is worse than the average-rates benchmark.
- **Why the app does not use the best model:** it is only 0.0013 ± 0.0003 better than the app prior and covers only 18 divisions. The app prior covers 29 divisions, the European
  cups and national teams.
- **New matches, after the data ends** (4,307 matches in 29 leagues, 3 July – 11 December 2026): the app prior scores 1.0093; average rates 1.074; bookmakers 0.990.

### During the match

A replay of 15,256 ESPN matches (8/2024 – 6/2026), using only the score, the clock and red cards. The benchmark is the same model started from league averages:

| Minute | 0' | 30' | 60' | 75' | 90' |
|---|---|---|---|---|---|
| Log-loss | 0.9996 | 0.9020 | 0.7029 | 0.5470 | 0.2990 |
| Against the benchmark (negative is better) | −0.0692 | −0.0449 | −0.0197 | −0.0102 | −0.0029 |

- **Exact score** (138 StatsBomb matches held out): the real score is among the top 3 forecasts in 47.8% of matches at 0', 63.0% at 45' and 91.3% at 75'.
  The average win/draw/loss log-loss from 0' to 75' is 0.853, with an ECE of 3.4%. This set has been scored again over many versions, so it is for reference only.
- **ESPN data is enough:** on the same 138 matches, ESPN-like inputs are no worse than full StatsBomb data (a difference of 0.0006 ± 0.0017).
- **xG model** (logistic on the position of the shot): ROC-AUC 0.742 on 3,304 shots not used for training.

### Product

- Follows 32 competitions live, updated every 20 seconds; score matrix, probability chart over time, replays of past matches.
- "What-If" scenarios (goals, red cards) from a sentence in Vietnamese or English; custom matches; a graphics screen for commentators.
- The `/scorecard` page records forecasts **before** the result is known and then scores itself: this is the cleanest test of the system.
- Web (PWA) and Android: [download the APK](https://github.com/72finalboss/football_app/releases/download/android-latest/football-live-prob.apk). The iOS version is built on GitHub Actions.

## 8. Limitations

- **It does not beat the bookmakers yet** (0.014 behind in log-loss): the model has no starting line-ups or injury news.
- **It almost never picks a draw** as the likeliest result (recall 0.3%), although draw probabilities are right on average. The 10% of matches with the highest
  draw probability end in a draw 31.5% of the time, 1.2 times the usual rate.
- **The test set has been looked at many times** during development. The new matches and the `/scorecard` page are cleaner evidence.
- **Substitution suggestions** are only estimates; they have not been checked against real outcomes.

All the decisions and known limits: [`docs/PROCESS.md`](docs/PROCESS.md).

## 9. System architecture

```mermaid
flowchart TB
    RAW["Raw data<br/>football-data · StatsBomb · ESPN"] --> PIPE["ML process (Python)<br/>checks · EDA · training · evaluation"]
    PIPE --> PARAMS["calibrated_params.json"]
    PARAMS --> API["FastAPI backend<br/>pre-match + in-play models"]
    ESPN["ESPN live"] --> API
    API <--> DB[("SQLite / Postgres<br/>forecast log")]
    API -- "REST + WebSocket" --> WEB["Next.js<br/>Web · PWA · Android · iOS"]
    PARAMS --> WEB
```

| Layer | Technology | Folder |
|---|---|---|
| ML process | NumPy, SciPy, scikit-learn, XGBoost, Matplotlib | [`backend/scripts/`](backend/scripts), results in [`backend/reports/`](backend/reports) |
| Models and API | Python, FastAPI, SQLAlchemy, Redis (optional) | [`backend/app/`](backend/app) |
| Interface | Next.js 15, React 19, TypeScript, Tailwind CSS, Capacitor | [`frontend/`](frontend) |
| Deployment | Docker, Render, GitHub Actions | [`docker-compose.yml`](docker-compose.yml), [`render.yaml`](render.yaml) |

The browser has its own copy of the in-play model to run What-If and custom matches on the device; automated tests make sure the two copies give the same results.

## 10. Setup and running

**Option 1: Docker**

```bash
git clone https://github.com/72finalboss/football_app.git
cd football_app
docker compose up --build -d
```

If Docker says that a `liveprob-...` name or port 3000, 8000 or 6379 is already in use, an earlier copy is still running: run `docker compose down`
in that copy's folder and try again (this also deletes the matches saved in that copy).

**Option 2: run it directly** (Python 3.12, Node.js 22), each part in its own terminal. On Windows, use Command Prompt (`cmd`): by default PowerShell
blocks `activate` and `npm`, unless you have run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

```bash
# Backend
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000
```

```bash
# Interface
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000` (the app) and `http://localhost:8000/docs` (the API documentation). No API key is needed. If your network blocks ESPN, the replays still work.

**Running the ML process again** (in `backend/`, with the virtual environment active):

```bash
pip install -r requirements-research.txt
python scripts/ml_process.py         # 7 steps: sources, checks, EDA, features, training, evaluation, summary
python scripts/fit_and_backtest.py   # refit the app's models (about 35 minutes once the data is there)
```

This needs about 7 GB of raw data that is not in the repository. `fit_and_backtest.py` downloads most of what is missing, and **overwrites** the app's parameters
(`calibrated_params.json`). `ml_process.py` stops at step 1 if a file is missing or differs from the recorded one; what to do then is in [`docs/PROCESS.md`](docs/PROCESS.md).
Without the raw data you can still read every report and run the tests.

**Tests:** in `backend/`, `pip install -r requirements-research.txt` (once), then `pytest`; in `frontend/`, `npm run lint` and `npm test`.

## 11. Detailed documents

| Document | Content |
|---|---|
| [`docs/PROCESS.md`](docs/PROCESS.md) | The data and ML process step by step, the decisions and the reasons |
| [Summary of the last run](backend/reports/process/7_summary.md) | Results of the 7 steps, with links to each report |
| [Notebook (in Vietnamese)](backend/notebooks/prematch_process_vi.ipynb) | The whole pre-match process with charts |
| [`docs/LIVE_MODEL.md`](docs/LIVE_MODEL.md) | The app's models in detail, accuracy by minute and by data source |
| [`docs/OPERATIONS.md`](docs/OPERATIONS.md) | Deploying to Render, building for Android/iOS, live data sources |

Event data: Hudl StatsBomb Open Data. Results and odds: football-data.co.uk. Open data (CC0): martj42/international_results, openfootball.
