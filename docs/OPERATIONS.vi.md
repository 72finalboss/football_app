**Tiếng Việt** · [English](OPERATIONS.md)

# Chạy và triển khai LiveProb

Cách chạy, kiểm thử, build và triển khai ứng dụng, và phần nào chạy trên máy chủ, phần nào chạy trên thiết bị của người xem. Bản ngắn gọn ở
[README](../README.md); các mô hình ở [`PROCESS.vi.md`](PROCESS.vi.md) (tiền trận) và [`LIVE_MODEL.vi.md`](LIVE_MODEL.vi.md) (trong trận).

## Chạy, kiểm thử và build

### Docker Compose (một lệnh)
```bash
docker compose up --build -d
```
- **Ứng dụng web & PWA**: `http://localhost:3000` (`/broadcast` cho màn hình đồ họa phát sóng OBS)
- **Tài liệu API (FastAPI Swagger)**: `http://localhost:8000/docs`

### Phát triển trên máy, hiệu chỉnh và kiểm thử
```bash
# Backend (kiểm thử + ruff). requirements-research.txt: scikit-learn, xgboost và matplotlib, cho các bài kiểm thử và ba script cuối bên dưới; ứng dụng không cần chúng
cd backend && pip install -r requirements.txt -r requirements-research.txt && pytest -v && ruff check .
python3 scripts/fit_and_backtest.py   # Ước lượng lại bằng hợp lý cực đại trên StatsBomb & kiểm định holdout (~35 phút khi đã có cache; tải bảng tỷ số ESPN 2024/25 cho bảng bù giờ, nhịp ghi bàn và tên CLB nếu còn thiếu; kết thúc bằng báo cáo ở dòng dưới)
python3 scripts/holdout_report.py --collect --write  # các holdout chỉ để báo cáo (xem "Độ chính xác trong trận theo mức dữ liệu đầu vào" trong docs/LIVE_MODEL.vi.md)
python3 scripts/eda_report.py   # báo cáo dữ liệu -> backend/reports/eda.md: bàn thắng, kết quả, bù giờ và nhịp ghi bàn theo giải và mùa, thành phần tập huấn luyện so với holdout, số cú sút bị thiếu, tên đội của nguồn mà xếp hạng không nhận ra
python3 scripts/ml_process.py             # quy trình dữ liệu và ML 7 bước, từ file thô đến báo cáo (xem docs/PROCESS.vi.md)
python3 scripts/compare_ml_algorithms.py  # 8 thuật toán ML so với prior ứng dụng, cùng đặc trưng không rò rỉ & các mùa kiểm tra 2016-2026
python3 scripts/predict_new_matches.py    # chấm các trận đá sau mốc cắt của bộ dữ liệu (xem "Các trận mới" trong docs/LIVE_MODEL.vi.md)
uvicorn app.main:app --reload --port 8000

# Giao diện (TypeScript + Next.js)
cd frontend && npm install && npm run lint && npm test && npm run dev

# Build file .APK cho Android (Capacitor + Gradle)
cd frontend && npm run cap:sync:android && cd android && ./gradlew assembleDebug

# Build ứng dụng iOS (Capacitor + Xcode trên macOS — hoặc tải .IPA từ GitHub Actions `Build iOS IPA`)
cd frontend && npm run cap:sync:ios && npx cap open ios
```

## Backend trên máy chủ (Render)
Các bản build cho điện thoại không có backend riêng: chúng gọi tới địa chỉ được ghi sẵn lúc build. Backend chạy như một
web service miễn phí của Render theo `render.yaml` (Docker, vùng Singapore, HTTPS + WebSocket). Nó cần ~260 MB trong 512 MB.
Gói miễn phí có 0.1 CPU và bị tắt sau 15 phút không có truy cập: khởi động lại mất ~1 phút, và lần đồng bộ ESPN đầu tiên
sau khi khởi động mất thêm vài phút nữa (sảnh có báo điều này). `KEEP_AWAKE=true` (đặt trong `render.yaml`) làm ứng dụng
tự gọi `/api/v1/health` của chính nó mỗi 5 phút để không bị tắt (~744 trong 750 giờ miễn phí mỗi tháng).
Ổ đĩa bị xóa mỗi lần khởi động lại, nên sổ dự báo và các trận đã kết thúc được lưu ở một Postgres bên ngoài
(`DATABASE_URL`).
Image chạy numpy với một luồng BLAS (`OPENBLAS_NUM_THREADS=1` trong `backend/Dockerfile`): máy chủ có thể báo 24
CPU cho một container chỉ được dùng 0.1, và mỗi CPU một luồng làm phần tính xếp hạng ở đó chậm đi 20-30 lần (trong một container
`--cpus 0.1`, lần đồng bộ đầu tiên sau khi khởi động mất 394 giây với 24 luồng, 86 giây với một luồng).
Các kết quả dùng để tính xếp hạng được tải ở lần dùng đầu tiên và tải lại sau 12 giờ. Xếp hạng cũ vẫn được dùng cho đến khi
xếp hạng mới sẵn sàng, và một lần tải lỗi được thử lại sau 10 phút.

