# ⚽ LiveProb Tactical v3.0 — StatsBomb-Calibrated Live Football & Exact Scoreline Engine

> **Nền tảng phân tích định lượng bóng đá trực tiếp hiệu chỉnh trên dữ liệu sự kiện thực tế StatsBomb (`118` trận · `2,831` cú sút · `433,871` sự kiện) dành cho Huấn Luyện Viên & Bình Luận Viên (`0' → 90'+ / 120'`): Dự Báo Tỉ Số Chính Xác Dixon-Coles (`#1 Score`, `Top 5`, Bảng `0–5+` `6×6`), Đồng Bộ ESPN Trực Tiếp Mỗi `20s`, Nhập Bất Kỳ Trận Đấu Nào (12 Giải UCL/UEL/Quốc tế + ESPN URL + Thống Kê Mùa MP/GF/GA), Thay Người Cầu Thủ Thực Tế (`Starter → Sub`), Chạm Sân Tính xG Hình Học & Luân Lưu 5 Lượt Markov trên Web, PWA, Android `.APK` & iOS `.IPA`.**

---

## ✨ Tính Năng Trọng Tâm v3.0 / Core Capabilities (Zero Heuristics · Zero Fake Data)

1. **Explicit Exact Scoreline Prediction & StatsBomb-Calibrated Engine (`tr.query(minute)`)**
   - **Exact Final Scoreline Forecast**: Tích chập tỉ số hiện tại $(g_H(t), g_A(t))$ với phân phối bàn thắng còn lại Bivariate Poisson + Dixon-Coles ($\hat{\rho} = -0.1017$), hiển thị trực tiếp **Tỉ số chung cuộc khả dĩ #1 (`#1 Most Likely Final Score`)**, **Top 5 tỉ số khả dĩ nhất (%)**, **Bàn thắng & xG chung cuộc dự kiến (`Projected FT Goals & xG`)**, và **Lưới xác suất tỉ số rút gọn `0–5+` (`6×6` tổng `100%`)**.
   - **Out-of-Sample Empirical Calibration (`fit_and_backtest.py`)**: Huấn luyện trên FIFA World Cup 2022 (`N=64`) & kiểm định ngoại mẫu trên UEFA Euro 2024 + Chung kết UCL (`N=54`):
     - **Dự báo tỉ số đầu trận (`0'`)**: `Top-1 = 20.4%`, `Top-3 = 46.3%`, `Goal MAE = 0.76`.
     - **Dự báo tỉ số trực tiếp trong trận**: `Top-1 = 32.6%`, `Top-3 = 65.6%`, `Goal MAE = 0.62` (đạt `48.1%` Top-1 & `94.4%` Top-3 ở phút `75'`), `1X2 Brier = 0.530`, `Log-Loss = 0.882`.
   - **Pure Event-Driven Momentum Wave**: Sóng áp lực tấn công tính hoàn toàn từ chuỗi sự kiện thực tế có trọng số mũ ($\Delta t$), không dùng hàm lượng giác giả lập.

2. **Real-Time 20-Second ESPN Live Auto-Polling & Universal "Any Match" Importer**
   - **20-Second Real-Time Live Polling**: Trận đấu đang diễn ra (`in-play`) từ ESPN tự động cập nhật tỉ số, thẻ đỏ, thay người, thống kê và tính lại dự báo tỉ số chung cuộc mỗi **20 giây** qua WebSocket (Redis cache `1h` chỉ áp dụng cho lịch thi đấu chưa đá / đã kết thúc & bảng xếp hạng).
   - **12 Giải Đấu + Nhập ESPN ID / URL Bất Kỳ**: Đồng bộ Ngoại Hạng Anh, La Liga, Serie A, Bundesliga, Ligue 1, **UEFA Champions League (UCL)**, **Europa League (UEL)**, Conference League, Nations League, Vòng loại World Cup & Giao hữu Quốc tế, hoặc dán trực tiếp bất kỳ **ESPN Event ID / URL** nào (`soccer/all/summary?event={id}`).
   - **Empirical Season Stats & CSV Squad Importer**: Tạo trận đấu bất kỳ từ thống kê mùa giải thực tế (**Số trận `MP`, Bàn thắng `GF`, Bàn thua `GA`** hoặc **`xG/90`, `xGA/90`**) kèm danh sách cầu thủ CSV.
   - **5 Trận Đấu Kinh Điển Dữ Liệu Thực StatsBomb**: Euro 2024 Final (`Spain vs England`), Euro 2024 QF (`Spain vs Germany`), World Cup 2022 Final (`Argentina vs France`), UCL 2005 Final (`AC Milan vs Liverpool`), và UCL 2018 Final (`Real Madrid vs Liverpool`).

