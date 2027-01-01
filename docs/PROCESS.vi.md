**Tiếng Việt** · [English](PROCESS.md)

# Quy trình dữ liệu và ML

LiveProb đi từ file thô đến một mô hình đã kiểm tra như thế nào: mỗi bước làm gì, chạy ra sao, vì sao chọn như vậy, và những chỗ đã biết
là chưa đúng. Tài liệu này nói đầy đủ về phần **so sánh các mô hình tiền trận**, và về dữ liệu thô (bước 1 đến 3) của **mô hình trong trận**.
Mô hình trong trận được ước lượng bằng `backend/scripts/fit_and_backtest.py`; độ chính xác của nó ở [`LIVE_MODEL.vi.md`](LIVE_MODEL.vi.md).

Ứng dụng hiển thị dự báo của mô hình tiền trận riêng của nó ("prior ứng dụng", trong các báo cáo là "mô hình của ứng dụng": xếp hạng
Elo và Poisson). Các thuật toán khác được huấn luyện để so sánh với nó; thuật toán tốt nhất chỉ hơn một chút và không có trong ứng dụng.

Kết quả: [tóm tắt lần chạy cuối](../backend/reports/process/7_summary.vi.md). Toàn bộ quy trình
bằng tiếng Việt kèm mọi biểu đồ: [`prematch_process_vi.ipynb`](../backend/notebooks/prematch_process_vi.ipynb).

## Các bước

```bash
cd backend
pip install -r requirements.txt -r requirements-research.txt   # hoặc requirements-lock.txt để có đúng phiên bản của lần chạy cuối
python scripts/ml_process.py                    # mọi bước theo thứ tự; dừng ở lỗi đầu tiên
python scripts/ml_process.py checks eda         # chỉ các bước này
python scripts/ml_process.py sources --record   # sau khi chủ động thay file thô: ghi lại mã kiểm tra
```

| Bước | Làm gì | Dừng khi | Báo cáo |
|---|---|---|---|
| 1 sources | So từng file thô với mã kiểm tra đã ghi; liệt kê địa chỉ, điều khoản và phiên bản | một file bị thiếu, mới thêm hoặc đã thay đổi | [1_sources](../backend/reports/process/1_sources.vi.md) |
| 2 checks | Kiểm tra từng dòng thô và đếm xem mỗi dòng không dùng đã đi đâu | có lỗi chưa ghi trong `known_issues.json`, hoặc có dòng không rõ lý do bị loại | [2_checks](../backend/reports/process/2_checks.vi.md) |
| 3 eda | Mô tả các trận thô và hệ quả cho thiết kế | | [3_eda](../backend/reports/process/3_eda.vi.md) |
| 4 features | Tạo 39 đặc trưng; dựng lại tám ngày thi đấu chỉ từ quá khứ | một giá trị nằm ngoài khoảng cho phép, hoặc một dòng phụ thuộc vào kết quả xảy ra sau | [4_features](../backend/reports/process/4_features.vi.md) |
| 5 train | Chọn siêu tham số, huấn luyện lại và dự báo với mọi thuật toán; ghi lại lần chạy | cách chia, đặc trưng hoặc thiết lập khác `protocol.json`, hoặc file thô khác bản đã ghi | [5_train](../backend/reports/process/5_train.vi.md) |
| 6 evaluate | Điểm số, calibration, thử đổi từng bước tiền xử lý một, độ nhạy | các kết quả đến từ những phiên bản khác nhau, hoặc huấn luyện lại không cho ra đúng kết quả so sánh | [6_evaluate](../backend/reports/process/6_evaluate.vi.md) |
| 7 summary | Gom sáu kết quả vào một trang; viết cả bảy báo cáo bằng tiếng Việt | hai báo cáo mâu thuẫn nhau | [7_summary](../backend/reports/process/7_summary.vi.md) |

File thô không nằm trong repo (điều khoản của chúng ở bước 1). `fit_and_backtest.py` tải những gì còn thiếu vào
`backend/.statsbomb_cache/`. Đặc trưng và mô hình đã huấn luyện được giữ lại giữa các lần chạy, dưới một mã phiên bản tạo từ mọi thứ chúng
phụ thuộc vào (file thô, bảng tên đội, thiết lập, code, phiên bản thư viện), nên chúng chỉ được tạo lại khi một trong các thứ đó thay đổi:
khoảng 10 phút cho đặc trưng và 4 phút cho mô hình. Không có file thô vẫn chạy được kiểm thử: `pytest tests/test_ml_process.py tests/test_ml_features.py`.

