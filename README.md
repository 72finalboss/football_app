# ⚽ LiveProb Pro (v2) — Live Match Win-Probability, +EV Markets & "What-If" Terminal

> **Nền tảng phân tích định lượng bóng đá trực tiếp thế hệ mới (`0' → 90'+`): Cập nhật cường độ Bayesian theo xG/áp lực sân, Bản đồ nhiệt tỉ số chính xác 11×11, Bảng kèo Fair Odds & +EV/Kelly, Bản đồ sút xG, WPA cầu thủ, Loại trực tiếp 2 lượt (Hiệp phụ + Luân lưu) và Chuỗi What-If đa bước trên Web, PWA & Android APK.**

---

## ✨ Tính Năng Nổi Bật / Pro Capabilities (v2.0)

1. **Quantitative Engine v2 (`tr.query(minute)` + Empirical-Bayes Live Stats)**
   - **Time-Inhomogeneous Bivariate Poisson + Dixon-Coles ($\tau_\rho$) + Red-Card Markov ($\gamma^{\text{red}}$) + Dixon-Robinson Game-State ($\psi^{\text{score}}$)**.
   - **Empirical-Bayes Gamma-Poisson Live Updater**: Tự động cập nhật cường độ ghi bàn hậu nghiệm $(\lambda_H^{\text{post}}, \lambda_A^{\text{post}})$ dựa trên xG trực tiếp, cú sút trúng đích, cơ hội rõ rệt, kiểm soát bóng và tấn công nguy hiểm.
   - **Knockout & 2-Leg Aggregate Engine**: Mô phỏng trực tiếp thể thức loại trực tiếp 1 lượt / 2 lượt, tính xác suất **Đi tiếp trong 90'**, **Hiệp phụ 30'**, và **Loạt luân lưu (Penalties)**.
   - **1X2 Bookmaker Odds $\to (\lambda_H^0, \lambda_A^0)$ Solver**: Tự động khử biên lợi nhuận nhà cái bằng `scipy.optimize.least_squares`.

2. **Live Probability Ribbon + Attack Momentum Wave + 11×11 Heatmap**
   - Biểu đồ 3 đường **Chủ (`#10B981`) – Hòa (`#94A3B8`) – Khách (`#F97316`)** đồng bộ trực tiếp với **Sóng Áp Lực Tấn Công (Attack Momentum Wave)** phía dưới và Popover bước nhảy sự kiện (`⚽` / `🟥`).
   - **Bản đồ nhiệt 11×11 ($0\text{–}10+ \times 0\text{–}10+$)**: Chế độ **Full 11×11**, **Focus 6×6**, khóa các ô bất khả thi, và chế độ **Delta ($\Delta\%$)** khi bật giả lập What-If.

3. **Derived Markets, Fair Odds, +EV Edge Scanner & Paper-Trading Portfolio (`/portfolio`)**
   - Định giá tức thì **1X2, Double Chance, Draw No Bet, Tài/Xỉu (`0.5–5.5`), BTTS, Clean Sheet, Kèo Chấp Châu Á (cả kèo phần tư `-0.25/-0.75`), Bàn Kế Tiếp và Nguy cơ có bàn trong 5'/10'/15' tới**.
   - Nhập Odds nhà cái bất kỳ để đo **+EV%**, cỡ lệnh **Fractional Kelly (`¼ / ½ / Full`)**, và bấm **1 chạm Ghi Kèo Ảo** theo dõi **Equity Curve, ROI% & Brier Score** (so sánh độ chuẩn xác của người dùng vs mô hình).

4. **Tactical Pitch xG Shot-Map, Player WPA MVP & PNG Match Card Export**
   - **Bản đồ dứt điểm sân bóng SVG (Pitch xG Shot-Map)** tương tác từng cú sút theo tỉ lệ xG, đi kèm bảng **Player Win-Probability Added (WPA)** vinh danh cầu thủ xoay chuyển thế trận nhất (**Probability MVP**).
   - **Xuất ảnh PNG Opta-style (`1200×675`)** 1 chạm sẵn sàng chia sẻ lên mạng xã hội / Discord / Zalo.

5. **Song Ngữ Việt – Anh What-If Simulator (AI Chat · Sliders · Multi-Step Event Chain)**
   - Hỗ trợ hỏi đáp tự nhiên (gỡ hòa, giữ tỉ số kèm xác suất giữ sạch lưới $\exp(-\Delta\Lambda)$, thẻ đỏ, kịch bản kép, bài toán ngược), **Thanh trượt kịch bản**, và **Ghép Chuỗi 2–4 Biến Cố (Causal Waterfall + Multi-Kink Ghost Ribbon)**.

6. **Match-Day Command Center, Smart Live Alerts & Mobile Distribution (PWA + Android `.APK` + iOS `.IPA`)**
   - **Chaos & Upset Radar**, bộ lọc 5 trận cờ đầu (bao gồm **Tứ kết C1 lượt về Man City vs Real Madrid — Tổng 4–4**), đồng bộ 5 giải VĐQG hàng đầu, **Cảnh báo ngưỡng xác suất (Smart Alerts)**, cài đặt **PWA** 1 chạm, tải trực tiếp **`football-live-prob.apk`** (Android) và native Xcode project + cloud macOS **`.IPA`** build cho **iOS (iPhone / iPad)**.

---

## 🚀 Khởi Chạy Nhanh / Quick Start

### Docker Compose (1 lệnh)
```bash
docker compose up --build -d
```
- **Web & PWA App**: `http://localhost:3000` (`/portfolio` cho Danh mục & Brier Score)
- **FastAPI Swagger Docs**: `http://localhost:8000/docs`

### Local Development & Tests
```bash
# Backend (30/30 tests + ruff)
cd backend && pip install -r requirements.txt && pytest -v && ruff check .
uvicorn app.main:app --reload --port 8000

# Frontend (TypeScript + Next.js)
cd frontend && npm install && npm run lint && npm run dev

# Build Android .APK (Capacitor + Gradle)
cd frontend && npm run cap:sync:android && cd android && ./gradlew assembleDebug

# Build Native iOS App (Capacitor + Xcode on macOS — or download .IPA from GitHub Actions `Build iOS IPA`)
cd frontend && npm run cap:sync:ios && npx cap open ios
```