3. **Coach's Sideline Decision Lab — Real Player Swaps & Calibrated Postures**
   - **Real Starter Out → Bench Sub In Engine**: Mô phỏng thay từng cầu thủ thực tế đang trên sân bằng cầu thủ dự bị dựa trên đóng góp `xG/90`, `xA/90`, pressing/phòng ngự thực tế và hệ số suy giảm thể lực theo số phút thi đấu, kèm bộ chọn cặp thay người tùy ý & chỉnh sửa đội hình CSV.
   - **StatsBomb-Calibrated Formation Postures**: Hiệu chỉnh từ `21,000+` phút chiến thuật StatsBomb cho **Khối Thấp (`5-4-1 / 3-5-2`)**, **Cân Bằng (`4-3-3`)**, **Pressing Cao (`4-2-3-1`)** và **Tổng Lực Tấn Công (`3-2-5 / 4-2-4`)**.

4. **Broadcast Caster Desk, Tap-on-Pitch Geometric Shot xG, Counterfactual WPA & 5-Taker Shootout**
   - **Tap-on-Pitch Geometric Logistic Shot xG (`AUC = 0.742`, `Brier = 0.0660`)**: Chạm trực tiếp lên mặt sân SVG để tính tức thì khoảng cách (m), góc sút mở ($^\circ$) và xác suất bàn thắng hình học Logistic.
   - **Exact Counterfactual Player WPA**: Định lượng giá trị mỗi cú sút / bàn thắng bằng đối chứng xác suất trước và sau pha dứt điểm thực tế.
   - **5-Taker + GK Save% + Sudden-Death Markov Shootout**: Giải quy hoạch động Poisson-Binomial 5 người sút luân lưu cụ thể, tỉ lệ cản phá của thủ môn và chuỗi Markov luân lưu đột tử.
   - **OBS / vMix Broadcast Overlay Studio (`/broadcast`)**: Đồ họa Lower-Third trực tiếp (hiển thị cả `#1 Predicted FT Score`) hỗ trợ nền tối, **Chroma Green (`#00FF00`)** và **Trong suốt (`Transparent`)**.

5. **Cross-Platform Distribution (Web PWA + Android `.APK` + Native iOS `.IPA`)**
   - Hỗ trợ đầy đủ **PWA**, bản cài đặt Android **`football-live-prob.apk` (`5.4 MB`)**, và native Capacitor iOS Xcode project + cloud macOS **`.IPA`** build cho iPhone / iPad.

6. **Editorial Obsidian Dark UI/UX (`v5`) & Animated `/broadcast` Studio**
   - **Minimalist Swiss-Tech Canvas (`#090A0C`) & Framer Motion Physics**: Font chữ `Plus Jakarta Sans` + `JetBrains Mono` (`tabular-nums`), hiệu ứng số lật Odometer (`ScoreDigit`), vòng sóng bàn thắng/thẻ đỏ (`LivePulseWave`) và đường gạch chân chia sẻ `layoutId`.
   - **Smooth Historical Timeline Scrubber**: Tua thanh thời gian (`0' → FT`) các trận đấu đã kết thúc mượt mà không làm giật hay tải lại toàn bộ trang.
   - **What-If Slide-Over Drawer (`⌘K`) — Voice, Red Cards & Chained Scenarios**: Hỗ trợ nhập liệu bằng giọng nói song ngữ (`Web Speech API`), ô nhập trực tiếp số thẻ đỏ mỗi đội (`0–4`), và ghép chuỗi 2–4 biến cố liên tiếp (Kèm thác xác suất & Ghost Curve).
   - **`Simple | Pro` Specialist Metrics Toggle**: Nút chuyển nhanh giữa chế độ **Cơ bản** (ẩn các chỉ số `xG`, `ρ`, `λ`, `Bayes ×`) và **Chuyên sâu** dành cho chuyên gia.
   - **Tab Toán Học & Độ Chính Xác (`Model & Math`)**: Trình bày 4 công thức cốt lõi bằng ngôn ngữ dễ hiểu, phân phối cường độ ghi bàn theo 15 phút, đường cong tin cậy StatsBomb và bảng độ chính xác ngoại mẫu (`94.4%` Top-3 ở phút `75'`).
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
# Backend (39/39 tests + ruff)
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