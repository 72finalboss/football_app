# ⚽ LiveProb Tactical v3.9 — StatsBomb-Calibrated Live Football & Exact Scoreline Engine

> **Nền tảng phân tích định lượng bóng đá trực tiếp hiệu chỉnh trên dữ liệu sự kiện thực tế Hudl / StatsBomb Open Data (`1,940` trận · `47,750` cú sút · `6,821,452` sự kiện) dành cho Huấn Luyện Viên & Bình Luận Viên (`0' → 90'+ / 120'`): Dự Báo Tỉ Số Chính Xác Dixon-Coles (`#1 Score`, `Top 5`, Bảng `0–5+` `6×6`), Đồng Bộ `32` Giải ESPN Trực Tiếp Mỗi `20s`, Duyệt Toàn Bộ `80` Mùa Giải StatsBomb (`3,961` Trận), Điền Nhanh CLB Top-5 Châu Âu OpenFootball (`2026-27` / `2025-26`), Thay Người Cầu Thủ Thực Tế (`Starter → Sub`), Chạm Sân Tính xG Hình Học & Luân Lưu 5 Lượt Markov trên Web, PWA, Android `.APK` & iOS `.IPA`.**

---

## ✨ Tính Năng Trọng Tâm v3.9 / Core Capabilities (Zero Heuristics · Zero Fake Data)

