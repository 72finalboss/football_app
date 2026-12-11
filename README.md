# ⚽ LiveProb Tactical v3.1 — StatsBomb-Calibrated Live Football & Exact Scoreline Engine

> **Nền tảng phân tích định lượng bóng đá trực tiếp hiệu chỉnh trên dữ liệu sự kiện thực tế Hudl / StatsBomb Open Data (`1,940` trận · `47,750` cú sút · `6,821,452` sự kiện) dành cho Huấn Luyện Viên & Bình Luận Viên (`0' → 90'+ / 120'`): Dự Báo Tỉ Số Chính Xác Dixon-Coles (`#1 Score`, `Top 5`, Bảng `0–5+` `6×6`), Đồng Bộ `32` Giải ESPN Trực Tiếp Mỗi `20s`, Duyệt Toàn Bộ `80` Mùa Giải StatsBomb (`3,961` Trận), Điền Nhanh CLB Top-5 Châu Âu OpenFootball (`2026-27` / `2025-26`), Thay Người Cầu Thủ Thực Tế (`Starter → Sub`), Chạm Sân Tính xG Hình Học & Luân Lưu 5 Lượt Markov trên Web, PWA, Android `.APK` & iOS `.IPA`.**

---

## ✨ Tính Năng Trọng Tâm v3.1 / Core Capabilities (Zero Heuristics · Zero Fake Data)

1. **Explicit Exact Scoreline Prediction & Multi-League StatsBomb Engine (`tr.query(minute)`)**
   - **Exact Final Scoreline Forecast**: Tích chập tỉ số hiện tại $(g_H(t), g_A(t))$ với phân phối bàn thắng còn lại Bivariate Poisson + Dixon-Coles ($\hat{\rho} = -0.0776$, $\kappa = 0.210$), hiển thị trực tiếp **Tỉ số chung cuộc khả dĩ #1 (`#1 Most Likely Final Score`)**, **Top 5 tỉ số khả dĩ nhất (%)**, **Bàn thắng & xG chung cuộc dự kiến (`Projected FT Goals & xG`)**, và **Lưới xác suất tỉ số rút gọn `0–5+` (`6×6` tổng `100%`)**.
   - **Large-Scale Out-of-Sample Empirical Calibration (`fit_and_backtest.py`)**: Huấn luyện trên **1,802 trận** (Ngoại Hạng Anh, La Liga, Serie A, Bundesliga, Ligue 1 `2015/16`, World Cup `2018 & 2022`, Euro `2020`, Bundesliga `23/24` Leverkusen & PL `03/04` Arsenal) & kiểm định độc lập ngoài mẫu trên **138 trận chưa từng thấy** (UEFA Euro `2024` + Copa América `2024` + AFCON `2023` + 3 Chung kết UCL):
     - **Phân loại 1X2 & Hiệu chuẩn (Out-of-Sample)**: `Macro ROC-AUC = 0.784` (trong trận **`0.802`**), `Macro F1 = 0.566` (trong trận **`0.593`**), `RPS = 0.150` (trong trận `0.142`), `1X2 Brier = 0.517`, `Log-Loss = 0.854`, sai số hiệu chuẩn **`ECE = 3.11%` (`0.0311`)**.
     - **Dự báo tỉ số đầu trận (`0'`)**: `1X2 Brier = 0.616` (v3.2: `0.648`), `Top-1 = 21.7%`, `Top-3 = 45.7%`, `Goal MAE = 0.80`.
     - **Dự báo tỉ số trực tiếp trong trận**: `Top-1 = 32.8%`, `Top-3 = 66.4%`, `Goal MAE = 0.62` (đạt **`52.2%` Top-1** & **`91.3%` Top-3** ở phút `75'`).
   - **Leak-Free National-Team Priors (v3.3, `international_ratings.py`)**: Trận đội tuyển quốc gia (World Cup, Euro, Copa América, AFCON, Nations League, vòng loại, giao hữu) dùng λ₀ từ **Elo (chuẩn eloratings) × Poisson GLM suy giảm theo thời gian có xét sân trung lập**, chỉ dùng **50,093 trận quốc tế trước giờ bóng lăn** (`martj42/international_results`, CC0); siêu tham số chọn bằng walk-forward trên `4,147` trận `2016–2022`. Brier `0'` gộp `314` trận giải lớn: `0.645 → 0.601` (`+0.044 ± 0.016`). Kiểm định mới hoàn toàn chưa dùng khi tinh chỉnh (`2023-01 → 2026-11`, `3,266` trận): log-loss `0.838`.
   - **Leak-Free Club Priors (v3.4, `club_ratings.py`)**: Trận CLB dùng λ₀ từ **Elo × Poisson GLM suy giảm theo thời gian** trên **`227,300` trận của `29` hạng đấu** (`football-data.co.uk`, 1997–2026), chỉ dùng kết quả **trước ngày bóng lăn** (mốc cắt = ngày sớm hơn giữa feed và dữ liệu, chống lệch múi giờ). Siêu tham số chọn trên `2010–2015` (`40,695` trận); kiểm định mới `2016-07 → 2026-06` (`94,774` trận): log-loss **`1.016`** vs tỉ lệ cơ sở hạng đấu `1.073` (Big-5: `0.981` vs `1.073`). Giải không có dữ liệu dùng walk-forward trong mùa (chỉ trận trước ngày thi đấu); trận đã kết thúc không bao giờ dùng bảng xếp hạng hiện tại. Giả định: trận cúp châu Âu coi các giải mạnh ngang nhau.
   - **Prospective Ledger & Leakage Canaries (`prospective_ledger.py`, `tests/test_leakage_canaries.py`)**: Mỗi 30 phút, máy chủ đọc lịch ESPN (hôm qua / hôm nay / ngày mai) và **ghi dự báo `0'` vào SQLite chỉ khi trận CHƯA bắt đầu** (kiểm tra lại ở tầng DB và khi chấm điểm; bảng chỉ thêm, không sửa), rồi ghi kết quả `90'` khi trận kết thúc. `GET /api/v1/model/prospective-scorecard` trả về Brier / log-loss / RPS thật theo thời gian thực so với mức cơ sở trung bình giải, tách theo nguồn prior. Các bài test canary chứng minh mọi prior (chỉ số CLB, đội tuyển, ESPN, StatsBomb, fallback trong mùa) không đổi khi thêm kết quả "đầu độc" sau giờ bóng lăn hoặc khi truy vấn theo thứ tự ngược thời gian; chạy tự động trên GitHub Actions (`backend-tests.yml`). Sau khi huấn luyện lại, chạy `python scripts/sync_mirrors.py` để đồng bộ tham số sang `calibration_loader.py` và `localEngineFallback.ts`.
   - **Pure Event-Driven Momentum Wave**: Sóng áp lực tấn công tính hoàn toàn từ chuỗi sự kiện thực tế có trọng số mũ ($\Delta t$), không dùng hàm lượng giác giả lập.

