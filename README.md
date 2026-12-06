# ⚽ LiveProb Tactical — Live Football Analytics for Coaches & Broadcasters

> **Nền tảng phân tích định lượng bóng đá trực tiếp dành riêng cho Huấn Luyện Viên & Bình Luận Viên (`0' → 90'+`): Phòng Quyết Định Chiến Thuật HLV (Low Block vs High Press & Thay người), Bàn Bình Luận Viên & OBS Broadcast Overlay Studio, Cập nhật xG Bayesian, Bản đồ dứt điểm theo 4 vùng sân, WPA cầu thủ, Knockout 2 lượt & Chuỗi What-If trên Web, PWA, Android `.APK` & iOS `.IPA`.**

---

## ✨ Tính Năng Nổi Bật / Coach & Broadcast Capabilities

1. **Quantitative Engine (`tr.query(minute)` + Empirical-Bayes Live Telemetry)**
   - **Time-Inhomogeneous Bivariate Poisson + Dixon-Coles ($\tau_\rho$) + Red-Card Markov ($\gamma^{\text{red}}$) + Dixon-Robinson Game-State ($\psi^{\text{score}}$)**.
   - **Empirical-Bayes Gamma-Poisson Live Updater**: Tự động cập nhật cường độ ghi bàn hậu nghiệm $(\lambda_H^{\text{post}}, \lambda_A^{\text{post}})$ dựa trên xG trực tiếp, cú sút trúng đích, cơ hội rõ rệt, kiểm soát bóng và tấn công nguy hiểm.
   - **Pure Football Team Strength Rating Model (`1–100`)**: Quy đổi chỉ số Công–Thủ thực tế sang xG kỳ vọng đầu trận $(\lambda_H^0, \lambda_A^0)$.

2. **Coach's Sideline Decision Lab (Phòng Quyết Định Chiến Thuật HLV)**
   - **Tactical Posture Optimizer**: So sánh định lượng **Khối Thấp (5-4-1)**, **Cân Bằng (4-3-3)**, **Pressing Tầm Cao (4-2-3-1)** và **Tổng Lực Tấn Công (3-2-5)** cho cả hai băng ghế chỉ đạo, tính chính xác $\Delta$ Thắng, Giữ sạch lưới, Rủi ro thủng lưới 10' tới & Đi tiếp Knockout.
   - **Bench Substitution Impact Simulator**: Mô phỏng 5 nhóm thay người chiến thuật (*Tiền đạo tốc độ #9*, *Tiền vệ đánh chặn #6*, *Cặp biên dâng cao*, *Trung vệ thứ 5*, *Nhạc trưởng #10*) và **Đường cong thời điểm khóa trận tối ưu (Optimal Pivot Timeline)**.
   - **Pitch Zone xG & Finishing Diagnostics**: Phân tích dứt điểm theo 4 vùng chiến thuật (*Trung lộ vòng cấm*, *Hành lang trái*, *Hành lang phải*, *Sút xa*) và hiệu suất dứt điểm (`Goals − xG`, `xG/Shot`).

3. **Live Broadcast & Caster Desk + OBS Overlay Studio (`/broadcast`)**
   - **Auto-Generated VI/EN On-Air Talking Points**: Tự động tạo thẻ câu dẫn lên sóng theo độ ưu tiên (`NEXT GOAL CUE`, `TURNING POINT`, `KNOCKOUT`, `xG VS GOALS`, `LIVE PRESSURE`, `COACH CALL`, `BROADCAST MVP`) kèm sao chép 1 chạm.
   - **Instant Next-Goal Leverage Cue**: Xem ngay biên độ đảo chiều nếu một trong hai đội ghi bàn ở pha bóng sắp tới (cực hữu ích trước phạt góc / đá phạt).
   - **OBS / vMix Broadcast Overlay Studio (`/broadcast`)**: Đồ họa Lower-Third trực tiếp hỗ trợ nền tối, **Chroma Key xanh lá (`#00FF00`)** hoặc **Trong suốt (`Transparent`)**, cộng thêm **Báo cáo chiến thuật H1/Live (Markdown)** và **Xuất ảnh đồ họa PNG (`1200×675`)**.

4. **Live Probability Ribbon + Attack Momentum Wave + 11×11 Heatmap + Pitch xG Shot-Map & WPA MVP**
   - Biểu đồ 3 đường **Chủ (`#10B981`) – Hòa (`#94A3B8`) – Khách (`#F97316`)** đồng bộ với **Attack Momentum Wave**, **Bản đồ nhiệt tỉ số 11×11**, **Bản đồ sút SVG**, **Bảng xếp hạng WPA (Broadcast MVP)**, và **Loại trực tiếp 2 lượt (Hiệp phụ 30' + Luân lưu)**.

5. **Song Ngữ Việt – Anh What-If Simulator (AI Chat · Sliders · Multi-Step Event Chain)**
   - Hỏi đáp tự nhiên song ngữ, thanh trượt kịch bản, bài toán ngược, và **Ghép Chuỗi 2–4 Biến Cố (Causal Waterfall + Multi-Kink Ghost Ribbon)**.

6. **Cross-Platform Mobile Distribution (Web PWA + Android `.APK` + Native iOS `.IPA`)**
   - Hỗ trợ đầy đủ **PWA**, file cài đặt Android **`football-live-prob.apk`**, và native Capacitor iOS Xcode project + cloud macOS **`.IPA`** build cho iPhone / iPad.

---

## 🚀 Khởi Chạy Nhanh / Quick Start

### Docker Compose (1 lệnh)
```bash
docker compose up --build -d
```
- **Web & PWA App**: `http://localhost:3000` (`/broadcast` cho OBS Broadcast Overlay Studio)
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