Notebook chỉ đọc các báo cáo đã lưu. Sau một lần chạy mới, cập nhật nó bằng `PYTHONUTF8=1 jupyter execute --inplace notebooks/prematch_process_vi.ipynb`
(trong PowerShell, chạy `$env:PYTHONUTF8=1` trước rồi bỏ phần đầu đó đi; thiếu thiết lập này, Windows không đọc được chữ tiếng Việt).

## Các quyết định

"Validation" là 2014/15 và 2015/16; "kiểm tra" là 2016/17 đến 2025/26. Các quyết định ghi *về sau* được xem lại khi đã biết kết quả của các
mùa kiểm tra, nên lần xem lại đó ủng hộ lựa chọn chứ không thể là căn cứ để chọn.

| Ngày | Quyết định | Vì sao | Dựa trên |
|---|---|---|---|
| 2026-12-12 | Chia theo thời gian; huấn luyện lại trước mỗi mùa kiểm tra | Bóng đá thay đổi: tỷ lệ chủ nhà thắng giảm từ 45.6% xuống 43.7% (bước 3). Chia ngẫu nhiên sẽ cho mô hình học từ những trận đá sau trận cần kiểm tra | Thiết kế |
| 2026-12-12 | Bắt đầu từ 2005/06, với xếp hạng chạy từ 1997/98 | Elo cần vài mùa để ổn định | Thiết kế |
| 2026-12-12 | Một trận cần 5 trận giải trước đó của cả hai đội | Cửa sổ phong độ ngắn là 5 trận | Thiết kế |
| 2026-12-12 | Tỷ lệ cược không bao giờ là đặc trưng | Chúng đã chứa sẵn câu trả lời của những mô hình nhiều thông tin hơn; chúng là mốc đối chiếu | Thiết kế |
| 2026-12-12 | Đánh giá bằng log-loss; báo thêm Brier, RPS và accuracy | Ứng dụng hiển thị xác suất. Accuracy bỏ qua mức độ chắc chắn của dự báo và che mất kết quả hòa, vốn hầu như không bao giờ là kết quả khả dĩ nhất | Thiết kế |
| 2026-12-12 | Điền chỗ trống bằng trung vị của tập huấn luyện và thêm cột "bị thiếu" | Gần một nửa số trận huấn luyện không có số cú sút, nên bỏ chúng là mất chừng ấy dữ liệu. Bỏ các trận đó, hoặc bỏ cột đánh dấu, đều kém hơn (bước 6) | Thiết kế; kiểm tra, *về sau* |
| 2026-12-12 | Chuẩn hóa đặc trưng cho mô hình tuyến tính, k-NN và mạng nơ-ron | Regularization và khoảng cách cần cùng một thang đo. Với hồi quy logistic thì không đo được khác biệt (bước 6) | Thiết kế; kiểm tra, *về sau* |
| 2026-12-12 | Thiết lập của từng thuật toán | Log-loss thấp nhất (bước 5) | Validation |
| 2026-12-28 | Coi số sút trúng đích vô lý là bị thiếu (6 trận trong các mùa huấn luyện và kiểm tra) | Số sút trúng đích không thể lớn hơn số cú sút. Không điểm số nào thay đổi | Quy tắc của dữ liệu, không phải của điểm số |
| 2026-12-28 | Giữ số cú sút dù 14 mức trung bình của giải nhảy từ 20% trở lên | Chia cho trung bình của giải có vẻ tốt hơn một chút trên validation (0.0004 ± 0.0002) nhưng không tốt hơn trên tập kiểm tra (-0.00005 ± 0.00008); đã thử mười thay đổi thì mức đó nằm trong phạm vi ngẫu nhiên (bước 6) | Validation và kiểm tra, *về sau* |
| 2026-12-28 | Không thêm phép chia đó làm đặc trưng | Không cải thiện trên validation lẫn kiểm tra (bước 6) | Validation và kiểm tra, *về sau* |
| 2026-12-28 | Đọc tên đội của năm file Hy Lạp cũ (2000/01 đến 2004/05) từ cột `HT` và `AT`, và ghép bốn tên CLB mà các file này viết khác | 1,142 trận của chúng trước đó bị bỏ qua. Tất cả đều đá trước mùa huấn luyện đầu tiên, nên chỉ làm thay đổi mức xếp hạng khởi đầu của các trận sau | Quy tắc của dữ liệu, không phải của điểm số |
| 2026-12-28 | Ghép đội của StatsBomb theo mã, không theo tên (mô hình trong trận) | File sự kiện viết tên ba CLB khác với danh sách trận. Lỗi này làm 11 trận Indian Super League có tỷ số sai trong một báo cáo, và làm hai phần nhỏ của phép ước lượng thiếu cú sút, bàn thắng và thẻ đỏ của đội khách trong 20 trận huấn luyện Ligue 1 | Quy tắc của dữ liệu, không phải của điểm số |
| 2026-12-28 | Tính "Saved to Post" là một pha cản phá trong loạt luân lưu, và ước lượng lại mô hình trong trận | Code tìm một cách viết khác ("Saved To Post"), nên phần cản phá của thủ môn trong loạt luân lưu quá thấp | Quy tắc của dữ liệu, không phải của điểm số |
| 2026-12-29 | Giữ nguyên các khoảng nghỉ trên 200 ngày giữa hai trận của một đội (356 trận) | Đội đó vẫn thi đấu, nhưng ở một hạng mà dữ liệu không có. Giới hạn khoảng nghỉ ở 30 ngày chỉ làm log-loss kiểm tra của hồi quy logistic đổi 0.00002 ± 0.00002 (thử một lần, làm tay; không nằm trong các bước) | Kiểm tra, *về sau* |
| 2026-12-28 | Không thêm hiệu ứng Elo dạng cong | Có ích một chút trên validation (0.0004 ± 0.0003), nhưng được tìm ra sau khi đã xem các mùa kiểm tra. Cần xác nhận trên các trận mới trước | Còn để ngỏ |