1. **Explicit Exact Scoreline Prediction & Multi-League StatsBomb Engine (`tr.query(minute)`)**
   - **Exact Final Scoreline Forecast**: Tích chập tỉ số hiện tại $(g_H(t), g_A(t))$ với phân phối bàn thắng còn lại Bivariate Poisson + Dixon-Coles ($\hat{\rho} = -0.0498$, $\kappa = 0.209$), hiển thị trực tiếp **Tỉ số chung cuộc khả dĩ #1 (`#1 Most Likely Final Score`)**, **Top 5 tỉ số khả dĩ nhất (%)**, **Bàn thắng & xG chung cuộc dự kiến (`Projected FT Goals & xG`)**, và **Lưới xác suất tỉ số rút gọn `0–5+` (`6×6` tổng `100%`)**.
   - **Large-Scale Empirical Calibration (`fit_and_backtest.py`)**: Huấn luyện trên **1,802 trận** (Ngoại Hạng Anh, La Liga, Serie A, Bundesliga, Ligue 1 `2015/16`, World Cup `2018 & 2022`, Euro `2020`, Bundesliga `23/24` Leverkusen & PL `03/04` Arsenal) & kiểm tra trên **138 trận holdout** (UEFA Euro `2024` + Copa América `2024` + AFCON `2023` + 3 Chung kết UCL). Bộ holdout này đã được dùng để so sánh các phiên bản từ v3 (log-loss của nó được chấm lại qua 13 commit), nên các con số dưới đây chỉ mang tính tham khảo, không phải phép thử sạch; phép thử sạch là sổ dự báo tiền trận và trong trận (`/scorecard`):
     - **Phân loại 1X2 & Hiệu chuẩn (holdout)**: `Macro ROC-AUC = 0.787` (trong trận **`0.804`**), `Macro F1 = 0.573` (trong trận **`0.600`**), `RPS = 0.1488` (trong trận `0.1408`), `1X2 Brier = 0.516`, `Log-Loss = 0.853`, sai số hiệu chuẩn **`ECE = 3.4%` (`0.034`)**. Lần fit lại mô hình trong trận (plan 07, mục 3) làm log-loss của holdout này tăng `0.848 → 0.853` nhưng cải thiện mọi phép thử lớn hơn (xem "In-play accuracy" bên dưới).
     - **Dự báo tỉ số đầu trận (`0'`)**: `1X2 Brier = 0.6155` (v3.2: `0.648`; tỉ lệ cơ sở `0.680`), `Top-1 = 19.6%`, `Top-3 = 47.8%`, `Goal MAE = 0.79`.
     - **Dự báo tỉ số trực tiếp trong trận**: `Top-1 = 32.6%`, `Top-3 = 66.5%`, `Goal MAE = 0.62` (đạt **`52.2%` Top-1** & **`91.3%` Top-3** ở phút `75'`).
   - **Leak-Free National-Team Priors (v3.3, `international_ratings.py`)**: Trận đội tuyển quốc gia (World Cup, Euro, Copa América, AFCON, Nations League, vòng loại, giao hữu) dùng λ₀ từ **Elo (chuẩn eloratings) × Poisson GLM suy giảm theo thời gian có xét sân trung lập**, chỉ dùng **50,093 trận quốc tế trước giờ bóng lăn** (`martj42/international_results`, CC0); siêu tham số chọn bằng walk-forward trên `4,147` trận `2016–2022`; từ v3.9 cả các hằng số Elo cũng được chọn (K như nhau cho mọi loại trận — tốt hơn tỉ lệ K của eloratings —, mũ cách biệt bàn thắng `1.5`, lợi thế sân nhà `40`), cùng cửa sổ GLM `25` năm và ngưỡng `12` trận trong cửa sổ (ít hơn → dùng trung bình bàn thắng). Kiểm định mới hoàn toàn chưa dùng khi tinh chỉnh (`2023-01 → 2026-11`, `3,266` trận): log-loss `0.836` (v3.9); so cặp với v3.8 trên cùng các trận và cùng ρ của ứng dụng: `0.8342 → 0.8354` (`−0.0012 ± 0.0010`, trong phạm vi nhiễu).
   - **Leak-Free Club Priors (v3.4, `club_ratings.py`)**: Trận CLB dùng λ₀ từ **Elo × Poisson GLM suy giảm theo thời gian** trên **`228,442` trận của `29` hạng đấu** (`football-data.co.uk`, 1997–2026), chỉ dùng kết quả **trước ngày bóng lăn** (mốc cắt = ngày sớm hơn giữa feed và dữ liệu, chống lệch múi giờ). Siêu tham số chọn trên `2010–2015` (`40,665` trận); kiểm định mới `2016-07 → 2026-06` (`95,469` trận, v3.9): log-loss **`1.0142`** vs tỉ lệ cơ sở hạng đấu `1.072` (Big-5: `0.978` vs `1.072`). **Phong độ dứt điểm (v3.7)**: một GLM Poisson thứ hai (cùng cửa sổ, suy giảm theo thời gian) trên **số cú sút** (`HS`/`AS` của football-data.co.uk, có cho 18 hạng đấu châu Âu) đo khả năng tạo và chặn cơ hội của mỗi đội — ít nhiễu hơn bàn thắng. Trên tập kiểm định `2010–2015` chọn: tất cả cú sút (so với sút trúng đích), chu kỳ bán rã `90` ngày, link `2.015` sang thang bàn thắng, trọng số (bàn thắng, cú sút, Elo) = (`0.1`, `0.3`, `0.6`); log-loss kiểm định `1.0176 → 1.0160` (`17,506` trận có số cú sút). Kiểm định mới: **`1.0164 → 1.0148`** (trên `59,486` trận có số cú sút: `1.0077 → 1.0052`), Big-5 `0.9810 → 0.9795`. Chỉ dùng khi hai đội cùng một hệ thống giải quốc gia (xếp hạng cú sút chỉ so một đội với giải của nó: dùng cho trận Cúp châu Âu làm log-loss cúp tệ hơn ở cả mùa kiểm định lẫn mùa thử); giải không có số cú sút (MLS, Brasil, Nhật…) giữ nguyên prior bàn thắng. **Phong độ ngắn hạn & thăng hạng (v3.8)**: với trận hai đội cùng quốc gia, prior được hiệu chỉnh thêm log λ += β·x theo (1) **phong độ `10` trận giải gần nhất** (độ dài chọn trong `3/5/8/10` trên tập kiểm định, v3.9; v3.8: `5`) (bàn thắng / bàn thua trung bình trừ mức trung bình của hạng đấu) và (2) **thăng hạng** (tỉ lệ có trọng số suy giảm các trận trong cửa sổ đá ở hạng đấu khác: ≈ `+1` với đội vừa lên hạng, giảm dần khi đội đá ở hạng mới). Hệ số ước lượng bằng hồi quy Poisson với prior làm offset trên `2010–2015`; một nhóm chỉ được giữ nếu cải thiện log-loss trên các mùa không dùng để ước lượng nó (chia đôi tại `2013-01`): `1.01997 → 1.01952`. Đội vừa lên hạng ghi ít hơn ~`2.9%` và để thủng nhiều hơn ~`4.1%` so với chỉ số của nó (chỉ số được tích lũy ở hạng dưới). **Số ngày nghỉ** đã thử và bị loại (khi thử ở v3.8 chỉ cải thiện `0.00001`). Kiểm định mới `2016–2026` (v3.9): **`1.0148 → 1.0142`** (`+0.0007 ± 0.0001`), Big-5 `0.9794 → 0.9779` (`+0.0016 ± 0.0003`); bỏ phong độ còn `1.0146`, bỏ thăng hạng còn `1.0143`; trận cúp châu Âu không đổi. Giải không có dữ liệu dùng walk-forward trong mùa (chỉ trận trước ngày thi đấu); trận đã kết thúc không bao giờ dùng bảng xếp hạng hiện tại. **Sức mạnh giải đấu (v3.5)**: `2,293` trận Cúp C1/C2/C3 (`openfootball/champions-league`, tỉ số 90') nối các giải với nhau (Elo cup K=`20`, offset quốc gia GLM τ=`8`, chọn trên UCL `2013–2016`); kiểm định mới trận cúp `2016-07 → 2026-06` (`1,880` trận): log-loss **`0.976`** vs `1.012` nếu coi các giải ngang nhau (cải thiện `0.036 ± 0.005`). Giải ngoài châu Âu (MLS, Brasil, Argentina, Mexico, Nhật) không có trận cúp nối → offset 0 (ngang một giải châu Âu trung bình). **CLB chỉ có dữ liệu cúp (v3.9)**: CLB của quốc gia không có dữ liệu giải quốc nội (`204` CLB, `37` quốc gia; Monaco, xứ Wales và Liechtenstein đi theo giải Pháp / Anh / Thụy Sĩ) được xếp hạng từ chính các trận cúp châu Âu của mình (`1,927` trận): tấn công / phòng ngự của CLB và hệ số quốc gia quanh một mức trung bình tự do, ước lượng trên các trận cúp trước ngày thi đấu với mô hình giải quốc nội giữ cố định (L2 τ=`16`, quốc gia τ=`32`, chọn trên cúp `2013–2016`), nên dự báo cho CLB của các giải có dữ liệu không đổi. Kiểm định mới `2016-07 → 2026-06` (`1,554` trận được xếp hạng): log-loss **`0.932`** vs `1.053` của số bàn trung bình (cải thiện `0.121 ± 0.012`; CLB giải có dữ liệu gặp CLB chỉ có cúp `+0.178 ± 0.017`, hai CLB chỉ có cúp `+0.012 ± 0.013`); số bàn của đội khách vẫn bị dự báo cao (`1.31` vs `1.20`). Trận cúp đầu tiên của một CLB chưa có dữ liệu không được xếp hạng (dùng số bàn trung bình).
   - **Prospective Ledger & Leakage Canaries (`prospective_ledger.py`, `tests/test_leakage_canaries.py`)**: Mỗi 30 phút, máy chủ đọc lịch ESPN (hôm qua / hôm nay / ngày mai) và **ghi dự báo `0'` vào cơ sở dữ liệu chỉ khi trận CHƯA bắt đầu** (SQLite trên máy; trên máy chủ Render là Postgres ngoài qua `DATABASE_URL`, ví dụ Supabase, vì ổ đĩa bị xoá mỗi lần khởi động lại; `KEEP_AWAKE=true` để máy chủ tự gọi `/api/v1/health` mỗi 5 phút, không bị dừng sau 15 phút không có truy cập — xem `backend/.env.example`) (kiểm tra lại ở tầng DB và khi chấm điểm; bảng chỉ thêm, không sửa), rồi ghi kết quả `90'` khi trận kết thúc. **Dự báo 1X2 trong trận** (trong 90 phút chính thức và phần bù giờ hiệp hai, tối đa một dòng mỗi mốc 5 phút, cả phần bù giờ là một mốc "90+", bị từ chối khi trận đã có kết quả) được ghi cùng mức cơ sở: cùng tỉ số, thẻ đỏ, đồng hồ với tỉ lệ bàn thắng trung bình giải. Trận ESPN mà sảnh đang theo dõi được ghi ngay sau mỗi lần cập nhật 20 giây (đúng con số ứng dụng hiển thị, nên mỗi trận có đủ mọi mốc); trận đang đá khác mà lần quét 30 phút thấy được ghi qua đúng đường nhập và snapshot của sảnh (`managed_from_external`, không đăng ký trận). `GET /api/v1/model/prospective-scorecard` trả về Brier / log-loss / RPS thật theo thời gian thực so với mức cơ sở trung bình giải, tách theo nguồn prior, Brier / log-loss trong trận theo từng khoảng 15 phút và "90+" (sai số chuẩn gộp theo trận), và độ phủ của sổ (số dòng trong trận mỗi mốc 5 phút); trang `/scorecard` hiển thị bảng điểm này. Đầu trang mỗi trận có nhãn nguồn prior (Elo×GLM CLB / ĐTQG, chỉ có cúp, bảng xếp hạng, kết quả trong mùa, trung bình) kèm ngày của kết quả mới nhất được dùng (`MatchSummary.prior`; trận cúp châu Âu có thêm ngày của kết quả cúp mới nhất). Các bài test canary chứng minh mọi prior (chỉ số CLB, đội tuyển, ESPN, StatsBomb, fallback trong mùa) không đổi khi thêm kết quả "đầu độc" sau giờ bóng lăn hoặc khi truy vấn theo thứ tự ngược thời gian; chạy tự động trên GitHub Actions (`backend-tests.yml`). Sau khi huấn luyện lại, chạy `python scripts/sync_offline_engine.py` để đồng bộ tham số sang `frontend/src/lib/offline/calibrated_params.json`, đồng thời ghi lại bộ fixture vàng (`frontend/src/lib/offline/__fixtures__/engine.json`, cùng `replay.json`: cả trận như backend giữ — 5 trận StatsBomb có sẵn, trận tự tạo có đội hình, trận từ nguồn dữ liệu có lịch sử thống kê — ở nhiều phút) mà bài test parity của engine offline (`npm test`) phát lại; `tests/test_offline_fixtures.py` báo lỗi nếu fixture đã cũ. Backend đọc thẳng `calibrated_params.json` (kiểm tra kiểu một lần khi khởi động, `app/engine/fitted_params.py`).
   - **Không có số tự đặt / No invented numbers (v3.6)**: Mọi hằng số mô hình đều được ước lượng từ dữ liệu (`calibrated_params.json`) hoặc là quy ước cấu trúc có nêu lý do (cửa sổ `10/5/15` phút của đặc trưng, mốc `65'` của hiệu ứng tỉ số, kích thước sân theo Luật 1). Đã bỏ: đội hình giả theo vị trí, xG ước lượng từ số cú sút tự đặt, cú sút giả khi ghi bàn thủ công, chế độ nhập Công/Thủ `1–100`, ngưỡng cắt (clamp) xác suất / λ / hệ số nhân, trận demo nhập tay và bảng CLB dự phòng. Khi thiếu dữ liệu, ứng dụng dùng trung bình đã hiệu chỉnh (λ₀ trung bình, bù giờ trung bình `6'` (trận ESPN 2024/25), chỉ số trung bình theo vị trí) hoặc không hiển thị tính năng (không có đội hình → không gợi ý thay người). **v3.9**: các giá trị còn đặt tay nay được chọn bằng walk-forward trên tập kiểm định: ρ Dixon-Coles dùng để chấm điểm các ứng viên (ước lượng hợp lý cực đại thay cho `−0.07`), K Elo quốc tế và lợi thế sân nhà, mũ hệ số cách biệt bàn thắng (CLB và quốc tế: `1.5`), cửa sổ nhìn lại (CLB `8` năm, quốc tế `25` năm), độ dài phong độ, số trận tối thiểu để có chỉ số (CLB `1`, quốc tế `12`); lưới tham số được mở rộng ở những chỗ giá trị chọn rơi vào biên. Đã bỏ sàn λ `0.05` (λ = 0 hợp lệ, âm / không hữu hạn bị từ chối), các số cũ hiển thị thay khi báo cáo thiếu chỉ số (nay hiển thị “—”), và quy tắc “phút > 96 = hiệp phụ” cho ESPN (nay dùng trường `period`).
   - **Pure Event-Driven Momentum Wave**: Sóng áp lực tấn công tính hoàn toàn từ chuỗi sự kiện thực tế có trọng số mũ ($\Delta t$), không dùng hàm lượng giác giả lập.

2. **Real-Time 20-Second ESPN Live Auto-Polling & Universal "Any Match" Importer**
   - **Nguồn tỉ số trực tiếp & trạng thái**: Thứ tự ưu tiên: scoreboard công khai của ESPN (đầy đủ sự kiện, thẻ đỏ, thống kê) → `football-data.org` (token miễn phí, đặt `FOOTBALL_DATA_API_TOKEN` trong `backend/.env`, xem `backend/.env.example`) cho các giải ESPN không trả lời → API-Football (`FOOTBALL_API_KEY`). Hai nguồn sau chỉ có tỉ số & thời gian; một trận đang theo dõi từ chúng tự chuyển sang ESPN (giữ nguyên `match_id`) khi ESPN hoạt động trở lại. Máy chủ tự đồng bộ lịch hôm nay mỗi `60s`; nếu không nguồn nào hoạt động (ví dụ ESPN trả về `HTTP 403` với một số mạng), trang chủ hiển thị lý do và cách khắc phục (`GET /api/v1/live-feed/status`) thay vì âm thầm hiển thị dữ liệu demo.
   - **20-Second Real-Time Live Polling**: Trận đấu đang diễn ra (`in-play`) từ ESPN tự động cập nhật tỉ số, thẻ đỏ, thay người, thống kê và tính lại dự báo tỉ số chung cuộc mỗi **20 giây** qua WebSocket (Redis cache `1h` chỉ áp dụng cho lịch thi đấu chưa đá / đã kết thúc & bảng xếp hạng). Giữa hai lần tải bản tin đầy đủ của trận (`summary`, tải lại sau mỗi 50 giây), đồng hồ và thống kê lấy từ bảng tỉ số của giải (`scoreboard`, một yêu cầu cho mọi trận của giải) khi bảng này cho cùng tỉ số và thẻ đỏ; có bàn thắng, thẻ đỏ hay hết trận thì bản tin được tải ngay. Vì vậy thay người có thể đến chậm khoảng một phút.
   - **32 Giải Đấu ESPN Toàn Cầu + Nhập ESPN ID / URL Bất Kỳ**: Đồng bộ Big-5 Châu Âu, **UEFA Champions League / Europa / Conference**, Eredivisie, Primeira Liga, Championship, Premiership, Super Lig, Copa Libertadores, AFC Champions League, MLS, Brasileirão, J1 League, Saudi Pro League, Euro, Copa América, Nations League & Vòng loại World Cup, hoặc dán trực tiếp bất kỳ **ESPN Event ID / URL** nào (`soccer/all/summary?event={id}`).
   - **Kho Hudl / StatsBomb Open Data 80 Mùa Giải (`3,961` Trận)**: Duyệt, tìm kiếm và nhập trực tiếp mọi trận đấu trong 80 mùa giải công khai kèm hệ số $(\lambda_H^0, \lambda_A^0)$ thực tế tính từ giải đấu.
   - **OpenFootball Big-5 Club Quick-Fill & Empirical Season Stats (`MP/GF/GA`)**: Điền nhanh thông số thực tế **`MP, GF, GA`** của các CLB Ngoại Hạng Anh, La Liga, Bundesliga, Serie A, Ligue 1 mùa **`2026-27` / `2025-26`** từ `openfootball/football.json` (chỉ số liệu thật; không truy cập được thì danh sách trống, không có số liệu dự phòng tự đặt), kèm đội hình CSV. λ₀ của trận tự tạo đến từ mô hình mùa giải đã hiệu chỉnh (co về trung bình `12` trận, cùng mô hình fallback walk-forward); để trống = số bàn trung bình đã hiệu chỉnh.

3. **Coach's Sideline Decision Lab — Real Player Swaps**
   - **Real Starter Out → Bench Sub In Engine**: Mô phỏng thay từng cầu thủ thực tế đang trên sân bằng cầu thủ dự bị dựa trên `xG/90`, `xA/90` (co Empirical-Bayes về trung bình vị trí, StatsBomb) và hệ số suy giảm thể lực theo số phút: hệ số tấn công = `1 + (đóng góp người vào − người ra × thể lực) / tổng đóng góp trên sân`; không có hệ số phòng ngự cấp cầu thủ (dữ liệu không xác định được). Chỉ đề xuất khi có đội hình thật (ESPN / StatsBomb / CSV).
   - **Khuyến nghị HLV (Coach Call)**: Nêu phương án thay người tốt nhất và mức thay đổi xác suất thắng (xác suất đi tiếp với trận loại trực tiếp); nếu không có thay người nào cải thiện, hoặc nguồn dữ liệu không có đội hình, khuyến nghị nói rõ điều đó. Các tư thế đội hình (Khối Thấp / Cân Bằng / Pressing Cao) đã được bỏ: hệ số ước lượng trên StatsBomb đều nằm trong sai số so với đội hình cân bằng (Khối Thấp: tấn công `0.985 ± 0.034`, phòng ngự `1.000 ± 0.033`; Pressing Cao: `1.034 ± 0.021`, `1.015 ± 0.020`). Thẻ đỏ (`β_self = 0.42`, `β_opp = 0.52`) và độ mệt (pressing giảm `12%/35'`, sàn `0.67`) đều được hồi quy từ dữ liệu.

4. **Broadcast Caster Desk, Tap-on-Pitch Geometric Shot xG, Counterfactual WPA & 5-Taker Shootout**
   - **Tap-on-Pitch Geometric Logistic Shot xG (`ROC-AUC = 0.742`, `PR-AUC = 0.231`, `F1-Max = 0.285`, `Brier = 0.0705`)**: Huấn luyện trên `44,446` cú sút StatsBomb & kiểm định trên `3,304` cú sút độc lập; chạm trực tiếp lên mặt sân SVG để tính tức thì khoảng cách (m), góc sút mở ($^\circ$) và xác suất bàn thắng hình học Logistic.
   - **Exact Counterfactual Player WPA**: Định lượng giá trị mỗi cú sút / bàn thắng bằng đối chứng xác suất trước và sau pha dứt điểm thực tế.
   - **5-Taker + GK Save% + Sudden-Death Markov Shootout**: Giải quy hoạch động Poisson-Binomial 5 người sút luân lưu cụ thể, tỉ lệ cản phá của thủ môn và chuỗi Markov luân lưu đột tử. Tỉ lệ sút thành công trong loạt luân lưu (`64.4%`) và phần thủ môn cản phá (`26.3%`) ước lượng từ `13` loạt luân lưu StatsBomb (`118` lượt sút; mẫu nhỏ, sai số lớn); kỹ năng từng cầu thủ là tỉ lệ penalty co Beta-Binomial về trung bình. Khi loạt luân lưu đã kết thúc, đội thắng có `100%` đi tiếp và phần dự báo luân lưu được ẩn.
   - **OBS / vMix Broadcast Overlay Studio (`/broadcast`)**: Đồ họa Lower-Third trực tiếp (hiển thị cả `#1 Predicted FT Score`) hỗ trợ nền tối, **Chroma Green (`#00FF00`)** và **Trong suốt (`Transparent`)**.

5. **Cross-Platform Distribution (Web PWA + Android `.APK` + Native iOS `.IPA`)**
   - Hỗ trợ đầy đủ **PWA**, bản cài đặt Android **[`football-live-prob.apk`](https://github.com/72finalboss/football_app/releases/download/android-latest/football-live-prob.apk)** (luôn là bản mới nhất của `main`; gỡ bản cũ trước khi cài), và native Capacitor iOS Xcode project + cloud macOS **`.IPA`** build cho iPhone / iPad.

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
# Backend (tests + ruff)
cd backend && pip install -r requirements.txt && pytest -v && ruff check .
python3 scripts/fit_and_backtest.py   # Re-run StatsBomb MLE calibration & holdout backtest (~35 min with the caches; downloads the 2024/25 ESPN scoreboards for the stoppage table, goal timing and club-name aliases if missing; ends with the report below)
python3 scripts/holdout_report.py --collect --write  # report-only holdouts (see "In-play accuracy by input level")
python3 scripts/eda_report.py   # data report -> backend/reports/eda.md: goals, results, stoppage and goal timing by competition and season, training vs holdout mix, missing shot counts, feed team names the ratings don't resolve
pip install -r requirements-research.txt   # optional: scikit-learn, xgboost and matplotlib for the three scripts below
python3 scripts/ml_process.py             # the data and ML process in 7 steps, from raw files to reports (see docs/PROCESS.md)
python3 scripts/compare_ml_algorithms.py  # 8 ML algorithms vs the app prior, same leak-free features & 2016-2026 test seasons
python3 scripts/predict_new_matches.py    # score matches played after the dataset cutoff (see "New matches")
uvicorn app.main:app --reload --port 8000

# Frontend (TypeScript + Next.js)
cd frontend && npm install && npm run lint && npm test && npm run dev

# Build Android .APK (Capacitor + Gradle)
cd frontend && npm run cap:sync:android && cd android && ./gradlew assembleDebug

# Build Native iOS App (Capacitor + Xcode on macOS — or download .IPA from GitHub Actions `Build iOS IPA`)
cd frontend && npm run cap:sync:ios && npx cap open ios
```

### Hosted backend (Render)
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

### What runs where (per-device sandbox)
Every viewer shares the server's matches, so the server never lets a client change one. Real ESPN matches and the
StatsBomb replays are read-only there: every change route (`control`, `events`, `var-rollback`, `shots`, `stats`,
`knockout`, `roster`, an applied `simulate-swap`) answers 403 `read_only_match`, `POST /matches/custom` answers 410,
and the WebSocket only pushes. What a viewer changes runs on their own device (`frontend/src/lib/local/`), with the
same engine the parity tests check against the backend's:
- **Replays**: `GET /matches/{id}/seed` gives the whole match once; play, pause, seek, speed and every edit then run on
  the device, for that viewer only.
- **Open in Sandbox**: on a live match, copies it to the device at the minute it is at. The copy shows exactly what
  the live match showed, then every control works on it.
- **Custom matches**: made, played and kept on the device. **What-If** also runs on the device. The server's own What-If
  route takes questions of at most 500 characters and saves none of them.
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
- **Alert rules**: kept and checked on the device; `/alerts` answers 410.

The device keeps these matches in localStorage (one entry per match, at most 30, the least recently changed dropped
first), so they survive reloads and app restarts, and nobody else sees them; its follows (at most 40, for 3 days)
and alert rules too. Supabase's `custom_matches`, `alert_rules` and `what_if_logs` tables are no longer read or
written.

### Machine-learning algorithm comparison (pre-match 1X2)
**How it was made, step by step** (sources, checks, EDA, features, training, evaluation, decisions and known limits): [`docs/PROCESS.md`](docs/PROCESS.md). Last run: [summary](backend/reports/process/7_summary.md). Walk-through in Vietnamese: [notebook](backend/notebooks/prematch_process_vi.ipynb).

`scripts/compare_ml_algorithms.py` trains every algorithm on the same leak-free features (club Elo; goals / points form over the last 5 and 20 league matches; shots and shots on target over the last 20; venue form; rest days; promotion; previous-season league averages — all from matches before kick-off) for 18 European divisions. Hyper-parameters are chosen on 2014/15–2015/16; every test season 2016/17–2025/26 (`62,144` matches) is predicted by a model refit on all earlier seasons. Bookmaker odds are never a feature. Report: `backend/reports/ml_algorithm_comparison.json`.

| Model | Log-loss | Brier | RPS | Accuracy | Gain vs app prior (± SE) |
|---|---|---|---|---|---|
| Multinomial logistic **+ app prior as features** | **1.0031** | 0.5999 | 0.2041 | 50.2% | +0.0013 ± 0.0003 |
| XGBoost + app prior | 1.0040 | 0.6005 | 0.2044 | 50.2% | +0.0004 ± 0.0003 |
| **App prior** (Elo × Poisson GLMs on goals **and shots** + form & promotion, v3.8) | **1.0044** | 0.6007 | 0.2044 | 50.2% | — |
| Poisson regression on goals → Dixon-Coles | 1.0048 | 0.6010 | 0.2046 | 50.2% | −0.0003 ± 0.0003 |
| Ordered logit (away < draw < home) | 1.0048 | 0.6010 | 0.2046 | 50.1% | −0.0004 ± 0.0004 |
| Multinomial logistic | 1.0050 | 0.6011 | 0.2046 | 50.1% | −0.0005 ± 0.0004 |
| MLP neural net (64-32, strongest L2) | 1.0054 | 0.6015 | 0.2049 | 50.0% | −0.0009 ± 0.0004 |
| XGBoost (depth 3) | 1.0059 | 0.6018 | 0.2050 | 50.0% | −0.0015 ± 0.0004 |
| Random forest | 1.0068 | 0.6024 | 0.2053 | 49.9% | −0.0024 ± 0.0004 |
| k-nearest neighbours (k=300) | 1.0140 | 0.6071 | 0.2074 | 49.4% | −0.0095 ± 0.0006 |
| Gaussian Naive Bayes | 1.9287 | 0.7802 | 0.2796 | 46.8% | −0.924 |
| League base rates | 1.0760 | 0.6510 | 0.2285 | 43.7% | — |
| *Bookmaker closing odds (reference, 62,091 matches)* | *0.9892* | *0.5905* | *0.1998* | *51.3%* | — |

**The app runs the app prior (third row), not the stacked model that ranks first.** The other models are trained only to
compare with it. The best one is `0.0013` better in log-loss, a small gain, and covers only these 18 divisions; the
app's ratings cover 29 divisions, the European cups and national teams.

Why: outcomes are noisy and mostly additive in team strength, so low-variance linear / count models win. The learners' edge over the goals-only prior (v3.6: 1.0079 in an earlier run) came from features that prior ignored. v3.7 added **shot form** (1.0055, earlier run) and v3.8 adds **recent form (last 10 league matches) and promotion**: the app's prior (`1.0044`) now beats every standalone learner; the closest, Poisson regression, is `0.0003 ± 0.0003` behind, within noise. Stacking a multinomial logistic on top of the app's prior still helps (`+0.0013 ± 0.0003`); stacking XGBoost does not clearly (`+0.0004 ± 0.0003`). The table's 1X2 probabilities use the app's fitted Dixon-Coles ρ (`−0.0498`, plain maximum likelihood; the earlier hand-set prior on ρ gave the app prior `1.0042`). Trees find few real interactions and give coarse probabilities. The MLP only matches linear models under heavy regularization. k-NN suffers in ~40 correlated dimensions. Naive Bayes counts the same strength signal many times and becomes overconfident. Draws are almost never the single likeliest outcome, so accuracy stays near 50% for every model; log-loss, Brier and RPS are the meaningful scores.

### New matches (outside the dataset)
The calibration data stops at `2026-07-01`. To test the model on matches it has never seen, download the 2026/27 season files of football-data.co.uk (`mmz4281/2627/{E0,E1,…}.csv` and `new/{USA,BRA,…}.csv`) into `backend/.statsbomb_cache/new_matches_2026_27/` and run `scripts/predict_new_matches.py`. Each match is predicted through the app's own path (`ClubRatingsIndex.predict_ids`) from results before kick-off only. Run of 2026-12-28 with the v3.9 prior (`4,307` rateable of `4,324` matches, `2026-07-03 → 2026-12-11`, 29 leagues): log-loss **`1.0093`** (Brier `0.603`, accuracy `50.7%`; earlier runs: v3.7 `1.0107`, v3.6 `1.0119`) vs league base rates `1.074` (gain `0.064 ± 0.006`) and bookmaker closing odds `0.990` (reference only, never an input). The three best learners from the algorithm comparison, trained only on matches before the cutoff, were scored on the `2,424` new matches from the 18 European divisions that have shot data. There the app prior scores `0.9981` (earlier runs: v3.8 `0.9980`, v3.7 `0.9993`, v3.6 `1.0017`). The stacked logistic scores `0.9964` (`+0.0017 ± 0.0013`), the stacked XGBoost `0.9964` (`+0.0017 ± 0.0010`) and the Poisson regression `0.9982` (`−0.0001 ± 0.0013`). Closing odds score `0.9820`. As in the 2016–2026 test, the app matches the best standalone learner; on this smaller sample the stacking gains are within about 2 standard errors. Report: `backend/reports/new_matches_2026_27.json`.

### In-play accuracy by input level, late minutes and report-only holdouts
`scripts/holdout_report.py` scores the shipped in-play model on the 1X2 at 90' (stoppage included). Every figure is a log-loss with a standard error clustered by match. Nothing here chose a setting. The fit runs the report at its end; the results are stored under `backtest_metrics` in `calibrated_params.json` (`by_input_profile`, `late_checkpoints`, `report_holdouts`).

**How the in-play settings are fitted** (plan 07, item 3). The game-state effects, κ, the momentum weights, the possession coefficient and the three temperatures maximise the likelihood of the actual final score, from the same score grid the app serves. The fit uses 1,730 training matches at 0'–75' every 15', 80', 85', 88' and 90'+1 to 90'+5, with 5-fold cross-validation grouped by match. The old fit scored only win/draw/loss, so it could not see how many goals a leader still scores: it cut a one-goal leader's late scoring rate to 40%, while leaders score at about their normal rate. Out of fold, against the old objective on the same folds: win/draw/loss `−0.0005 ± 0.0004`, exact score `−0.029 ± 0.004`, over/under 2.5 `−0.008 ± 0.002`. Late goals per game state are within 1.5 standard errors (the old fit under-predicted leaders by `0.12 ± 0.02` from 60'). Every test is in `docs/plan/07_LIVE_PREDICTION_FIX_PLAN.md` (item 3) and under `inplay_fit` in `calibrated_params.json`.

**Stoppage time** comes from the final clocks of `7,786` ESPN matches of 2024/25: a final clock of "90'+k'" means more than k − 1 and at most k minutes were played. The mean is `6.1'` of second-half stoppage, against `4.0'` in the 2015/16–2022 StatsBomb matches (the training uses its own era's figures). Goals per stoppage minute did not change beyond noise (`0.0131 ± 0.0003` against `0.0137 ± 0.0009`), so the training value is kept.

**Goal timing** (when in a match the goals come) also comes from the 2024/25 ESPN matches: `21,168` goals in `7,776` matches. 40'–45' (first-half stoppage included) holds `9.0%` of the goals, against `7.6%` in the training matches, and 75'–90' holds `16.9%`, against `18.5%`. On 2025/26 matches, which set nothing, the share of goals still to come at 60' is `0.388 ± 0.003`; the training shares said `0.410`, the 2024/25 ones say `0.390`.

**What each feed gives the model** (the 138-match holdout, checkpoints 0'–75', the headline's). Since the refit, ESPN's inputs score as well as full data. The refit made this reused holdout's headline worse (`0.8479 → 0.8534`, `+0.0055 ± 0.0029`) and every larger test better (below); the 2024/25 goal timing then brought it to `0.8527`:

| Inputs | Used for | Log-loss | vs full data |
|---|---|---|---|
| Full StatsBomb data | StatsBomb replays | 0.8527 | — |
| Full data without the five momentum inputs | — | 0.8525 | −0.0002 ± 0.0006 |
| Shots, shots on target, corners, possession | ESPN | 0.8522 | −0.0006 ± 0.0017 |
| Score, clock and red cards only | football-data.org, API-Football | 0.8567 | +0.0040 ± 0.0022 |

**Late minutes** (same holdout). A 90'+k checkpoint exists only for matches still being played then. It uses the stoppage known at that moment, never the stoppage played; extra-time matches are read on the 90-minute clock. The last column counts predictions of at least 99% for one outcome, and how many of them were wrong:

| Minute | Matches | Log-loss | ≥ 99% (wrong) |
|---|---|---|---|
| 80' | 138 | 0.568 ± 0.066 | 24 (1) |
| 85' | 138 | 0.548 ± 0.078 | 28 (1) |
| 88' | 138 | 0.455 ± 0.077 | 34 (1) |
| 90'+1 | 138 | 0.334 ± 0.065 | 37 (0) |
| 90'+2 | 136 | 0.273 ± 0.063 | 38 (0) |
| 90'+3 | 132 | 0.316 ± 0.076 | 36 (0) |
| 90'+4 | 119 | 0.299 ± 0.078 | 28 (0) |
| 90'+5 | 90 | 0.263 ± 0.092 | 18 (0) |

Before the refit, 6 of these stoppage predictions were wrong. They came from three matches with long stoppage, each equalised after 90'+3: Croatia–Albania (8 minutes), Mozambique–Ghana (6) and Cape Verde–Egypt (13). With the old stoppage table the app expected about one more minute at 90'+3; with the 2024/25 table it expects about 3.3. Against the shipped model on the same checkpoints: 80'–90' `−0.026 ± 0.011`, stoppage `−0.058 ± 0.023`.

**Club holdout** (StatsBomb club matches no setting was fitted or tuned on; not a representative sample, checkpoints 0'–75'): Indian Super League 2021/22 (`115` matches) `0.816 ± 0.038`; Barcelona's La Liga matches 2016/17–2020/21 (`172`) `0.57`–`0.77` per season; PSG's Ligue 1 matches 2021/22–2022/23 (`58`) `0.72` and `0.54`; MLS 2023 (`6`) `0.82`. All `351` matches: `0.6975 ± 0.0307`; ESPN-like inputs `+0.0004 ± 0.0008`, score only `+0.0007 ± 0.0012`. Until 2026-12-28, `11` of the Indian matches were scored against a wrong result (one club is spelled two ways in the source); the refit of plan 07, item 3 was compared before that was repaired: `−0.0010 ± 0.0020` against the model it replaced (exact score `−0.044 ± 0.012`).

**ESPN feed replay** (`15,256` finished matches, August 2024 – June 2026, of the 32 competitions the app follows; `python scripts/holdout_report.py --collect` downloads ESPN's monthly scoreboards into `backend/.espn_replay_cache/`). Each match is replayed with score, clock and red cards only, from the goal and red-card minutes in the scoreboard. The prior is the one the app serves, using results before kick-off only. `237` matches whose listed goals did not give their score were left out (`backend/reports/eda.md` has every competition's figures). The baseline is the same model with league-average rates, as in the prospective ledger. Stoppage checkpoints exist only for matches from August 2025 on (after the 2024/25 matches that set the stoppage table), still being played then.

| Minute | Log-loss | vs league-average prior |
|---|---|---|
| 0' | 0.9996 ± 0.0034 | −0.0692 ± 0.0029 |
| 30' | 0.9020 ± 0.0047 | −0.0449 ± 0.0024 |
| 60' | 0.7029 ± 0.0058 | −0.0197 ± 0.0017 |
| 75' | 0.5470 ± 0.0059 | −0.0102 ± 0.0012 |
| 85' | 0.4066 ± 0.0060 | −0.0052 ± 0.0009 |
| 90' | 0.2990 ± 0.0058 | −0.0029 ± 0.0007 |
| 90'+1 to 90'+5 (`7,343` matches) | 0.2385 ± 0.0081 | −0.0023 ± 0.0008 |
| 0'–75' | 0.8197 ± 0.0040 | −0.0389 ± 0.0020 |

Against the shipped model on the same matches: 0'–75' `−0.0008 ± 0.0003` (exact score `−0.028 ± 0.002`, over/under 2.5 `−0.011 ± 0.001`), 80'–90' `−0.0096 ± 0.0009`, stoppage `−0.033 ± 0.003`.

Late goals per team from 60', 75' and 85' are within `0.045` of the actual for every game state; the model before the in-play refit under-predicted leaders by `0.15` at 60'. With the 2024/25 goal timing, on the 2025/26 matches (the 2024/25 ones set it), the mean error of the nine cells drops from `0.023` to `0.015` goals, and level and trailing teams are within 2 standard errors. Leaders from 75' still score less than predicted (`−0.029 ± 0.008`, `−0.038 ± 0.006`), a game-state effect the 2015/16–2022 training matches don't show. Against the model before the new timing, on the same matches: win/draw/loss `+0.0001 ± 0.0001`, exact score `−0.0006 ± 0.0002`, over/under 2.5 `−0.0002 ± 0.0001` (plan 07, item 12).

By prior source, 0'–75':
- club ratings (`12,053` matches): `0.824`;
- national-team ratings (`797`): `0.677`;
- cup-only club ratings (`361`): `0.738`;
- league average, used when a club is not in the ratings data (`2,045` matches, mostly the Saudi and Australian leagues and the Libertadores, Sudamericana, AFC and CONCACAF cups): `0.863`.

The club ratings learn each feed's team names by matching fixtures (date, score, division). Until plan 07, item 12, ESPN's names were not learned and the matching dropped clubs with a full season of fixtures on busy matchdays, so `2,045` of these matches (Flamengo, Braga, Sheffield Wednesday, LAFC, Estudiantes ...) got the league average. On those matches, with the same in-play model: `0.879 → 0.852` (`−0.027 ± 0.005`; on the 2025/26 ones, whose names were not used to learn them, `−0.029 ± 0.007`).

A live match in that last group can use the feed's current standings instead; a finished one never does. On the replay, predictions of at least 99% were wrong `0.26`–`0.36%` of the time at 85', 88' and 90', and `0.25%` in stoppage (`25` of `10,199`; before the in-play refit: `139` of `12,849`).

