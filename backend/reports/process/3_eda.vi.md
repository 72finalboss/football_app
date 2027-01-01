**Tiếng Việt** · [English](3_eda.md)

# Bước 3: khám phá các trận thô

File này do `scripts/ml_process.py` sinh ra. 131,064 trận của 18 hạng đấu, 2005/06 đến 2025/26: các dòng mà bước 2 chuyển sang.
Các số liệu liên quan đến một lựa chọn thiết kế chỉ dùng 56,265 trận huấn luyện (2005/06 đến 2013/14).

> Các số liệu này được làm sau phiên bản mô hình đầu tiên. Chúng kiểm tra lại thiết kế; chúng không phải căn cứ để chọn thiết kế.

## Số bàn gần với phân phối Poisson

![Số bàn so với Poisson](img/3_goals_vi.png)

Phương sai cao hơn trung bình 4% (đội nhà) và 7% (đội khách), trong khi ở phân phối Poisson hai số này bằng nhau. Một phần
độ phân tán đó chỉ phản ánh việc các đội khác nhau; bước 4 kiểm tra lại với số bàn kỳ vọng của từng trận.
**Vì vậy:** mô hình bàn thắng với phân phối Poisson là điểm xuất phát hợp lý.

## Lợi thế sân nhà giảm dần

![Kết quả theo mùa](img/3_seasons_vi.png)

Tỷ lệ chủ nhà thắng giảm từ 45.6% ở tập huấn luyện xuống 43.7% ở các mùa kiểm tra, thấp nhất ở mùa 20/21 (41.0%), khi phần lớn
các trận không có khán giả. **Vì vậy:** phải chia dữ liệu theo thời gian, và huấn luyện lại mô hình trước mỗi mùa.

## Các hạng đấu có tỷ lệ hòa khác nhau

![Tỷ lệ hòa theo hạng đấu](img/3_divisions_vi.png)

Từ 23.0% (Eredivisie) đến 31.8% (Ligue 2). Khác biệt là thật (chi bình phương 261, 34 bậc tự do, p < 0.001) nhưng
nhỏ (Cramér's V 0.05), và thứ tự khá ổn định từ tập huấn luyện sang tập kiểm tra (tương quan hạng 0.63).
**Vì vậy:** tỷ lệ hòa mùa trước của chính hạng đấu đó là một đặc trưng.

## Cách đếm cú sút thay đổi

![Số cú sút được ghi](img/3_shots_vi.png)

Từ mùa này sang mùa sau, trung bình của một hạng đấu thường đổi 3% đến 4%. Trong 14 trên 479 lần so sánh, nó đổi từ 20% trở
lên, trong khi số bàn đổi dưới 10% ở 12 trong 14 lần đó. Nhiều khả năng cách đếm cú sút đã thay đổi; nguồn không
ghi chú thay đổi nào. **Vì vậy:** bước 6 thử xem các mô hình có phụ thuộc vào điều này không.

| Hạng đấu | Mùa | Loại | Trước | Sau | Thay đổi | Thay đổi số bàn |
|---|---|---|---|---|---|---|
| Turkey 1 | 18/19 | cú sút | 9.0 | 12.5 | +39% | -9% |
| Portugal 1 | 18/19 | cú sút | 9.0 | 12.4 | +39% | +0% |
| Bundesliga | 07/08 | trúng đích | 7.7 | 4.8 | -38% | +3% |
| Premier League | 13/14 | trúng đích | 7.1 | 4.5 | -37% | -1% |
| Belgium 1 | 20/21 | cú sút | 9.3 | 12.6 | +35% | +6% |
| Ligue 1 | 07/08 | cú sút | 9.6 | 12.6 | +31% | +2% |
| Serie A | 07/08 | cú sút | 10.5 | 13.6 | +29% | +0% |
| Greece 1 | 22/23 | cú sút | 8.4 | 10.9 | +29% | -1% |
| Championship | 13/14 | trúng đích | 5.6 | 4.3 | -23% | -4% |
| Championship | 13/14 | cú sút | 10.7 | 13.2 | +23% | -4% |
| Greece 1 | 23/24 | trúng đích | 3.7 | 4.6 | +23% | +26% |
| Ligue 2 | 18/19 | trúng đích | 4.8 | 3.8 | -23% | -19% |
| Serie B | 18/19 | cú sút | 10.0 | 12.1 | +21% | +1% |
| Serie A | 18/19 | cú sút | 12.8 | 10.2 | -20% | +0% |

## Mô hình trong trận: bàn thắng đến vào lúc nào

![Nhịp ghi bàn](img/3_goal_timing_vi.png)

Mô hình trong trận học từ các sự kiện của StatsBomb nhưng chạy trên dữ liệu của ESPN, nên hai nguồn phải mô tả cùng một môn bóng đá. Trong 90 phút chính thức
thì đúng như vậy: tỷ lệ bàn thắng trong mỗi khoảng 5 phút lệch nhiều nhất 0.7 điểm phần trăm. Ở phần bù giờ hiệp hai thì không: 7.4% số bàn
trên ESPN (2024 đến 2026), 5.4% trong StatsBomb, với phần lớn các trận từ 2015/16, khi thời gian bù giờ ngắn hơn.
**Vì vậy:** mô hình trong trận lấy thời gian bù giờ từ các trận ESPN gần đây, không lấy từ StatsBomb.

## Mô hình trong trận: thời gian bù giờ khác nhau giữa các giải

![Thời gian bù giờ](img/3_stoppage_vi.png)

Trung bình từ 4.5 phút (International Friendlies) đến 7.7 (Saudi Pro League). Thêm các bảng theo giải: [`eda.md`](../eda.md) (tiếng Anh).