## Các giới hạn đã biết

- **Các mùa kiểm tra đã được xem.** Thiết lập được chọn trên validation, nhưng thiết kế và các phép thử này hình thành trong lúc đã thấy kết quả
  kiểm tra. Bằng chứng sạch nhất là mục cuối của bước 6: các trận đá sau khi dữ liệu kết thúc.
- **554 trận của mùa 2019/20 được tính vào 2020/21**, vì chúng đá sau tháng 6/2020 (COVID-19).
- **Không biết số trận bị xử thua trước mùa 2016/17.** Các kết quả xử thua được nhận ra nhờ thiếu tỷ lệ cược, mà nguồn chỉ có tỷ lệ cược cho các
  mùa sau.
- **Tỷ lệ cược dùng làm mốc của mùa 2025/26 không hoàn toàn giống các mùa trước.** 3,671 trong 6,182 trận của mùa này không có tỷ lệ cược của Pinnacle ở
  nguồn, nên phải dùng trung bình thị trường. Trung bình đó kém hơn một chút (0.0007 log-loss), làm mốc của toàn bộ các mùa kiểm tra lệch khoảng
  0.00004 (bước 2). Khi so riêng tỷ lệ cược mùa 2025/26 với một mùa khác, cần nhớ điều này.
- **Số ngày nghỉ bị sai với các đội trở lại từ một hạng không có trong dữ liệu.** 356 trận có khoảng nghỉ trên 200 ngày, dài nhất 2,655 ngày
  (bước 4).
- **football-data.co.uk có thể sửa các file cũ.** Bản ghi cho biết đã dùng phiên bản nào, nhưng nguồn không giữ các phiên bản cũ.

## Quy tắc cho các thay đổi sau này

1. Viết ra câu hỏi, và kết quả thế nào thì coi là "có".
2. Chỉ xem các mùa huấn luyện (bước 3 và 4).
3. Chọn trên validation. Không xem các mùa kiểm tra để chọn.
4. Xác nhận một lần trên các trận đá sau lần chọn cuối (`scripts/predict_new_matches.py`).
5. Sửa `protocol.json` hoặc `known_issues.json` nếu liên quan, thêm một dòng vào bảng quyết định ở trên (cả hai ngôn ngữ), rồi chạy lại `scripts/ml_process.py`.
