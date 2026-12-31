# Running and hosting LiveProb

How to run, test, build and host the app, and what runs on the server and on the viewer's device. The short version is in the
[README](../README.md); the models are in [`PROCESS.md`](PROCESS.md) (pre-match) and [`LIVE_MODEL.md`](LIVE_MODEL.md) (live).

## Run, test and build

### Docker Compose (one command)
```bash
docker compose up --build -d
```
- **Web & PWA App**: `http://localhost:3000` (`/broadcast` cho OBS Broadcast Overlay Studio)
- **FastAPI Swagger Docs**: `http://localhost:8000/docs`

### Local development, calibration and tests
```bash
# Backend (tests + ruff)
cd backend && pip install -r requirements.txt && pytest -v && ruff check .
python3 scripts/fit_and_backtest.py   # Re-run StatsBomb MLE calibration & holdout backtest (~35 min with the caches; downloads the 2024/25 ESPN scoreboards for the stoppage table, goal timing and club-name aliases if missing; ends with the report below)
python3 scripts/holdout_report.py --collect --write  # report-only holdouts (see "In-play accuracy by input level" in docs/LIVE_MODEL.md)
python3 scripts/eda_report.py   # data report -> backend/reports/eda.md: goals, results, stoppage and goal timing by competition and season, training vs holdout mix, missing shot counts, feed team names the ratings don't resolve
pip install -r requirements-research.txt   # optional: scikit-learn, xgboost and matplotlib for the three scripts below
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

- **Nguồn tỉ số trực tiếp & trạng thái**: Thứ tự ưu tiên: scoreboard công khai của ESPN (đầy đủ sự kiện, thẻ đỏ, thống kê) → `football-data.org` (token miễn phí, đặt `FOOTBALL_DATA_API_TOKEN` trong `backend/.env`, xem `backend/.env.example`) cho các giải ESPN không trả lời → API-Football (`FOOTBALL_API_KEY`). Hai nguồn sau chỉ có tỉ số & thời gian; một trận đang theo dõi từ chúng tự chuyển sang ESPN (giữ nguyên `match_id`) khi ESPN hoạt động trở lại. Máy chủ tự đồng bộ lịch hôm nay mỗi `60s`; nếu không nguồn nào hoạt động (ví dụ ESPN trả về `HTTP 403` với một số mạng), trang chủ hiển thị lý do và cách khắc phục (`GET /api/v1/live-feed/status`) thay vì âm thầm hiển thị dữ liệu demo.
- **20-Second Real-Time Live Polling**: Trận đấu đang diễn ra (`in-play`) từ ESPN tự động cập nhật tỉ số, thẻ đỏ, thay người, thống kê và tính lại dự báo tỉ số chung cuộc mỗi **20 giây** qua WebSocket (Redis cache `1h` chỉ áp dụng cho lịch thi đấu chưa đá / đã kết thúc & bảng xếp hạng). Giữa hai lần tải bản tin đầy đủ của trận (`summary`, tải lại sau mỗi 50 giây), đồng hồ và thống kê lấy từ bảng tỉ số của giải (`scoreboard`, một yêu cầu cho mọi trận của giải) khi bảng này cho cùng tỉ số và thẻ đỏ; có bàn thắng, thẻ đỏ hay hết trận thì bản tin được tải ngay. Vì vậy thay người có thể đến chậm khoảng một phút.
- **32 Giải Đấu ESPN Toàn Cầu + Nhập ESPN ID / URL Bất Kỳ**: Đồng bộ Big-5 Châu Âu, **UEFA Champions League / Europa / Conference**, Eredivisie, Primeira Liga, Championship, Premiership, Super Lig, Copa Libertadores, AFC Champions League, MLS, Brasileirão, J1 League, Saudi Pro League, Euro, Copa América, Nations League & Vòng loại World Cup, hoặc dán trực tiếp bất kỳ **ESPN Event ID / URL** nào (`soccer/all/summary?event={id}`).
- **Kho Hudl / StatsBomb Open Data 80 Mùa Giải (`3,961` Trận)**: Duyệt, tìm kiếm và nhập trực tiếp mọi trận đấu trong 80 mùa giải công khai kèm hệ số $(\lambda_H^0, \lambda_A^0)$ thực tế tính từ giải đấu.
- **OpenFootball Big-5 Club Quick-Fill & Empirical Season Stats (`MP/GF/GA`)**: Điền nhanh thông số thực tế **`MP, GF, GA`** của các CLB Ngoại Hạng Anh, La Liga, Bundesliga, Serie A, Ligue 1 mùa **`2026-27` / `2025-26`** từ `openfootball/football.json` (chỉ số liệu thật; không truy cập được thì danh sách trống, không có số liệu dự phòng tự đặt), kèm đội hình CSV. λ₀ của trận tự tạo đến từ mô hình mùa giải đã hiệu chỉnh (co về trung bình `12` trận, cùng mô hình fallback walk-forward); để trống = số bàn trung bình đã hiệu chỉnh.
