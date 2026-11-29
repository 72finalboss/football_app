# ⚽ LiveProb Football — Live Match Win-Probability & "What-If" Simulator

> **Ứng dụng phân tích xác suất thắng sống từng phút (`0' → 90'+`), bản đồ nhiệt tỉ số chính xác 11×11 và Chatbot giả lập kịch bản tương lai ("What-If" Simulator) song ngữ Việt / Anh trên Web, PWA & Android APK.**

---

## ✨ Tính Năng Nổi Bật / Core Capabilities

1. **Quantitative Core Engine (`tr.query(minute)`)**
   - Mô hình **Time-Inhomogeneous Bivariate Poisson + Dixon-Coles ($\tau_\rho$) + Red-Card Markov Modulator ($\gamma^{\text{red}}$) + Dixon-Robinson Game-State ($\psi^{\text{score}}$)**.
   - Đường cong trọng số thời gian thực nghiệm 6 phân đoạn 15 phút ($\phi_{\text{time}}(0,90)=1.0$, $\phi_{\text{time}}(45,90)=0.55$, cao trào phút $75'\text{–}90'+$).
   - Bộ giải ngược **1X2 Bookmaker Odds $\to (\lambda_H^0, \lambda_A^0)$** bằng `scipy.optimize.least_squares` tự động khử biên lợi nhuận nhà cái (overround).
   - Độ trễ trung bình `< 0.5ms` cho mỗi lệnh gọi `tr.query()`.

2. **Live Probability Ribbon (`0' → 90'+`)**
   - Biểu đồ 3 đường **Chủ thắng (`#10B981`) – Hòa (`#94A3B8`) – Khách thắng (`#F97316`)** tổng luôn bằng **100%**.
   - Ghim trực tiếp các mốc `⚽` Bàn thắng & `🟥` Thẻ đỏ kèm Popover bước nhảy xác suất ($\Delta \%$).
   - Phóng chiếu **What-If Ghost Trajectory** (đường nét đứt tương lai) và thanh trượt **Historical Time Scrubber**.

3. **11×11 Exact Score Matrix Heatmap (`0–10+ × 0–10+`)**
   - Ma trận 121 ô tỉ số chính xác (gom phần đuôi $\ge 10$ vào biên `10+`), khóa các tỉ số không còn khả thi ($i < g_H$ hoặc $j < g_A$).
   - Hỗ trợ chuyển đổi **Full 11×11** / **Compact 6×6 Focus Zoom**, **Live Matrix** / **What-If Matrix** / **Delta Swing ($\Delta\%$)**.

4. **Song Ngữ Việt – Anh "What-If Simulator" (NLP + Sliders)**
   - Hiểu tức thì câu hỏi Tiếng Việt & Tiếng Anh: *gỡ hòa*, *giữ nguyên tỉ số (kèm xác suất giữ sạch lưới $\exp(-\Delta\Lambda)$)*, *thẻ đỏ*, *kịch bản kép (vừa thẻ đỏ vừa thủng lưới)*, và *bài toán ngược (cần ghi mấy bàn / giữ đến phút mấy để vượt $X\%$ thắng)*.
   - Tích hợp **Thanh Trượt Kịch Bản (Scenario Sliders)** đồng bộ trực tiếp với biểu đồ và tùy chọn LLM Fallback (`GEMINI_API_KEY` / `OPENAI_API_KEY`).

5. ** Đa Chế Độ Trận Đấu & Đóng Gói Mobile (PWA + Android `.APK`)**
   - 4 trận đấu Live & Kịch bản kinh điển có sẵn (`1x`, `5x`, `10x`, Pause, Reset), công cụ **Tạo Trận Đấu Thực Tế (Custom Match Tracker)** kèm ghi nhận bàn thắng/thẻ đỏ trực tiếp, và bộ kết nối **API-Football / Public Live Feed**.
   - Cài đặt **PWA** 1 chạm lên màn hình chính iOS/Android hoặc tải trực tiếp file **`football-live-prob.apk`**.

---

## 🚀 Khởi Chạy Nhanh / Quick Start

### Cách 1: Chạy bằng Docker Compose (1 lệnh)
```bash
docker compose up --build -d
```
- **Web & PWA App**: `http://localhost:3000`
- **FastAPI Swagger Docs**: `http://localhost:8000/docs`

### Cách 2: Chạy môi trường phát triển (Local Dev)
```bash
# 1. Backend FastAPI (Port 8000)
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# 2. Frontend Next.js (Port 3000)
cd frontend
npm install
npm run dev
```

### Kiểm thử / Run Automated Tests
```bash
cd backend && pytest -v && ruff check .
cd frontend && npm run lint && npm run build
```

### Đóng gói Android `.APK` bằng Capacitor
```bash
cd frontend
CAPACITOR_BUILD=true npm run build
npx cap sync android
cd android && ./gradlew assembleDebug
```