2. **Real-Time 20-Second ESPN Live Auto-Polling & Universal "Any Match" Importer**
   - **20-Second Real-Time Live Polling**: Trận đấu đang diễn ra (`in-play`) từ ESPN tự động cập nhật tỉ số, thẻ đỏ, thay người, thống kê và tính lại dự báo tỉ số chung cuộc mỗi **20 giây** qua WebSocket (Redis cache `1h` chỉ áp dụng cho lịch thi đấu chưa đá / đã kết thúc & bảng xếp hạng).
   - **32 Giải Đấu ESPN Toàn Cầu + Nhập ESPN ID / URL Bất Kỳ**: Đồng bộ Big-5 Châu Âu, **UEFA Champions League / Europa / Conference**, Eredivisie, Primeira Liga, Championship, Premiership, Super Lig, Copa Libertadores, AFC Champions League, MLS, Brasileirão, J1 League, Saudi Pro League, Euro, Copa América, Nations League & Vòng loại World Cup, hoặc dán trực tiếp bất kỳ **ESPN Event ID / URL** nào (`soccer/all/summary?event={id}`).
   - **Kho Hudl / StatsBomb Open Data 80 Mùa Giải (`3,961` Trận)**: Duyệt, tìm kiếm và nhập trực tiếp mọi trận đấu trong 80 mùa giải công khai kèm hệ số $(\lambda_H^0, \lambda_A^0)$ thực tế tính từ giải đấu.
   - **OpenFootball Big-5 Club Quick-Fill & Empirical Season Stats (`MP/GF/GA`)**: Điền nhanh thông số thực tế **`MP, GF, GA`** của các CLB Ngoại Hạng Anh, La Liga, Bundesliga, Serie A, Ligue 1 mùa **`2026-27` / `2025-26`** từ `openfootball/football.json`, kèm nhập liệu **`xG/90`, `xGA/90`** & đội hình CSV.

3. **Coach's Sideline Decision Lab — Real Player Swaps & Calibrated Postures**
   - **Real Starter Out → Bench Sub In Engine**: Mô phỏng thay từng cầu thủ thực tế đang trên sân bằng cầu thủ dự bị dựa trên đóng góp `xG/90`, `xA/90`, pressing/phòng ngự thực tế và hệ số suy giảm thể lực theo số phút thi đấu, kèm bộ chọn cặp thay người tùy ý & chỉnh sửa đội hình CSV.
   - **StatsBomb-Calibrated Formation Postures**: Hệ số xG tấn công/phòng ngự **so với kỳ vọng theo sức mạnh hai đội** (chỉ tập train, `311,394` phút StatsBomb) cho **Khối Thấp (`5-4-1 / 3-5-2`)**, **Cân Bằng (`4-3-3`)** và **Pressing Cao (`4-2-3-1`)**; tư thế dưới `1,800` phút dữ liệu (Tổng Lực Tấn Công) không được cung cấp. Thẻ đỏ (`β_self = 0.42`, `β_opp = 0.52`) và độ mệt (pressing giảm `12%/35'`, sàn `0.67`) đều được hồi quy từ dữ liệu.

