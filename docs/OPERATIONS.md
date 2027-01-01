[Tiếng Việt](OPERATIONS.vi.md) · **English**

# Running and hosting LiveProb

How to run, test, build and host the app, and what runs on the server and on the viewer's device. The short version is in the
[README](../README.en.md); the models are in [`PROCESS.md`](PROCESS.md) (pre-match) and [`LIVE_MODEL.md`](LIVE_MODEL.md) (live).

## Run, test and build

### Docker Compose (one command)
```bash
docker compose up --build -d
```
- **Web & PWA App**: `http://localhost:3000` (`/broadcast` for the OBS Broadcast Overlay Studio)
- **FastAPI Swagger Docs**: `http://localhost:8000/docs`

### Local development, calibration and tests
```bash
# Backend (tests + ruff). requirements-research.txt: scikit-learn, xgboost and matplotlib, for the tests and the last three scripts below; the app does not need them
cd backend && pip install -r requirements.txt -r requirements-research.txt && pytest -v && ruff check .
python3 scripts/fit_and_backtest.py   # Re-run StatsBomb MLE calibration & holdout backtest (~35 min with the caches; downloads the 2024/25 ESPN scoreboards for the stoppage table, goal timing and club-name aliases if missing; ends with the report below)
python3 scripts/holdout_report.py --collect --write  # report-only holdouts (see "In-play accuracy by input level" in docs/LIVE_MODEL.md)
python3 scripts/eda_report.py   # data report -> backend/reports/eda.md: goals, results, stoppage and goal timing by competition and season, training vs holdout mix, missing shot counts, feed team names the ratings don't resolve
python3 scripts/ml_process.py             # the data and ML process in 7 steps, from raw files to reports (see docs/PROCESS.md)
python3 scripts/compare_ml_algorithms.py  # 8 ML algorithms vs the app prior, same leak-free features & 2016-2026 test seasons
python3 scripts/predict_new_matches.py    # score matches played after the dataset cutoff (see "New matches" in docs/LIVE_MODEL.md)
uvicorn app.main:app --reload --port 8000

# Frontend (TypeScript + Next.js)
cd frontend && npm install && npm run lint && npm test && npm run dev

# Build Android .APK (Capacitor + Gradle)
cd frontend && npm run cap:sync:android && cd android && ./gradlew assembleDebug

# Build Native iOS App (Capacitor + Xcode on macOS — or download .IPA from GitHub Actions `Build iOS IPA`)
cd frontend && npm run cap:sync:ios && npx cap open ios
```

## Hosted backend (Render)
The phone builds have no backend of their own: they call the URL baked in at build time. The backend runs as a free
Render web service from `render.yaml` (Docker, region Singapore, HTTPS + WebSockets). It needs ~260 MB of the 512 MB.
Free instances have 0.1 CPU and spin down after 15 min without traffic: waking takes ~1 min, and the first ESPN sync
after a start takes several minutes more (the lobby says so). `KEEP_AWAKE=true` (set in `render.yaml`) makes the app
request its own `/api/v1/health` every 5 min so it does not spin down (~744 of the 750 free instance hours a month).
The disk is wiped on every restart, so the prospective ledger and the finished matches are kept in an external Postgres
(`DATABASE_URL`).
The image runs numpy with one BLAS thread (`OPENBLAS_NUM_THREADS=1` in `backend/Dockerfile`): the host can show 24
CPUs to a container allowed 0.1, and a thread per CPU made the rating math 20-30x slower there (in a `--cpus 0.1`
container the first sync after a start took 394 s with 24 threads, 86 s with one).
The results behind the ratings are downloaded on first use and again after 12 h. The old ratings stay in use until the
new ones are ready, and a failed download is tried again after 10 minutes.

1. Deploy: Render Dashboard > New > Blueprint > connect this repo > pick the branch > Deploy Blueprint. Every push that
   changes `backend/` redeploys. Provider keys (`FOOTBALL_DATA_API_TOKEN`) and `DATABASE_URL` go in the service's
   Environment tab, never in `render.yaml`. Supabase (free): Connect > "Session pooler" URL (port 5432, IPv4) with
   `?sslmode=require` (`backend/.env.example`). `GET /api/v1/health` shows `database.connected` and `keep_awake`; the
   service log says why a database could not be reached, and the app tries again every minute.
