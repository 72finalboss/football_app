**Tiếng Việt** · [English](4_features.md)

# Bước 4: đặc trưng

File này do `scripts/ml_process.py` sinh ra. 131,064 trận x 39 đặc trưng, cộng 2 giá trị từ mô hình của ứng dụng cho các mô hình xếp chồng.
Phiên bản đặc trưng `636b7a1455b6`: mã này đổi khi file thô, bảng tên CLB, thiết lập của ứng dụng hoặc code tạo đặc trưng thay đổi.

| Tập | Mùa | Số trận | Có ít nhất một giá trị thiếu |
|---|---|---|---|
| Huấn luyện | 2005/06 đến 2013/14 | 56,265 | 52% |
| Validation | 2014/15 và 2015/16 | 12,655 | 53% |
| Kiểm tra | 2016/17 đến 2025/26 | 62,144 | 20% |

## Không dòng nào thấy trước kết quả xảy ra sau

Với 8 ngày có nhiều trận, mọi thứ sau ngày đó bị xóa, tỷ số và số cú sút của chính ngày đó bị thay bằng số vô nghĩa (trận nào cũng
9-0), rồi các dòng của ngày đó được tạo lại.

| Ngày | Số trận | Thay đổi lớn nhất, 39 đặc trưng | Thay đổi lớn nhất, log số bàn kỳ vọng của ứng dụng |
|---|---|---|---|
| 2006-11-18 | 91 | 0 | 2e-05 |
| 2011-02-12 | 106 | 0 | 1e-05 |
| 2013-09-28 | 94 | 0 | 1e-05 |
| 2016-01-23 | 91 | 0 | 2e-05 |
| 2018-12-22 | 99 | 0 | 5e-05 |
| 2020-10-17 | 94 | 0 | 1e-05 |
| 2024-02-03 | 94 | 0 | 5e-06 |
| 2025-09-13 | 91 | 0 | 2e-05 |

Các đặc trưng giống hệt đến từng bit. Số bàn kỳ vọng của ứng dụng đổi nhiều nhất 0.0046%, vì thuật toán giải của nó dừng ở một điểm hơi
khác khi danh sách CLB ngắn hơn; mức cho phép là 1e-04. `tests/test_ml_features.py` làm cùng phép kiểm tra này trên các trận giả lập và cho thấy
nó thật sự tìm ra rò rỉ khi có rò rỉ.

## Các cột

Mỗi cột sau có hai bản, `home_...` (đội nhà) và `away_...` (đội khách):

| Cột | Ý nghĩa | Giá trị cho phép | Thiếu khi | Tỷ lệ thiếu ở tập huấn luyện / kiểm tra |
|---|---|---|---|---|
| `gf5` | bàn thắng mỗi trận, 5 trận giải gần nhất | 0 đến 10 | không bao giờ |  |
| `ga5` | bàn thua mỗi trận, 5 trận gần nhất | 0 đến 10 | không bao giờ |  |
| `pts5` | điểm mỗi trận, 5 trận gần nhất | 0 đến 3 | không bao giờ |  |
| `gf20` | bàn thắng mỗi trận, 20 trận gần nhất | 0 đến 8 | không bao giờ |  |
| `ga20` | bàn thua mỗi trận, 20 trận gần nhất | 0 đến 8 | không bao giờ |  |
| `pts20` | điểm mỗi trận, 20 trận gần nhất | 0 đến 3 | không bao giờ |  |
| `shots20_for` | cú sút mỗi trận, 20 trận gần nhất | 0 đến 40 | các trận đó không ghi số cú sút | 47.2% / 5.0% |
| `shots20_against` | cú sút của đối thủ mỗi trận, 20 trận gần nhất | 0 đến 40 | các trận đó không ghi số cú sút | 47.2% / 5.0% |
| `sot20_for` | sút trúng đích mỗi trận, 20 trận gần nhất | 0 đến 25 | các trận đó không ghi số cú sút | 47.8% / 5.0% |
| `sot20_against` | sút trúng đích của đối thủ mỗi trận, 20 trận gần nhất | 0 đến 25 | các trận đó không ghi số cú sút | 47.8% / 5.0% |
| `venue_gf10` | bàn thắng mỗi trận, 10 trận gần nhất trên cùng loại sân (nhà hoặc khách) | 0 đến 10 | không bao giờ |  |
| `venue_ga10` | bàn thua mỗi trận, 10 trận gần nhất trên cùng loại sân | 0 đến 10 | không bao giờ |  |
| `venue_pts10` | điểm mỗi trận, 10 trận gần nhất trên cùng loại sân | 0 đến 3 | không bao giờ |  |
| `log_matches` | log(1 + số trận giải có trong dữ liệu) | 1.79 đến 7.6 | không bao giờ |  |
| `season_matches` | số trận giải đã đá trong mùa này | 0 đến 60 | không bao giờ |  |
| `log_rest_days` | log(1 + số ngày từ trận trước, tính cả cúp) | 0.693 đến 9.11 | không bao giờ |  |
| `tier_change` | cấp hạng đấu mùa trước trừ mùa này: 1 = lên hạng, -1 = xuống hạng | -2 đến 2 | mùa trước không ở trong 18 hạng đấu | 9.2% / 8.5% |

