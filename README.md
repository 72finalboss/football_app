# ⚽ LiveProb Tactical v3.1 — StatsBomb-Calibrated Live Football & Exact Scoreline Engine

> **Nền tảng phân tích định lượng bóng đá trực tiếp hiệu chỉnh trên dữ liệu sự kiện thực tế Hudl / StatsBomb Open Data (`1,940` trận · `47,750` cú sút · `6,821,452` sự kiện) dành cho Huấn Luyện Viên & Bình Luận Viên (`0' → 90'+ / 120'`): Dự Báo Tỉ Số Chính Xác Dixon-Coles (`#1 Score`, `Top 5`, Bảng `0–5+` `6×6`), Đồng Bộ `32` Giải ESPN Trực Tiếp Mỗi `20s`, Duyệt Toàn Bộ `80` Mùa Giải StatsBomb (`3,961` Trận), Điền Nhanh CLB Top-5 Châu Âu OpenFootball (`2026-27` / `2025-26`), Thay Người Cầu Thủ Thực Tế (`Starter → Sub`), Chạm Sân Tính xG Hình Học & Luân Lưu 5 Lượt Markov trên Web, PWA, Android `.APK` & iOS `.IPA`.**

---

## ✨ Tính Năng Trọng Tâm v3.1 / Core Capabilities (Zero Heuristics · Zero Fake Data)