2. Phone builds: repository variable `BACKEND_URL=https://<service>.onrender.com`. The APK / IPA workflows then build
   with `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_WS_URL` (wss://) set. Every push to `main` puts the APK on the
   `android-latest` release, which the website's Android link downloads. Each build is signed with its own key, so
   uninstall the old app before installing a new one.
3. Local web app against the hosted backend:
   `BACKEND_INTERNAL_URL=https://<service>.onrender.com NEXT_PUBLIC_WS_URL=wss://<service>.onrender.com npm run dev`.

## What runs where (per-device sandbox)
Every viewer shares the server's matches, so the server never lets a client change one. Real ESPN matches and the
StatsBomb replays are read-only there: no route changes a match (applying a `simulate-swap` is refused with 403), and
the WebSocket only pushes. What a viewer changes runs on their own device (`frontend/src/lib/local/`), with the
same engine the parity tests check against the backend's:
- **Replays**: `GET /matches/{id}/seed` gives the whole match once; play, pause, seek, speed and every edit then run on
  the device, for that viewer only.
- **Open in Sandbox**: on a live match, copies it to the device at the minute it is at. The copy shows exactly what
  the live match showed, then every control works on it.
- **Custom matches**: made, played and kept on the device. **What-If** also runs on the device.
- **StatsBomb imports**: `GET /statsbomb/seed` prepares any Open Data match for the device that asked, which then keeps
  and plays it; the server never lists it. One match is prepared at a time (a request that waits 30 s for its turn
  gets 503 with `Retry-After`), its files at most 15 MB and parsed in a worker thread, and the last 16 are kept.
- **ESPN imports and syncs with a competition or date filter**: the server polls those matches for the devices that
  follow them, but keeps them off the shared list (`GET /matches?follow=<ids>` adds them for one device). It keeps
  at most 40 in all (past that, the one asked for longest ago goes first: a lobby listing it or a page showing it
  counts as asking, and one someone is watching never goes), and never writes them to the prospective ledger. Only the
  shared sync (no filter, as the auto-sync runs it) adds to everyone's list, and no match leaves that list because it
  is old. The lobby's date button chooses how far back to show it (7 days unless the viewer picks otherwise):
  `GET /matches?since=<time>`.
- **Old matches after a restart**: once a match on everyone's list is finished, it is written to the database
  (`saved_matches`, checked every minute) and put back when the server starts. Matches in play or still to play are
  not written: ESPN lists them again. Nothing deletes a saved match (about 30 KB each before Postgres compresses it).
  When two servers run at once (a deploy), the version that followed the match for longer is the one kept.
- **Two-leg ties**: a second leg's qualification odds count the first leg, read from ESPN's aggregate and head-to-head
  list. They are not shown for a first leg, when the first leg's score is not known (football-data.org does not send
  it), or in the Concacaf and African club cups (away goals decide a level tie there, which the engine does not model).
- **Single-match knockouts**: the World Cup, Club World Cup, Euro, Africa Cup of Nations, Asian Cup and AFC Champions
  League show qualification odds from their first knockout round on. A cup that goes straight to penalties in its early
  rounds shows none there, as the engine always plays extra time first.
- **Matches called off**: one abandoned while it is played stops being live and keeps its last minute and score; it goes
  on, or starts over, when ESPN says so. One postponed or cancelled before kick-off stays listed as not played.
- **Goal minutes of finished matches**: a match first seen after full time gets its goals and red cards at their real
  minutes, from the list in ESPN's scoreboard. The list is used only when it adds up to the score (`14,391` of `14,629`
  cached matches with goals); otherwise the goals show at the final minute. The auto-sync reads only ESPN's current
  list, so a match that has already left it is corrected by syncing its league for that date, in the import window or
  with `POST /matches/sync-external` and `{"leagues": ["ita.1"], "date": "20261220"}`.
- **Penalty shoot-outs**: once one is over, its winner is through (100%), read from ESPN's shoot-out score or from the
  kicks of a StatsBomb replay. A replay shows it only from the final whistle on: an earlier minute keeps its forecast.
- **Alert rules**: kept and checked on the device.

The device keeps these matches in localStorage (one entry per match, at most 30, the least recently changed dropped
first), so they survive reloads and app restarts, and nobody else sees them; its follows (at most 40, for 3 days)
and alert rules too. Supabase's `custom_matches`, `alert_rules` and `what_if_logs` tables are no longer read or
written.

## Live feeds and imports

- **Live score sources & status**: In order of priority: ESPN's public scoreboard (full events, red cards, statistics) → `football-data.org` (free token, set `FOOTBALL_DATA_API_TOKEN` in `backend/.env`, see `backend/.env.example`) for the leagues ESPN does not answer → API-Football (`FOOTBALL_API_KEY`). The last two only have the score & the clock; a match being followed from them switches to ESPN by itself (keeping its `match_id`) once ESPN works again. The server syncs today's schedule every `60s`; if no source works (for example, ESPN answers some networks with `HTTP 403`), the home page shows the reason and how to fix it (`GET /api/v1/live-feed/status`) instead of silently showing demo data.
- **Live updates every 20 seconds**: Matches in play (`in-play`) from ESPN update their score, red cards, substitutions and statistics, and recompute the final score forecast, every **20 seconds** over the WebSocket (the `1h` Redis cache applies only to fixtures not yet played / finished & standings). Between two downloads of a match's full report (`summary`, downloaded again every 50 seconds), the clock and statistics come from the league's scoreboard (`scoreboard`, one request for all the league's matches) as long as it gives the same score and red cards; on a goal, a red card or the end of the match the report is downloaded at once. Substitutions can therefore arrive about a minute late.
- **32 ESPN competitions worldwide + import of any ESPN ID / URL**: Syncs the European Big-5, **UEFA Champions League / Europa / Conference**, Eredivisie, Primeira Liga, Championship, Premiership, Super Lig, Copa Libertadores, AFC Champions League, MLS, Brasileirão, J1 League, Saudi Pro League, Euro, Copa América, Nations League & World Cup qualifiers, or paste any **ESPN Event ID / URL** directly (`soccer/all/summary?event={id}`).
- **Hudl / StatsBomb Open Data library, 80 seasons (`3,961` matches)**: Browse, search and import any match of the 80 public seasons, with real $(\lambda_H^0, \lambda_A^0)$ values computed from its competition.
- **OpenFootball Big-5 club quick-fill & real season figures (`MP/GF/GA`)**: Fills in the real **`MP, GF, GA`** of the Premier League, La Liga, Bundesliga, Serie A and Ligue 1 clubs for **`2026-27` / `2025-26`** from `openfootball/football.json` (real figures only; if it cannot be reached the list is empty, with no invented fallback figures), plus line-ups from CSV. The λ₀ of a custom match comes from the calibrated season model (shrunk to the average with a weight of `12` matches, the same model as the walk-forward fallback); left empty = the calibrated average goals.