4. **Broadcast Caster Desk, Tap-on-Pitch Geometric Shot xG, Counterfactual WPA & 5-Taker Shootout**
   - **Tap-on-Pitch Geometric Logistic Shot xG (`ROC-AUC = 0.741`, `PR-AUC = 0.231`, `F1-Max = 0.284`, `Brier = 0.0707`)**: Huấn luyện trên `44,446` cú sút StatsBomb & kiểm định trên `3,304` cú sút độc lập; chạm trực tiếp lên mặt sân SVG để tính tức thì khoảng cách (m), góc sút mở ($^\circ$) và xác suất bàn thắng hình học Logistic.
   - **Exact Counterfactual Player WPA**: Định lượng giá trị mỗi cú sút / bàn thắng bằng đối chứng xác suất trước và sau pha dứt điểm thực tế.
   - **5-Taker + GK Save% + Sudden-Death Markov Shootout**: Giải quy hoạch động Poisson-Binomial 5 người sút luân lưu cụ thể, tỉ lệ cản phá của thủ môn và chuỗi Markov luân lưu đột tử.
   - **OBS / vMix Broadcast Overlay Studio (`/broadcast`)**: Đồ họa Lower-Third trực tiếp (hiển thị cả `#1 Predicted FT Score`) hỗ trợ nền tối, **Chroma Green (`#00FF00`)** và **Trong suốt (`Transparent`)**.

5. **Cross-Platform Distribution (Web PWA + Android `.APK` + Native iOS `.IPA`)**
   - Hỗ trợ đầy đủ **PWA**, bản cài đặt Android **`football-live-prob.apk`**, và native Capacitor iOS Xcode project + cloud macOS **`.IPA`** build cho iPhone / iPad.

6. **Editorial Obsidian Dark UI/UX (`v5`) & Animated `/broadcast` Studio**
   - **Minimalist Swiss-Tech Canvas (`#090A0C`) & Framer Motion Physics**: Font chữ `Plus Jakarta Sans` + `JetBrains Mono` (`tabular-nums`), hiệu ứng số lật Odometer (`ScoreDigit`), vòng sóng bàn thắng/thẻ đỏ (`LivePulseWave`) và đường gạch chân chia sẻ `layoutId`.
   - **Smooth Historical Timeline Scrubber**: Tua thanh thời gian (`0' → FT`) các trận đấu đã kết thúc mượt mà không làm giật hay tải lại toàn bộ trang.
   - **What-If Slide-Over Drawer (`⌘K`) — Voice, Red Cards & Chained Scenarios**: Hỗ trợ nhập liệu bằng giọng nói song ngữ (`Web Speech API`), ô nhập trực tiếp số thẻ đỏ mỗi đội (`0–4`), và ghép chuỗi 2–4 biến cố liên tiếp (Kèm thác xác suất & Ghost Curve).
   - **`Simple | Pro` Specialist Metrics Toggle**: Nút chuyển nhanh giữa chế độ **Cơ bản** (ẩn các chỉ số `xG`, `ρ`, `λ`, `Bayes ×`) và **Chuyên sâu** dành cho chuyên gia.
   - **Tab Toán Học & Độ Chính Xác (`Model & Math`)**: Trình bày 4 công thức cốt lõi bằng ngôn ngữ dễ hiểu, phân phối cường độ ghi bàn theo 15 phút, đường cong tin cậy StatsBomb (`ECE = 3.09%`) và bảng độ chính xác ngoại mẫu (`91.3%` Top-3 ở phút `75'`).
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
# Backend (77/77 tests + ruff)
cd backend && pip install -r requirements.txt && pytest -v && ruff check .
python3 scripts/fit_and_backtest.py   # Re-run StatsBomb MLE calibration & out-of-sample backtest
uvicorn app.main:app --reload --port 8000

# Frontend (TypeScript + Next.js)
cd frontend && npm install && npm run lint && npm run dev

# Build Android .APK (Capacitor + Gradle)
cd frontend && npm run cap:sync:android && cd android && ./gradlew assembleDebug

# Build Native iOS App (Capacitor + Xcode on macOS — or download .IPA from GitHub Actions `Build iOS IPA`)
cd frontend && npm run cap:sync:ios && npx cap open ios
```