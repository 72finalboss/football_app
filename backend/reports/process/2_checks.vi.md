**Tiếng Việt** · [English](2_checks.md)

# Bước 2: kiểm tra dữ liệu

File này do `scripts/ml_process.py` sinh ra. Các quy tắc ở `scripts/process/checks.py`. Mỗi dòng vi phạm một quy tắc được liệt kê, kèm
cách xử lý, trong `scripts/process/known_issues.json`; một dòng không có trong đó sẽ làm quy trình dừng.

## Từ dòng thô đến dòng của mô hình

| Bước | Loại | Số trận |
|---|---|---|
| Số dòng trong các file mùa 2005/06 đến 2025/26 |  | 132,276 |
| Dòng trống | 107 |  |
| Không có tỷ số chung cuộc | 3 |  |
| Một đội có dưới 5 trận giải trước đó | 1,013 |  |
| Một đội không có trận giải nào trong 8 năm mà mô hình bàn thắng của ứng dụng nhìn lại | 89 |  |
| Số trận dùng để huấn luyện và kiểm tra mô hình |  | 131,064 |

Mọi dòng đều có lý do: 132,276 dòng trừ các dòng bị loại đúng bằng 131,064 dòng của mô hình.

## Các quy tắc

Kiểm tra trên 287,499 dòng kết quả (1997/98 đến nay) và 2,291 trận StatsBomb.

| Quy tắc | Số trường hợp | Cách xử lý |
|---|---|---|
| Một dòng có ngày nhưng không có tên đội ở các cột dự kiến | 0 | Không cần làm gì |
| Một dòng có tên đội nhưng không có ngày hợp lệ | 0 | Không cần làm gì |
| Một dòng có hai đội và ngày nhưng không có tỷ số chung cuộc | 5 | Loại: không có kết quả để học. |
| Ngày của trận nằm ngoài mùa giải của file (tháng Bảy đến tháng Sáu; riêng 2019/20 đến hết tháng Tám) | 0 | Không cần làm gì |
| Tên đội có ký tự không đọc được | 0 | Không cần làm gì |
| Số bàn chung cuộc âm, không phải số nguyên, hoặc lớn hơn 10 | 1 | Giữ: kết quả là thật. |
| Số cú sút âm, không phải số nguyên, hoặc lớn hơn 60 | 0 | Không cần làm gì |
| Sút trúng đích nhiều hơn tổng số cú sút | 16 | Giữ trận; coi số sút trúng đích của trận là thiếu. |
| Số bàn hiệp một nhiều hơn số bàn cả trận | 0 | Không cần làm gì |
| Cột kết quả của chính file không khớp với tỷ số | 0 | Không cần làm gì |
| Cùng hai đội xuất hiện hai lần trong một ngày | 0 | Không cần làm gì |
| Một đội đá hai trận trong một ngày | 0 | Không cần làm gì |
| Các xác suất suy ra từ tỷ lệ cược đóng cửa cộng lại dưới 98% hoặc trên 125% | 6 | Giữ: tỷ lệ cược chỉ là mốc đối chiếu, không bao giờ là đầu vào của mô hình. |
| Số cú sút hoặc sút trúng đích trung bình của một hạng đấu đổi từ 20% trở lên sau một mùa | 14 | Giữ nguyên như đã ghi. |
| Một mùa đã kết thúc có ít trận hơn số trận khi mọi đội gặp nhau cả sân nhà lẫn sân khách | 9 | Giữ: mùa giải bị dừng sớm. Giữ: thiếu một trận. |
| Số bàn trong file sự kiện của trận không khớp với tỷ số trong danh sách | 0 | Không cần làm gì |
| File sự kiện viết tên đội khác với danh sách trận | 51 | Ghép đội theo mã, và dùng tên trong danh sách trận. |
| File sự kiện không có đủ hai đội hình xuất phát | 0 | Không cần làm gì |
| Một cú sút không có vị trí trên sân | 0 | Không cần làm gì |

## Bình thường, nhưng nên biết

- **Số bàn nhiều hơn số sút trúng đích:** 656 lượt đội trong một trận, trong đó 12 lượt có số bàn nhiều hơn cả tổng số cú sút. Bàn phản lưới được tính là bàn thắng nhưng không phải cú sút.
- **Các trận đá trong tháng Bảy và tháng Tám 2020:** 554. Mùa 2019/20 kết thúc muộn vì COVID-19. Phần so
  sánh tính mùa mới từ ngày 1 tháng Bảy, nên các trận này được tính vào 2020/21.
- **Dữ liệu ESPN:** dùng 15,256 trận đã kết thúc. 237 trận bị loại vì danh sách bàn thắng không khớp tỷ số,
  và 258 trận vì không có tỷ số cuối của 90 phút.
- **Tỷ lệ cược làm mốc đổi nguồn ở mùa 2025/26:** 3,671 trong 6,182 trận có tỷ lệ cược của mùa đó không có số của Pinnacle, nên phải dùng trung bình
  của nhiều nhà cái. Ở chín mùa kiểm tra còn lại cộng lại, việc này xảy ra 59 lần. Trên 39,915 trận có cả hai
  loại tỷ lệ cược đóng cửa, log-loss của trung bình cao hơn 0.00068 ± 0.00013, nên lần đổi này làm mốc của toàn bộ các mùa kiểm tra kém đi khoảng 0.00004.
  Tỷ lệ cược không bao giờ là đầu vào của mô hình.

## Tỷ lệ trận không có số cú sút

| Hạng đấu | 05/06 | 06/07 | 07/08 | 08/09 | 09/10 | 10/11 | 11/12 | 12/13 | 13/14 | 14/15 | 15/16 | 16/17 | 17/18 | 18/19 | 19/20 | 20/21 | 21/22 | 22/23 | 23/24 | 24/25 | 25/26 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B1 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 0% | 0% | 0% | 0% | 1% | 1% | 0% | 0% | 0% |
| D1 | 100% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| D2 | 100% | 0% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| E0 | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| E1 | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| E2 | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| F1 | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| F2 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| G1 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 1% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| I1 | 4% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| I2 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| N1 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| P1 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| SC0 | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| SC1 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 0% | 0% | 0% | 0% | 1% | 0% | 0% | 1% | 0% |
| SP1 | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| SP2 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 0% | 5% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| T1 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 0% | 0% | 0% | 0% | 0% | 8% | 0% | 0% | 0% |

Số cú sút bị thiếu theo giải và theo thời kỳ, không ngẫu nhiên: mười hạng đấu gần như không có trước 2017/18. Mô hình
được thêm một cột đánh dấu "bị thiếu" cho mỗi đặc trưng liên quan, nên phân biệt được giá trị điền vào với giá trị thật.