1. **Explicit Exact Scoreline Prediction & Multi-League StatsBomb Engine (`tr.query(minute)`)**
   - **Exact Final Scoreline Forecast**: Tích chập tỉ số hiện tại $(g_H(t), g_A(t))$ với phân phối bàn thắng còn lại Bivariate Poisson + Dixon-Coles ($\hat{\rho} = -0.0758$, $\kappa = 0.069$), hiển thị trực tiếp **Tỉ số chung cuộc khả dĩ #1 (`#1 Most Likely Final Score`)**, **Top 5 tỉ số khả dĩ nhất (%)**, **Bàn thắng & xG chung cuộc dự kiến (`Projected FT Goals & xG`)**, và **Lưới xác suất tỉ số rút gọn `0–5+` (`6×6` tổng `100%`)**.
   - **Large-Scale Out-of-Sample Empirical Calibration (`fit_and_backtest.py`)**: Huấn luyện trên **1,802 trận** (Ngoại Hạng Anh, La Liga, Serie A, Bundesliga, Ligue 1 `2015/16`, World Cup `2018 & 2022`, Euro `2020`, Bundesliga `23/24` Leverkusen & PL `03/04` Arsenal) & kiểm định độc lập ngoài mẫu trên **138 trận chưa từng thấy** (UEFA Euro `2024` + Copa América `2024` + AFCON `2023` + 3 Chung kết UCL):
     - **Phân loại 1X2 & Hiệu chuẩn (Out-of-Sample)**: `Macro ROC-AUC = 0.785` (trong trận **`0.802`**), `Macro F1 = 0.567` (trong trận **`0.595`**), `RPS = 0.149` (trong trận `0.141`), `1X2 Brier = 0.516`, `Log-Loss = 0.851`, sai số hiệu chuẩn **`ECE = 3.6%` (`0.036`)**.
     - **Dự báo tỉ số đầu trận (`0'`)**: `1X2 Brier = 0.613` (v3.2: `0.648`; tỉ lệ cơ sở `0.677`), `Top-1 = 21.7%`, `Top-3 = 46.4%`, `Goal MAE = 0.80`.
     - **Dự báo tỉ số trực tiếp trong trận**: `Top-1 = 31.4%`, `Top-3 = 67.5%`, `Goal MAE = 0.62` (đạt **`52.2%` Top-1** & **`91.3%` Top-3** ở phút `75'`).
   - **Leak-Free National-Team Priors (v3.3, `international_ratings.py`)**: Trận đội tuyển quốc gia (World Cup, Euro, Copa América, AFCON, Nations League, vòng loại, giao hữu) dùng λ₀ từ **Elo (chuẩn eloratings) × Poisson GLM suy giảm theo thời gian có xét sân trung lập**, chỉ dùng **50,093 trận quốc tế trước giờ bóng lăn** (`martj42/international_results`, CC0); siêu tham số chọn bằng walk-forward trên `4,147` trận `2016–2022`. Brier `0'` gộp `314` trận giải lớn: `0.645 → 0.601` (`+0.044 ± 0.016`). Kiểm định mới hoàn toàn chưa dùng khi tinh chỉnh (`2023-01 → 2026-11`, `3,266` trận): log-loss `0.838`.
   - **Leak-Free Club Priors (v3.4, `club_ratings.py`)**: Trận CLB dùng λ₀ từ **Elo × Poisson GLM suy giảm theo thời gian** trên **`227,300` trận của `29` hạng đấu** (`football-data.co.uk`, 1997–2026), chỉ dùng kết quả **trước ngày bóng lăn** (mốc cắt = ngày sớm hơn giữa feed và dữ liệu, chống lệch múi giờ). Siêu tham số chọn trên `2010–2015` (`40,695` trận); kiểm định mới `2016-07 → 2026-06` (`94,774` trận): log-loss **`1.0138`** vs tỉ lệ cơ sở hạng đấu `1.073` (Big-5: `0.978` vs `1.073`). **Phong độ dứt điểm (v3.7)**: một GLM Poisson thứ hai (cùng cửa sổ, suy giảm theo thời gian) trên **số cú sút** (`HS`/`AS` của football-data.co.uk, có cho 18 hạng đấu châu Âu) đo khả năng tạo và chặn cơ hội của mỗi đội — ít nhiễu hơn bàn thắng. Trên tập kiểm định `2010–2015` chọn: tất cả cú sút (so với sút trúng đích), chu kỳ bán rã `90` ngày, link `2.02` sang thang bàn thắng, trọng số (bàn thắng, cú sút, Elo) = (`0.2`, `0.3`, `0.5`); log-loss kiểm định `1.0155 → 1.0137`. Kiểm định mới: **`1.0161 → 1.0146`** (cải thiện `0.0016 ± 0.0002`; trên `58,709` trận có số cú sút: `1.0074 → 1.0049`, `0.0025 ± 0.0003`), Big-5 `0.9808 → 0.9799`. Chỉ dùng khi hai đội cùng một hệ thống giải quốc gia (xếp hạng cú sút chỉ so một đội với giải của nó: dùng cho trận Cúp châu Âu làm log-loss cúp tệ hơn ở cả mùa kiểm định lẫn mùa thử); giải không có số cú sút (MLS, Brasil, Nhật…) giữ nguyên prior bàn thắng. **Phong độ ngắn hạn & thăng hạng (v3.8)**: với trận hai đội cùng quốc gia, prior được hiệu chỉnh thêm log λ += β·x theo (1) **phong độ `5` trận giải gần nhất** (bàn thắng / bàn thua trung bình trừ mức trung bình của hạng đấu) và (2) **thăng hạng** (tỉ lệ có trọng số suy giảm các trận trong cửa sổ đá ở hạng đấu khác: ≈ `+1` với đội vừa lên hạng, giảm dần khi đội đá ở hạng mới). Hệ số ước lượng bằng hồi quy Poisson với prior làm offset trên `2010–2015`; một nhóm chỉ được giữ nếu cải thiện log-loss trên các mùa không dùng để ước lượng nó (chia đôi tại `2013-01`): `1.01997 → 1.01963`. Đội vừa lên hạng ghi ít hơn ~`3%` và để thủng nhiều hơn ~`4.7%` so với chỉ số của nó (chỉ số được tích lũy ở hạng dưới). **Số ngày nghỉ** đã thử và bị loại (chỉ cải thiện `0.00001`). Kiểm định mới `2016–2026`: **`1.0146 → 1.0138`** (`+0.0008 ± 0.0001`), Big-5 `0.9799 → 0.9781` (`+0.0017 ± 0.0002`); bỏ phong độ còn `1.0142`, bỏ thăng hạng còn `1.0141`; trận cúp châu Âu không đổi. Giải không có dữ liệu dùng walk-forward trong mùa (chỉ trận trước ngày thi đấu); trận đã kết thúc không bao giờ dùng bảng xếp hạng hiện tại. **Sức mạnh giải đấu (v3.5)**: `2,184` trận Cúp C1/C2/C3 (`openfootball/champions-league`, tỉ số 90') nối các giải với nhau (Elo cup K=`20`, offset quốc gia GLM τ=`8`, chọn trên UCL `2013–2016`); kiểm định mới trận cúp `2016-07 → 2026-06` (`1,783` trận): log-loss **`0.975`** vs `1.012` nếu coi các giải ngang nhau (cải thiện `0.037 ± 0.005`). Giải ngoài châu Âu (MLS, Brasil, Argentina, Mexico, Nhật) không có trận cúp nối → offset 0 (ngang một giải châu Âu trung bình).
   - **Prospective Ledger & Leakage Canaries (`prospective_ledger.py`, `tests/test_leakage_canaries.py`)**: Mỗi 30 phút, máy chủ đọc lịch ESPN (hôm qua / hôm nay / ngày mai) và **ghi dự báo `0'` vào SQLite chỉ khi trận CHƯA bắt đầu** (kiểm tra lại ở tầng DB và khi chấm điểm; bảng chỉ thêm, không sửa), rồi ghi kết quả `90'` khi trận kết thúc. `GET /api/v1/model/prospective-scorecard` trả về Brier / log-loss / RPS thật theo thời gian thực so với mức cơ sở trung bình giải, tách theo nguồn prior. Các bài test canary chứng minh mọi prior (chỉ số CLB, đội tuyển, ESPN, StatsBomb, fallback trong mùa) không đổi khi thêm kết quả "đầu độc" sau giờ bóng lăn hoặc khi truy vấn theo thứ tự ngược thời gian; chạy tự động trên GitHub Actions (`backend-tests.yml`). Sau khi huấn luyện lại, chạy `python scripts/sync_mirrors.py` để đồng bộ tham số sang `calibration_loader.py` và `localEngineFallback.ts`.
   - **Không có số tự đặt / No invented numbers (v3.6)**: Mọi hằng số mô hình đều được ước lượng từ dữ liệu (`calibrated_params.json`) hoặc là quy ước cấu trúc có nêu lý do (cửa sổ `10/5/15` phút của đặc trưng, mốc `65'` của hiệu ứng tỉ số, kích thước sân theo Luật 1). Đã bỏ: đội hình giả theo vị trí, xG ước lượng từ số cú sút tự đặt, cú sút giả khi ghi bàn thủ công, chế độ nhập Công/Thủ `1–100`, ngưỡng cắt (clamp) xác suất / λ / hệ số nhân, trận demo nhập tay và bảng CLB dự phòng. Khi thiếu dữ liệu, ứng dụng dùng trung bình đã hiệu chỉnh (λ₀ trung bình, bù giờ trung bình `4'`, chỉ số trung bình theo vị trí) hoặc không hiển thị tính năng (không có đội hình → không gợi ý thay người).
   - **Pure Event-Driven Momentum Wave**: Sóng áp lực tấn công tính hoàn toàn từ chuỗi sự kiện thực tế có trọng số mũ ($\Delta t$), không dùng hàm lượng giác giả lập.

2. **Real-Time 20-Second ESPN Live Auto-Polling & Universal "Any Match" Importer**
   - **Nguồn tỉ số trực tiếp & trạng thái**: Thứ tự ưu tiên `football-data.org` (token miễn phí, đặt `FOOTBALL_DATA_API_TOKEN` trong `backend/.env`, xem `backend/.env.example`) → API-Football (`FOOTBALL_API_KEY`) → scoreboard công khai của ESPN cho các giải còn lại. Máy chủ tự đồng bộ lịch hôm nay mỗi `60s`; nếu không nguồn nào hoạt động (ví dụ ESPN trả về `HTTP 403` với một số mạng), trang chủ hiển thị lý do và cách khắc phục (`GET /api/v1/live-feed/status`) thay vì âm thầm hiển thị dữ liệu demo.
   - **20-Second Real-Time Live Polling**: Trận đấu đang diễn ra (`in-play`) từ ESPN tự động cập nhật tỉ số, thẻ đỏ, thay người, thống kê và tính lại dự báo tỉ số chung cuộc mỗi **20 giây** qua WebSocket (Redis cache `1h` chỉ áp dụng cho lịch thi đấu chưa đá / đã kết thúc & bảng xếp hạng).
   - **32 Giải Đấu ESPN Toàn Cầu + Nhập ESPN ID / URL Bất Kỳ**: Đồng bộ Big-5 Châu Âu, **UEFA Champions League / Europa / Conference**, Eredivisie, Primeira Liga, Championship, Premiership, Super Lig, Copa Libertadores, AFC Champions League, MLS, Brasileirão, J1 League, Saudi Pro League, Euro, Copa América, Nations League & Vòng loại World Cup, hoặc dán trực tiếp bất kỳ **ESPN Event ID / URL** nào (`soccer/all/summary?event={id}`).
   - **Kho Hudl / StatsBomb Open Data 80 Mùa Giải (`3,961` Trận)**: Duyệt, tìm kiếm và nhập trực tiếp mọi trận đấu trong 80 mùa giải công khai kèm hệ số $(\lambda_H^0, \lambda_A^0)$ thực tế tính từ giải đấu.
   - **OpenFootball Big-5 Club Quick-Fill & Empirical Season Stats (`MP/GF/GA`)**: Điền nhanh thông số thực tế **`MP, GF, GA`** của các CLB Ngoại Hạng Anh, La Liga, Bundesliga, Serie A, Ligue 1 mùa **`2026-27` / `2025-26`** từ `openfootball/football.json` (chỉ số liệu thật; không truy cập được thì danh sách trống, không có số liệu dự phòng tự đặt), kèm đội hình CSV. λ₀ của trận tự tạo đến từ mô hình mùa giải đã hiệu chỉnh (co về trung bình `12` trận, cùng mô hình fallback walk-forward); để trống = số bàn trung bình đã hiệu chỉnh.

3. **Coach's Sideline Decision Lab — Real Player Swaps & Calibrated Postures**
   - **Real Starter Out → Bench Sub In Engine**: Mô phỏng thay từng cầu thủ thực tế đang trên sân bằng cầu thủ dự bị dựa trên `xG/90`, `xA/90` (co Empirical-Bayes về trung bình vị trí, StatsBomb) và hệ số suy giảm thể lực theo số phút: hệ số tấn công = `1 + (đóng góp người vào − người ra × thể lực) / tổng đóng góp trên sân`; không có hệ số phòng ngự cấp cầu thủ (dữ liệu không xác định được). Chỉ đề xuất khi có đội hình thật (ESPN / StatsBomb / CSV).
   - **StatsBomb-Calibrated Formation Postures**: Hệ số xG tấn công/phòng ngự **so với kỳ vọng theo sức mạnh hai đội** (chỉ tập train, `311,394` phút StatsBomb) cho **Khối Thấp (`5-4-1 / 3-5-2`)**, **Cân Bằng (`4-3-3`)** và **Pressing Cao (`4-2-3-1`)**; tư thế dưới `1,800` phút dữ liệu (Tổng Lực Tấn Công) không được cung cấp. Thẻ đỏ (`β_self = 0.42`, `β_opp = 0.52`) và độ mệt (pressing giảm `12%/35'`, sàn `0.67`) đều được hồi quy từ dữ liệu.

4. **Broadcast Caster Desk, Tap-on-Pitch Geometric Shot xG, Counterfactual WPA & 5-Taker Shootout**
   - **Tap-on-Pitch Geometric Logistic Shot xG (`ROC-AUC = 0.741`, `PR-AUC = 0.231`, `F1-Max = 0.284`, `Brier = 0.0707`)**: Huấn luyện trên `44,446` cú sút StatsBomb & kiểm định trên `3,304` cú sút độc lập; chạm trực tiếp lên mặt sân SVG để tính tức thì khoảng cách (m), góc sút mở ($^\circ$) và xác suất bàn thắng hình học Logistic.
   - **Exact Counterfactual Player WPA**: Định lượng giá trị mỗi cú sút / bàn thắng bằng đối chứng xác suất trước và sau pha dứt điểm thực tế.
   - **5-Taker + GK Save% + Sudden-Death Markov Shootout**: Giải quy hoạch động Poisson-Binomial 5 người sút luân lưu cụ thể, tỉ lệ cản phá của thủ môn và chuỗi Markov luân lưu đột tử. Tỉ lệ sút thành công trong loạt luân lưu (`64.4%`) và phần thủ môn cản phá (`25.4%`) ước lượng từ `13` loạt luân lưu StatsBomb (`118` lượt sút; mẫu nhỏ, sai số lớn); kỹ năng từng cầu thủ là tỉ lệ penalty co Beta-Binomial về trung bình.
   - **OBS / vMix Broadcast Overlay Studio (`/broadcast`)**: Đồ họa Lower-Third trực tiếp (hiển thị cả `#1 Predicted FT Score`) hỗ trợ nền tối, **Chroma Green (`#00FF00`)** và **Trong suốt (`Transparent`)**.

5. **Cross-Platform Distribution (Web PWA + Android `.APK` + Native iOS `.IPA`)**
   - Hỗ trợ đầy đủ **PWA**, bản cài đặt Android **`football-live-prob.apk`**, và native Capacitor iOS Xcode project + cloud macOS **`.IPA`** build cho iPhone / iPad.

6. **Editorial Obsidian Dark UI/UX (`v5`) & Animated `/broadcast` Studio**
   - **Minimalist Swiss-Tech Canvas (`#090A0C`) & Framer Motion Physics**: Font chữ `Plus Jakarta Sans` + `JetBrains Mono` (`tabular-nums`), hiệu ứng số lật Odometer (`ScoreDigit`), vòng sóng bàn thắng/thẻ đỏ (`LivePulseWave`) và đường gạch chân chia sẻ `layoutId`.
   - **Smooth Historical Timeline Scrubber**: Tua thanh thời gian (`0' → FT`) các trận đấu đã kết thúc mượt mà không làm giật hay tải lại toàn bộ trang.
   - **What-If Slide-Over Drawer (`⌘K`) — Voice, Red Cards & Chained Scenarios**: Hỗ trợ nhập liệu bằng giọng nói song ngữ (`Web Speech API`), ô nhập trực tiếp số thẻ đỏ mỗi đội (`0–4`), và ghép chuỗi 2–4 biến cố liên tiếp (Kèm thác xác suất & Ghost Curve).
   - **`Simple | Pro` Specialist Metrics Toggle**: Nút chuyển nhanh giữa chế độ **Cơ bản** (ẩn các chỉ số `xG`, `ρ`, `λ`, `Bayes ×`) và **Chuyên sâu** dành cho chuyên gia.
   - **Tab Toán Học & Độ Chính Xác (`Model & Math`)**: Trình bày 4 công thức cốt lõi bằng ngôn ngữ dễ hiểu, phân phối cường độ ghi bàn theo 15 phút, đường cong tin cậy StatsBomb (`ECE = 3.4%`) và bảng độ chính xác ngoại mẫu (`91.3%` Top-3 ở phút `75'`).
   - **Animated `/broadcast` OBS Lower-Third**: Thanh đồ họa TV trực tiếp có hiệu ứng lật tỉ số, chuyển động thanh xác suất 1X2 và hỗ trợ **Chroma `#0F0` / Alpha Trong suốt**.

---

## 🚀 Khởi Chạy Nhanh / Quick Start

### Docker Compose (1 lệnh)
```bash
docker compose up --build -d
```
- **Web & PWA App**: `http://localhost:3000` (`/broadcast` cho OBS Broadcast Overlay Studio)
- **FastAPI Swagger Docs**: `http://localhost:8000/docs`

### Local Development, Calibration & Tests
```bash
# Backend (101/101 tests + ruff)
cd backend && pip install -r requirements.txt && pytest -v && ruff check .
python3 scripts/fit_and_backtest.py   # Re-run StatsBomb MLE calibration & out-of-sample backtest
pip install -r requirements-research.txt   # optional: scikit-learn + xgboost for the two research scripts below
python3 scripts/compare_ml_algorithms.py  # 8 ML algorithms vs the app prior, same leak-free features & 2016-2026 test seasons
python3 scripts/predict_new_matches.py    # score matches played after the dataset cutoff (see "New matches")
uvicorn app.main:app --reload --port 8000

# Frontend (TypeScript + Next.js)
cd frontend && npm install && npm run lint && npm run dev

# Build Android .APK (Capacitor + Gradle)
cd frontend && npm run cap:sync:android && cd android && ./gradlew assembleDebug

# Build Native iOS App (Capacitor + Xcode on macOS — or download .IPA from GitHub Actions `Build iOS IPA`)
cd frontend && npm run cap:sync:ios && npx cap open ios
```

### Machine-learning algorithm comparison (pre-match 1X2)
`scripts/compare_ml_algorithms.py` trains every algorithm on the same leak-free features (club Elo; goals / points form over the last 5 and 20 league matches; shots and shots on target over the last 20; venue form; rest days; promotion; previous-season league averages — all from matches before kick-off) for 18 European divisions. Hyper-parameters are chosen on 2014/15–2015/16; every test season 2016/17–2025/26 (`61,844` matches) is predicted by a model refit on all earlier seasons. Bookmaker odds are never a feature. Report: `backend/reports/ml_algorithm_comparison.json`.

| Model | Log-loss | Brier | RPS | Accuracy | Gain vs app prior (± SE) |
|---|---|---|---|---|---|
| Multinomial logistic **+ app prior as features** | **1.0027** | 0.5996 | 0.2039 | 50.2% | +0.0017 ± 0.0003 |
| XGBoost + app prior | 1.0038 | 0.6004 | 0.2044 | 50.1% | +0.0005 ± 0.0003 |
| Poisson regression on goals → Dixon-Coles | 1.0043 | 0.6007 | 0.2045 | 50.1% | +0.0000 ± 0.0003 |
| **App prior** (Elo × Poisson GLMs on goals **and shots** + form & promotion, v3.8) | **1.0043** | 0.6007 | 0.2044 | 50.2% | — |
| Ordered logit (away < draw < home) | 1.0046 | 0.6008 | 0.2045 | 50.1% | −0.0003 ± 0.0004 |
| Multinomial logistic | 1.0047 | 0.6009 | 0.2046 | 50.1% | −0.0004 ± 0.0004 |
| MLP neural net (64-32, strongest L2) | 1.0054 | 0.6014 | 0.2048 | 50.0% | −0.0011 ± 0.0004 |
| *App prior v3.7 (goals and shots)* | *1.0055* | *0.6015* | *0.2048* | *50.2%* | *−0.0012* |
| XGBoost (depth 3) | 1.0060 | 0.6019 | 0.2051 | 50.0% | −0.0017 ± 0.0004 |
| Random forest | 1.0071 | 0.6026 | 0.2054 | 49.7% | −0.0028 ± 0.0004 |
| *App prior v3.6 (goals only)* | *1.0079* | *0.6032* | *0.2057* | *49.8%* | *−0.0036* |
| k-nearest neighbours (k=300) | 1.0140 | 0.6072 | 0.2074 | 49.4% | −0.0097 ± 0.0006 |
| Gaussian Naive Bayes | 1.9529 | 0.7878 | 0.2797 | 45.1% | −0.949 |
| League base rates | 1.0760 | 0.6510 | 0.2285 | 43.7% | — |
| *Bookmaker closing odds (reference)* | *0.9891* | *0.5904* | *0.1998* | *51.3%* | — |

Why: outcomes are noisy and mostly additive in team strength, so low-variance linear / count models win. The learners' edge over the goals-only prior (v3.6, 1.0079) came from features that prior ignored. v3.7 added **shot form** (1.0055) and v3.8 adds **last-5 form and promotion** (1.0043): the app's prior now ties the best standalone learner (Poisson regression, `+0.0000 ± 0.0003`) and beats every other one. Only stacking a learner on top of the app's prior still helps (`+0.0017 ± 0.0003`). Trees find few real interactions and give coarse probabilities. The MLP only matches linear models under heavy regularization. k-NN suffers in ~40 correlated dimensions. Naive Bayes counts the same strength signal many times and becomes overconfident. Draws are almost never the single likeliest outcome, so accuracy stays near 50% for every model; log-loss, Brier and RPS are the meaningful scores.

### New matches (outside the dataset)
The calibration data stops at `2026-07-01`. To test the model on matches it has never seen, download the 2026/27 season files of football-data.co.uk (`mmz4281/2627/{E0,E1,…}.csv` and `new/{USA,BRA,…}.csv`) into `backend/.statsbomb_cache/new_matches_2026_27/` and run `scripts/predict_new_matches.py`. Each match is predicted through the app's own path (`ClubRatingsIndex.predict_ids`) from results before kick-off only. Run of 2026-12-12 with the v3.8 prior (`4,253` rateable of `4,324` matches, `2026-07-03 → 2026-12-11`, 29 leagues): log-loss **`1.0098`** (v3.7: `1.0107`; v3.6: `1.0119`; Brier `0.604`, accuracy `50.3%`) vs league base rates `1.074` (gain `0.064`) and bookmaker closing odds `0.991` (reference only, never an input). The three best learners from the algorithm comparison, trained only on matches before the cutoff, were scored on the `2,399` new matches from the 18 European divisions that have shot data. There the app prior scores `0.9981` (v3.7: `0.9993`; v3.6: `1.0017`). The stacked XGBoost scores `0.9951` (`+0.0030 ± 0.0012`), the stacked logistic `0.9959` (`+0.0022 ± 0.0017`) and the Poisson regression `0.9985` (`−0.0005 ± 0.0017`). Closing odds score `0.9815`. As in the 2016–2026 test, the app now matches the best standalone learner, and only stacking on top of it still helps. Report: `backend/reports/new_matches_2026_27.json`.