1. Triển khai: Render Dashboard > New > Blueprint > kết nối repo này > chọn nhánh > Deploy Blueprint. Mỗi lần push có
   thay đổi trong `backend/` sẽ triển khai lại. Khóa của các nguồn dữ liệu (`FOOTBALL_DATA_API_TOKEN`) và `DATABASE_URL` đặt ở tab
   Environment của service, không bao giờ đặt trong `render.yaml`. Supabase (miễn phí): Connect > địa chỉ "Session pooler" (cổng 5432, IPv4) kèm
   `?sslmode=require` (`backend/.env.example`). `GET /api/v1/health` cho biết `database.connected` và `keep_awake`; log
   của service nói vì sao không kết nối được cơ sở dữ liệu, và ứng dụng thử lại mỗi phút.
2. Bản cho điện thoại: đặt biến của repo `BACKEND_URL=https://<service>.onrender.com`. Các workflow APK / IPA khi đó build
   với `NEXT_PUBLIC_API_URL` và `NEXT_PUBLIC_WS_URL` (wss://) đã đặt sẵn. Mỗi lần push lên `main`, file APK được đưa vào
   bản phát hành `android-latest`, là file mà link Android trên trang web tải về. Mỗi bản build được ký bằng một khóa riêng, nên
   cần gỡ ứng dụng cũ trước khi cài bản mới.
3. Chạy web trên máy với backend trên máy chủ:
   `BACKEND_INTERNAL_URL=https://<service>.onrender.com NEXT_PUBLIC_WS_URL=wss://<service>.onrender.com npm run dev`.

## Phần nào chạy ở đâu (sandbox trên từng thiết bị)
Mọi người xem dùng chung các trận của máy chủ, nên máy chủ không bao giờ cho một client thay đổi trận nào. Các trận ESPN thật và các
trận phát lại StatsBomb ở đó chỉ để đọc: không route nào thay đổi một trận (yêu cầu áp dụng `simulate-swap` bị từ chối với 403), và
WebSocket chỉ gửi đi. Những gì người xem thay đổi chạy trên chính thiết bị của họ (`frontend/src/lib/local/`), bằng đúng
engine mà các kiểm thử parity đối chiếu với engine của backend:
- **Phát lại**: `GET /matches/{id}/seed` trả về cả trận một lần; chạy, tạm dừng, tua, tốc độ và mọi chỉnh sửa sau đó chạy trên
  thiết bị, chỉ cho người xem đó.
- **Mở trong Sandbox (Open in Sandbox)**: với một trận đang đá, sao chép trận đó về thiết bị tại đúng phút hiện tại. Bản sao hiển thị đúng những gì
  trận trực tiếp đã hiển thị, sau đó mọi nút điều khiển đều dùng được trên nó.
- **Trận tự tạo**: được tạo, chạy và lưu trên thiết bị. **What-If** cũng chạy trên thiết bị.
- **Nhập từ StatsBomb**: `GET /statsbomb/seed` chuẩn bị một trận Open Data bất kỳ cho thiết bị đã yêu cầu, rồi thiết bị đó giữ
  và chạy trận; máy chủ không bao giờ đưa nó vào danh sách. Mỗi lúc chỉ chuẩn bị một trận (yêu cầu chờ quá 30 giây
  nhận 503 kèm `Retry-After`), các file của trận tối đa 15 MB và được đọc trong một luồng riêng, và 16 trận gần nhất được giữ lại.
- **Nhập và đồng bộ ESPN có lọc theo giải hoặc ngày**: máy chủ cập nhật các trận đó cho những thiết bị
  theo dõi chúng, nhưng không đưa vào danh sách chung (`GET /matches?follow=<ids>` thêm chúng cho một thiết bị). Máy chủ giữ
  tổng cộng tối đa 40 trận (quá số đó, trận được hỏi tới lâu nhất bị bỏ trước: một sảnh liệt kê nó hoặc một trang đang hiển thị nó
  được tính là có hỏi tới, và trận đang có người xem không bao giờ bị bỏ), và không bao giờ ghi chúng vào sổ dự báo. Chỉ
  lần đồng bộ chung (không lọc, như tự động đồng bộ vẫn chạy) mới thêm vào danh sách của mọi người, và không trận nào rời danh sách đó chỉ vì
  đã cũ. Nút chọn ngày ở sảnh quyết định hiển thị lùi về bao xa (7 ngày nếu người xem không chọn khác):
  `GET /matches?since=<time>`.
- **Các trận cũ sau khi khởi động lại**: khi một trận trong danh sách chung kết thúc, nó được ghi vào cơ sở dữ liệu
  (`saved_matches`, kiểm tra mỗi phút) và được đưa trở lại khi máy chủ khởi động. Các trận đang đá hoặc chưa đá
  không được ghi: ESPN sẽ liệt kê lại chúng. Không có gì xóa một trận đã lưu (khoảng 30 KB mỗi trận trước khi Postgres nén).
  Khi hai máy chủ chạy cùng lúc (lúc triển khai), phiên bản theo dõi trận lâu hơn là bản được giữ.
- **Cặp đấu hai lượt**: xác suất đi tiếp ở lượt về có tính lượt đi, đọc từ tổng tỷ số và danh sách đối đầu của
  ESPN. Xác suất này không hiển thị ở lượt đi, khi không biết tỷ số lượt đi (football-data.org không gửi
  tỷ số đó), hoặc ở các cúp CLB Concacaf và châu Phi (ở đó bàn thắng sân khách quyết định cặp đấu hòa, điều mà engine không mô hình hóa).
- **Loại trực tiếp một trận**: World Cup, Club World Cup, Euro, Cúp bóng đá châu Phi (AFCON), Asian Cup và AFC Champions
  League hiển thị xác suất đi tiếp từ vòng loại trực tiếp đầu tiên trở đi. Một cúp đá thẳng luân lưu ở các vòng
  đầu thì không hiển thị ở các vòng đó, vì engine luôn cho đá hiệp phụ trước.
- **Các trận bị dừng**: một trận bị hủy giữa chừng sẽ không còn là trận đang đá và giữ phút và tỷ số cuối cùng; nó tiếp
  tục, hoặc bắt đầu lại, khi ESPN báo như vậy. Một trận bị hoãn hoặc hủy trước giờ bóng lăn vẫn nằm trong danh sách là chưa đá.
- **Phút ghi bàn của các trận đã kết thúc**: một trận chỉ được thấy lần đầu sau khi hết giờ vẫn có bàn thắng và thẻ đỏ ở đúng
  phút thật, lấy từ danh sách trong bảng tỷ số của ESPN. Danh sách chỉ được dùng khi khớp với tỷ số (`14,391` trong `14,629`
  trận có bàn thắng trong cache); nếu không, các bàn thắng hiển thị ở phút cuối cùng. Tự động đồng bộ chỉ đọc danh sách hiện tại
  của ESPN, nên một trận đã rời danh sách đó được sửa bằng cách đồng bộ giải của nó cho ngày đó, trong cửa sổ nhập trận hoặc
  bằng `POST /matches/sync-external` với `{"leagues": ["ita.1"], "date": "20261220"}`.
- **Loạt luân lưu**: khi đã kết thúc, đội thắng được đi tiếp (100%), đọc từ tỷ số luân lưu của ESPN hoặc từ các
  lượt sút của trận phát lại StatsBomb. Trận phát lại chỉ hiển thị điều này từ tiếng còi mãn cuộc trở đi: các phút trước đó giữ dự báo của mình.
- **Quy tắc cảnh báo**: lưu và kiểm tra trên thiết bị.

Thiết bị giữ các trận này trong localStorage (mỗi trận một mục, tối đa 30, trận lâu không thay đổi nhất bị bỏ
trước), nên chúng còn nguyên sau khi tải lại trang và khởi động lại ứng dụng, và không ai khác thấy chúng; các trận đang theo dõi (tối đa 40, trong 3 ngày)
và quy tắc cảnh báo cũng vậy. Các bảng `custom_matches`, `alert_rules` và `what_if_logs` của Supabase không còn được đọc hay
ghi nữa.

## Nguồn dữ liệu trực tiếp và nhập trận

- **Nguồn tỷ số trực tiếp & trạng thái**: Thứ tự ưu tiên: bảng tỷ số công khai của ESPN (đầy đủ sự kiện, thẻ đỏ, thống kê) → `football-data.org` (token miễn phí, đặt `FOOTBALL_DATA_API_TOKEN` trong `backend/.env`, xem `backend/.env.example`) cho các giải ESPN không trả lời → API-Football (`FOOTBALL_API_KEY`). Hai nguồn sau chỉ có tỷ số & thời gian; một trận đang theo dõi từ chúng tự chuyển sang ESPN (giữ nguyên `match_id`) khi ESPN hoạt động trở lại. Máy chủ tự đồng bộ lịch hôm nay mỗi `60s`; nếu không nguồn nào hoạt động (ví dụ ESPN trả về `HTTP 403` với một số mạng), trang chủ hiển thị lý do và cách khắc phục (`GET /api/v1/live-feed/status`) thay vì âm thầm hiển thị dữ liệu demo.
- **Cập nhật trực tiếp mỗi 20 giây**: Trận đấu đang diễn ra (`in-play`) từ ESPN tự động cập nhật tỷ số, thẻ đỏ, thay người, thống kê và tính lại dự báo tỷ số chung cuộc mỗi **20 giây** qua WebSocket (Redis cache `1h` chỉ áp dụng cho lịch thi đấu chưa đá / đã kết thúc & bảng xếp hạng). Giữa hai lần tải bản tin đầy đủ của trận (`summary`, tải lại sau mỗi 50 giây), đồng hồ và thống kê lấy từ bảng tỷ số của giải (`scoreboard`, một yêu cầu cho mọi trận của giải) khi bảng này cho cùng tỷ số và thẻ đỏ; có bàn thắng, thẻ đỏ hay hết trận thì bản tin được tải ngay. Vì vậy thay người có thể đến chậm khoảng một phút.
- **32 giải đấu ESPN toàn cầu + nhập ESPN ID / URL bất kỳ**: Đồng bộ Big-5 châu Âu, **UEFA Champions League / Europa / Conference**, Eredivisie, Primeira Liga, Championship, Premiership, Super Lig, Copa Libertadores, AFC Champions League, MLS, Brasileirão, J1 League, Saudi Pro League, Euro, Copa América, Nations League & vòng loại World Cup, hoặc dán trực tiếp bất kỳ **ESPN Event ID / URL** nào (`soccer/all/summary?event={id}`).
- **Kho Hudl / StatsBomb Open Data 80 mùa giải (`3,961` trận)**: Duyệt, tìm kiếm và nhập trực tiếp mọi trận đấu trong 80 mùa giải công khai kèm hệ số $(\lambda_H^0, \lambda_A^0)$ thực tế tính từ giải đấu.
- **Điền nhanh CLB Big-5 từ OpenFootball & số liệu mùa giải thật (`MP/GF/GA`)**: Điền nhanh thông số thực tế **`MP, GF, GA`** của các CLB Ngoại Hạng Anh, La Liga, Bundesliga, Serie A, Ligue 1 mùa **`2026-27` / `2025-26`** từ `openfootball/football.json` (chỉ số liệu thật; không truy cập được thì danh sách trống, không có số liệu dự phòng tự đặt), kèm đội hình CSV. λ₀ của trận tự tạo đến từ mô hình mùa giải đã hiệu chỉnh (co về trung bình `12` trận, cùng mô hình fallback walk-forward); để trống = số bàn trung bình đã hiệu chỉnh.