Và các cột chỉ có một cho mỗi trận:

| Cột | Ý nghĩa | Giá trị cho phép | Thiếu khi | Tỷ lệ thiếu ở tập huấn luyện / kiểm tra |
|---|---|---|---|---|
| `elo_diff` | Elo đội nhà trừ Elo đội khách, chia 400 | -3 đến 3 | không bao giờ |  |
| `elo_level` | Elo trung bình của hai đội trừ 1500, chia 400 | -2 đến 2 | không bao giờ |  |
| `div_prev_home_goals` | số bàn mỗi trận của đội nhà ở hạng đấu, mùa trước | 0.8 đến 2.5 | hạng đấu không có mùa trước đó | 0.0% / 0.0% |
| `div_prev_away_goals` | số bàn mỗi trận của đội khách ở hạng đấu, mùa trước | 0.5 đến 2 | hạng đấu không có mùa trước đó | 0.0% / 0.0% |
| `div_prev_draw_rate` | tỷ lệ hòa của hạng đấu, mùa trước | 0.1 đến 0.45 | hạng đấu không có mùa trước đó | 0.0% / 0.0% |
| `app_log_lambda_home` | log số bàn đội nhà mà mô hình của ứng dụng kỳ vọng (chỉ cho 2 mô hình xếp chồng) | -3 đến 2.5 | không bao giờ |  |
| `app_log_lambda_away` | log số bàn đội khách mà mô hình của ứng dụng kỳ vọng (chỉ cho 2 mô hình xếp chồng) | -3 đến 2.5 | không bao giờ |  |

## Giá trị thiếu

![Giá trị thiếu](img/4_missing_vi.png)

Số cú sút bị thiếu chủ yếu ở tập huấn luyện, vì nhiều giải bắt đầu ghi muộn hơn. **Vì vậy:** mỗi chỗ trống được điền bằng trung vị của tập huấn luyện
**và** được đánh dấu bằng một cột có/không, để mô hình phân biệt giá trị điền vào với giá trị thật (thêm 10 cột). Trung vị, trung bình và độ lệch chuẩn
chỉ tính từ các dòng huấn luyện của từng lần huấn luyện (có kiểm thử trong `tests/test_ml_features.py`). Bước 6 so sánh cách này với các cách khác.

Ví dụ, trận huấn luyện đầu tiên (2005-07-29, Ligue 1):

| Cột | Giá trị thô | Điền bằng trung vị | Trừ trung bình, chia độ lệch chuẩn | Cột "bị thiếu" |
|---|---|---|---|---|
| `home_gf5` | 1.60 |  | (1.60 - 1.27) / 0.58 = 0.56 |  |
| `home_shots20_for` | thiếu | 11.50 | (11.50 - 11.60) / 1.69 = -0.06 | 1 |
| `elo_diff` | 0.24 |  | (0.24 + 0.00) / 0.35 = 0.70 |  |

## Khoảng nghỉ rất dài giữa hai trận

Trong 356 trận (166 trận ở các mùa kiểm tra), một đội đã không thi đấu hơn 200 ngày, dài nhất 2,655 ngày. Phần lớn là các CLB trở lại từ
một hạng không có trong dữ liệu: họ vẫn thi đấu, nhưng dữ liệu không thể hiện điều đó. Các trận này nằm ở 11 trong 18 hạng đấu. **Vì vậy:** các giá trị được giữ nguyên.
Cột này là logarit, nên giá trị lớn đã được kìm lại (2,655 ngày thành 7.9, một tuần bình thường thành 2.1).

## Các giá trị phân bố ra sao

![Histogram](img/4_histograms_vi.png)

Tám trong 39 cột: sáu cột của đội nhà, hai cột của trận đấu. Phong độ, điểm và chênh lệch Elo có một đỉnh và hầu như không đổi từ tập huấn luyện sang tập kiểm tra. Số sút trúng đích thì có đổi:
5.09 mỗi trận ở tập huấn luyện, 4.27 ở các mùa kiểm tra (xem "Thay đổi từ tập huấn luyện sang tập kiểm tra" bên dưới). Số ngày nghỉ có thêm một đỉnh quanh
90 ngày, là kỳ nghỉ hè. **Vì vậy:** không giá trị nào bị cắt hay biến đổi thêm, và các mô hình cần cùng một thang đo nhận các cột đã chuẩn hóa.

## Những cột nói cùng một điều

![Tương quan](img/4_correlation_vi.png)

6 cặp cột nói gần như cùng một điều (|r| > 0.8, có khung): `home_season_matches` và `away_season_matches` (1.00); `home_log_rest_days` và `away_log_rest_days` (0.90); `home_gf20` và `home_venue_gf10` (0.85); `home_pts20` và `home_venue_pts10` (0.82); `away_ga20` và `away_venue_ga10` (0.82); `away_pts20` và `away_venue_pts10` (0.81).
**Vì vậy:** các mô hình tuyến tính dùng regularization L2. Ở bước 6, bỏ một cột trong mỗi cặp không làm điểm số đổi quá mức ngẫu nhiên.

## Các cột nói gì về kết quả

![Elo và kết quả](img/4_elo_vi.png)

Chênh lệch Elo xếp thứ tự các trận rất tốt: từ 22% chủ nhà thắng ở nhóm thấp nhất (trong 10 nhóm bằng nhau) đến 74% ở nhóm cao nhất. `elo_diff` liên hệ mạnh nhất với
việc thắng (r = +0.31). Không cột nào tự nó nói được nhiều về kết quả hòa (mạnh nhất: `home_gf20`, r = -0.06), một lý do khiến không mô hình nào dự đoán hòa tốt.

## Thay đổi từ tập huấn luyện sang tập kiểm tra

| Cột | Trung bình ở tập huấn luyện | Độ dịch, tính theo độ lệch chuẩn của tập huấn luyện |
|---|---|---|
| `home_log_matches` | 5.72 | +0.75 |
| `away_log_matches` | 5.72 | +0.75 |
| `div_prev_away_goals` | 1.10 | +0.69 |
| `home_sot20_against` | 5.16 | -0.68 |
| `away_sot20_against` | 5.12 | -0.68 |
| `home_sot20_for` | 5.09 | -0.61 |
| `away_sot20_for` | 5.13 | -0.61 |

Các cột này dịch từ nửa độ lệch chuẩn trở lên. Số trận trong dữ liệu tăng theo thời gian là điều dự kiến; số sút trúng đích giảm vì cách đếm
(bước 3). **Vì vậy:** mỗi mùa kiểm tra được dự báo bởi một mô hình huấn luyện lại trên mọi mùa trước đó.

## Số bàn quanh mức kỳ vọng của từng trận

Nếu số bàn theo Poisson quanh số bàn kỳ vọng của ứng dụng, độ phân tán sẽ bằng 1. Ở tập huấn luyện, nó là 0.957 ± 0.006 với bàn đội nhà và 1.004 ± 0.007
với bàn đội khách. **Vì vậy:** giả định Poisson đủ đúng.
